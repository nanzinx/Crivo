"""Painel de saúde: integrações, fila, download sob demanda das gravações, erros e alertas acionáveis."""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import worker
from ..config import settings
from ..database import get_db
from ..models import Call, Tabulacao, agora
from ..services import argus_client, audio, avaliacoes, pipeline, status

router = APIRouter(prefix="/api/v1", tags=["saude"])

NOMES = {
    status.WEBHOOK: "Webhook Argus",
    status.POLLING: "Polling Argus",
    status.SYNC_MANUAL: "Sincronização manual",
    status.DOWNLOAD: "Download de gravações",
    status.LIMPEZA_AUDIO: "Limpeza de gravações",
    status.IMPORTACAO: "Importação local",
    status.CRUZAMENTO: "Cruzamento com a discadora",
    status.OPERADORES: "Operadores e equipes (API Argus)",
    status.PONTO: "Controle de ponto (API Argus)",
}


def _em_horario_comercial(now: datetime) -> bool:
    try:
        ini, fim = (int(x) for x in settings.horario_comercial.split("-"))
    except ValueError:
        ini, fim = 8, 20
    return now.weekday() < 6 and ini <= now.hour < fim


def _alertas(eventos: dict, por_status: dict, fila: int, now: datetime, pendentes_tab: int = 0,
             downloads: dict | None = None) -> list[dict]:
    out: list[dict] = []
    add = lambda nivel, titulo, msg: out.append({"nivel": nivel, "titulo": titulo, "mensagem": msg})  # noqa: E731
    argus_on = bool(settings.argus_token)

    # o download de gravação tem alerta próprio (abaixo): um download que falha não derruba a integração
    for chave in (status.POLLING, status.SYNC_MANUAL, status.CRUZAMENTO, status.OPERADORES, status.PONTO):
        ev = eventos.get(chave)
        if ev and not ev["ok"]:
            add("critico", f"{NOMES[chave]} falhando", ev["detalhe"] or "Última execução falhou.")

    if argus_on:
        wh = eventos.get(status.WEBHOOK)
        if not wh:
            add("atencao", "Nenhum webhook recebido",
                "Configure no Argus o webhook de Tabulação apontando para /api/v1/webhooks/argus.")
        elif _em_horario_comercial(now):
            ultimo = datetime.fromisoformat(wh["em"])
            if now - ultimo > timedelta(minutes=settings.alerta_webhook_minutos):
                mins = int((now - ultimo).total_seconds() // 60)
                add("atencao", "Webhook silencioso", f"Nenhum webhook há {mins} min em horário de operação.")
        if not argus_client.campaign_ids():
            add("atencao", "Polling desligado", "Defina ARGUS_CAMPAIGN_IDS para ativar o polling de segurança.")

    d = downloads or {}
    if d.get("tentativas_2h", 0) >= 3 and d.get("falhas_2h", 0) * 2 >= d["tentativas_2h"]:
        add("critico", "Downloads do Argus falhando",
            f"{d['falhas_2h']} de {d['tentativas_2h']} downloads de gravação falharam nas últimas 2 h. "
            f"Último erro: {d.get('ultimo_erro') or 'sem detalhe'}")
    p95 = d.get("p95_24h_s")
    if p95 is not None and d.get("n_ok_24h", 0) >= 5 and p95 > settings.alerta_download_p95_s:
        add("atencao", "Download lento",
            f"95% dos downloads de gravação nas últimas 24 h levaram até {p95:.0f} s "
            f"(limite {settings.alerta_download_p95_s:.0f} s). A monitora espera esse tempo para ouvir.")
    if pendentes_tab:
        add("atencao", "Tabulações sem revisão",
            f"{pendentes_tab} tabulação(ões) do Argus com significado apenas sugerido. "
            "Confirme em Modelo de tabulação para a divergência ser confiável.")
    if fila > settings.alerta_fila_max:
        add("atencao", "Fila acumulada", f"{fila} gravações aguardando download do Argus.")
    return out


@router.get("/saude")
def saude(db: Session = Depends(get_db)):
    now = agora()
    eventos = status.todos(db)
    for k, v in eventos.items():
        v["nome"] = NOMES.get(k, k)
    por_status = dict(db.execute(select(Call.status, func.count()).group_by(Call.status)).all())
    fila = worker.queue_size()

    pipeline.vincular_pendentes(db)
    pendentes_tab = db.scalar(
        select(func.count(func.distinct(Tabulacao.id))).join(Call, Call.tabulacao_id == Tabulacao.id)
        .where(Tabulacao.confirmada.is_(False))) or 0
    # downloads que falharam (dá para tentar de novo); "o Argus não tem" não é erro do sistema
    erros = db.scalars(select(Call).where(Call.audio_status == audio.FALHOU)
                       .order_by(Call.audio_erro_em.desc().nullslast(), Call.id.desc()).limit(15)).all()
    bloco_audio = audio.resumo(db, now)
    ultimas_24h = db.scalar(select(func.count(Call.id)).where(Call.criado_em >= now - timedelta(hours=24))) or 0
    ultima = db.scalar(select(func.max(Call.data_ligacao)))

    return {
        "gerado_em": now.isoformat(),
        "integracoes": {
            "argus": {"configurado": bool(settings.argus_token), "campanhas": argus_client.campaign_ids(),
                      "polling_minutos": settings.argus_poll_minutos},
        },
        "fila": {"tamanho": fila},
        "status_ligacoes": {k: por_status.get(k, 0) for k in avaliacoes.STATUS},
        "recebidas_24h": ultimas_24h,
        "ultima_ligacao_em": ultima.isoformat() if ultima else None,
        "eventos": eventos,
        "erros_recentes": [
            {"id": c.id, "id_ligacao": c.id_ligacao, "data_ligacao": c.data_ligacao.isoformat() if c.data_ligacao else None,
             "erro": c.audio_erro or c.erro, "erro_em": c.audio_erro_em.isoformat() if c.audio_erro_em else None,
             "operador_nome": c.operador_nome}
            for c in erros
        ],
        "aguardando_avaliacao": por_status.get(avaliacoes.PENDENTE_AVALIACAO, 0),
        "tabulacoes_pendentes": pendentes_tab,
        "audio": bloco_audio,
        "alertas": _alertas(eventos, por_status, fila, now, pendentes_tab, bloco_audio["downloads"]),
    }
