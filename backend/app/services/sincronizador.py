"""Sincronização com o Argus: polling de fallback e backfill. Toda execução registra sucesso/falha
no painel de saúde (antes, erros eram engolidos e a perda de ligações passava despercebida)."""
import logging
from datetime import date, datetime, time, timedelta

from ..database import SessionLocal
from ..models import agora
from . import argus_client, status

log = logging.getLogger("sincronizador")


def _janelas(data_inicio: date | None, data_fim: date | None) -> list[tuple[datetime, datetime]]:
    ini = datetime.combine(data_inicio or date.today(), time.min)
    fim = datetime.combine(data_fim or date.today(), time.max)
    out, cur = [], ini
    while cur < fim:  # API aceita no máximo 7 dias por consulta
        out.append((cur, min(cur + timedelta(days=7) - timedelta(seconds=1), fim)))
        cur += timedelta(days=7)
    return out


def sincronizar(ultimos_minutos: int | None = None, data_inicio: date | None = None,
                data_fim: date | None = None, chave: str = status.SYNC_MANUAL) -> dict:
    """Busca /report/ligacoesdetalhadas de todas as campanhas e faz upsert (as ligações vão para a fila da monitora).

    Não baixa as gravações: elas são buscadas no Argus sob demanda, quando alguém ouve, avalia ou exporta.
    """
    from ..api.webhooks import upsert_from_argus

    ids = argus_client.campanhas_para_sincronizar()
    if not ids:
        msg = "Nenhuma campanha: defina ARGUS_CAMPAIGN_IDS ou confira o token (a lista de campanhas do Argus veio vazia)"
        status.registrar(chave, False, msg)
        return {"ok": False, "erro": msg, "ligacoes": 0}

    janelas = [(None, None)] if ultimos_minutos else _janelas(data_inicio, data_fim)
    novos = 0
    campos: set[str] = set()
    sem_tab: list[int] = []
    completadas = 0
    try:
        with SessionLocal() as db:
            for camp in ids:
                faltando: list = []
                for a, b in janelas:
                    for item in argus_client.ligacoes_detalhadas(camp, a, b, ultimos_minutos):
                        item.setdefault("idCampanha", camp)
                        campos.update(item.keys())
                        call = upsert_from_argus(db, item)
                        if call:
                            novos += 1
                            if not call.tabulacao_operador:
                                faltando.append(call)
                if faltando:
                    sem_tab += [c.id for c in faltando]
                    completadas += completar_tabulacoes(db, camp, faltando, janelas, ultimos_minutos)
    except Exception as e:
        log.exception("falha ao sincronizar com o Argus")
        status.registrar(chave, False, f"{type(e).__name__}: {e}")
        return {"ok": False, "erro": str(e), "ligacoes": novos}

    msg = f"{novos} ligações recebidas (gravações baixadas sob demanda)"
    if sem_tab:
        msg += (f" · {len(sem_tab)} sem tabulação no relatório de ligações ({completadas} completadas pelo relatório"
                f" de tabulações). Campos recebidos: {', '.join(sorted(campos))}")
    status.registrar(chave, True, msg)
    return {"ok": True, "ligacoes": novos, "sem_tabulacao": len(sem_tab),
            "tabulacoes_completadas": completadas, "campos": sorted(campos)}


def _n(k: str) -> str:
    return "".join(ch for ch in k.lower() if ch.isalnum())


def _campo(item: dict, *nomes: str):
    norm = {_n(k): v for k, v in item.items()}
    return next((norm[_n(n)] for n in nomes if norm.get(_n(n)) not in (None, "")), None)


def completar_tabulacoes(db, camp: int, calls: list, janelas, ultimos_minutos: int | None) -> int:
    """Ligações que chegaram sem tabulação: busca em /report/tabulacoesdetalhadas e casa pela ligação
    (idLigacao) ou, sem ela, pelo lead (nrLead), ficando com a tabulação mais recente."""
    from ..api.webhooks import achar_tabulacao
    from . import pipeline

    por_lig = {c.id_ligacao: c for c in calls if c.id_ligacao}
    por_lead: dict[int, list] = {}
    for c in calls:
        if c.nr_lead:
            por_lead.setdefault(int(c.nr_lead), []).append(c)
    n = 0
    try:
        for a, b in janelas:
            for t in argus_client.tabulacoes_detalhadas(camp, a, b, ultimos_minutos):
                desc = achar_tabulacao(t)
                if not desc:
                    continue
                lig, lead = _campo(t, "idLigacao"), _campo(t, "nrLead")
                alvos = [por_lig[int(lig)]] if lig and str(lig).isdigit() and int(lig) in por_lig else \
                    por_lead.get(int(lead), []) if lead and str(lead).isdigit() else []
                id_tab = _campo(t, "idTabulacao", "codTabulacao")
                for c in alvos:
                    if not c.tabulacao_operador:
                        n += 1
                    c.tabulacao_operador = desc  # mais recente vence (o relatório vem em ordem)
                    if id_tab is not None and str(id_tab).isdigit():
                        c.id_tabulacao_argus = int(id_tab)
                    pipeline.atualizar_divergencia(db, c)
        db.commit()
    except Exception:  # noqa: BLE001 - completar é extra: nunca derruba a sincronização
        log.exception("falha ao completar tabulações pelo relatório de tabulações")
        db.rollback()
    return n


_ultimo_ok: datetime | None = None  # última sincronização automática que deu certo (neste processo)


def sincronizar_recentes(ultimos_minutos: int = 15, agora_: datetime | None = None) -> dict:
    """Usado pelo polling automático. Nunca deixa buraco: busca desde a última sincronização que deu certo.

    - primeira vez (servidor acabou de subir): o dia inteiro de hoje;
    - depois: `ultimos_minutos` ou, se o servidor ficou parado / o Argus falhou, o tempo desde a última que deu certo
      (acima de 1 dia, por datas, até 7 dias atrás).
    """
    global _ultimo_ok
    agora_ = agora_ or agora()
    if _ultimo_ok is None:
        r = sincronizar(data_inicio=agora_.date(), data_fim=agora_.date(), chave=status.POLLING)
    else:
        lacuna = int((agora_ - _ultimo_ok).total_seconds() // 60) + 5
        if lacuna <= 24 * 60:
            r = sincronizar(ultimos_minutos=max(ultimos_minutos, lacuna), chave=status.POLLING)
        else:
            ini = max(_ultimo_ok.date(), agora_.date() - timedelta(days=6))
            r = sincronizar(data_inicio=ini, data_fim=agora_.date(), chave=status.POLLING)
    if r.get("ok"):
        _ultimo_ok = agora_
    return r
