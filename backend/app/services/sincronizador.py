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
    fim = datetime.combine(data_fim or date.today(), time(23, 59, 59))
    fim = min(fim, agora().replace(microsecond=0))  # o Argus recusa período que termina no futuro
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
    erros: dict[int, str] = {}  # uma campanha com erro (ex.: sem permissão no token) não bloqueia as outras
    with SessionLocal() as db:
        for camp in ids:
            faltando: list = []
            try:
                for a, b in janelas:
                    for item in argus_client.ligacoes_detalhadas(camp, a, b, ultimos_minutos):
                        item.setdefault("idCampanha", camp)
                        campos.update(item.keys())
                        call = upsert_from_argus(db, item)
                        if call:
                            novos += 1
                            if not call.tabulacao_operador:
                                faltando.append(call)
            except Exception as e:  # noqa: BLE001
                db.rollback()
                log.exception("falha ao sincronizar a campanha %s com o Argus", camp)
                erros[camp] = f"{type(e).__name__}: {e}"
                continue
            if faltando:
                sem_tab += [c.id for c in faltando]
                completadas += completar_tabulacoes(db, camp, faltando, janelas, ultimos_minutos)
    if erros and len(erros) == len(ids):
        detalhe = "; ".join(f"campanha {c}: {m}" for c, m in erros.items())
        status.registrar(chave, False, detalhe[:900])
        return {"ok": False, "erro": detalhe, "ligacoes": novos}

    msg = f"{novos} ligações recebidas (gravações baixadas sob demanda)"
    if erros:
        msg += " · com erro: " + "; ".join(f"campanha {c}: {m}" for c, m in erros.items())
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
    longa = True  # pediu mais que a janela normal (primeira busca do dia ou lacuna)
    if _ultimo_ok is None:  # o dia de hoje, desde 00:00, no formato que o Argus sempre aceitou (últimos N minutos)
        desde_meia_noite = agora_.hour * 60 + agora_.minute + 5
        r = sincronizar(ultimos_minutos=max(ultimos_minutos, desde_meia_noite), chave=status.POLLING)
    else:
        lacuna = int((agora_ - _ultimo_ok).total_seconds() // 60) + 5
        if lacuna <= 24 * 60:
            longa = lacuna > ultimos_minutos
            r = sincronizar(ultimos_minutos=max(ultimos_minutos, lacuna), chave=status.POLLING)
        else:
            ini = max(_ultimo_ok.date(), agora_.date() - timedelta(days=6))
            r = sincronizar(data_inicio=ini, data_fim=agora_.date(), chave=status.POLLING)
    if not r.get("ok") and longa:
        # o Argus recusou a busca longa: ao menos as ligações novas continuam entrando (janela normal)
        normal = sincronizar(ultimos_minutos=ultimos_minutos, chave=status.POLLING)
        if normal.get("ok"):
            normal["aviso"] = f"busca longa recusada pelo Argus ({r.get('erro')}); seguiu com os últimos {ultimos_minutos} min"
            log.warning(normal["aviso"])
            r = normal
    primeira = _ultimo_ok is None
    if r.get("ok"):
        _ultimo_ok = agora_
        if primeira:
            r["dias_recuperados"] = recuperar_dias_anteriores(agora_.date())
    return r


def recuperar_dias_anteriores(hoje: date, inteiros: int = 3, ate: int = 7) -> list[str]:
    """Ao subir: os últimos `inteiros` dias de novo (o servidor pode ter perdido parte deles) e, até `ate` dias atrás,
    os dias sem nenhuma ligação. Gravar a mesma ligação de novo não duplica (upsert)."""
    from sqlalchemy import func, select

    from ..models import Call
    feitos = []
    for n in range(1, ate + 1):
        dia = hoje - timedelta(days=n)
        if n > inteiros:
            with SessionLocal() as db:
                tem = db.scalar(select(func.count(Call.id)).where(
                    Call.data_ligacao >= datetime.combine(dia, time.min),
                    Call.data_ligacao < datetime.combine(dia + timedelta(days=1), time.min), Call.origem == "argus"))
            if tem:
                continue
        res = sincronizar(data_inicio=dia, data_fim=dia, chave=status.SYNC_MANUAL)
        if res.get("ok"):
            feitos.append(dia.isoformat())
        else:
            log.warning("não deu para recuperar %s: %s", dia, res.get("erro"))
    return feitos
