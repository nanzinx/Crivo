"""Planos de ação da devolutiva: o combinado com o operador e se o trecho do script melhorou depois dele."""
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Avaliacao, AvaliacaoItem, Call, PlanoAcao, ScriptItem
from . import ponto

STATUS = ("aberto", "concluido", "cancelado")
JANELA_ANTES = 30  # dias antes do combinado usados como base de comparação


def _taxa(rows) -> dict:
    n = len(rows)
    errou = sum(1 for e in rows if e == "errou")
    return {"avaliados": n, "erros": errou, "erro_pct": round(100 * errou / n, 1) if n else None}


def evolucao(db: Session, p: PlanoAcao) -> dict | None:
    """Erro no trecho nos 30 dias antes do combinado × depois dele (avaliações do script finalizadas)."""
    if not p.item_texto:
        return None
    rows = db.execute(
        select(AvaliacaoItem.estado, Avaliacao.finalizada_em, Call.operador_nome)
        .join(Avaliacao, Avaliacao.id == AvaliacaoItem.avaliacao_id)
        .join(Call, Call.id == Avaliacao.call_id)
        .join(ScriptItem, ScriptItem.id == AvaliacaoItem.item_id)
        .where(ScriptItem.texto == p.item_texto, Avaliacao.status == "finalizada",
               AvaliacaoItem.estado.in_(("acertou", "errou", "divergencia")),
               Avaliacao.finalizada_em >= p.criado_em - timedelta(days=JANELA_ANTES))).all()
    mesmos = [(e, q) for e, q, nome in rows if ponto.chave(nome) == p.operador_chave]
    antes = _taxa([e for e, q in mesmos if q < p.criado_em])
    depois = _taxa([e for e, q in mesmos if q >= p.criado_em])
    if depois["avaliados"] < 2:  # uma avaliação só não mostra tendência
        tendencia = "aguardando"
    elif antes["erro_pct"] is None:
        tendencia = "sem_base"
    elif depois["erro_pct"] <= antes["erro_pct"] - 10:
        tendencia = "melhorou"
    elif depois["erro_pct"] >= antes["erro_pct"] + 10:
        tendencia = "piorou"
    else:
        tendencia = "estavel"
    return {"antes": antes, "depois": depois, "tendencia": tendencia}


def serializar(db: Session, p: PlanoAcao) -> dict:
    return {"id": p.id, "operador": p.operador_nome, "grupo": p.grupo, "item_texto": p.item_texto,
            "combinado": p.combinado, "prazo": p.prazo.isoformat() if p.prazo else None, "status": p.status,
            "avaliacao_id": p.avaliacao_id, "criado_por": p.criado_por, "criado_em": p.criado_em.isoformat(),
            "encerrado_em": p.encerrado_em.isoformat() if p.encerrado_em else None, "encerrado_por": p.encerrado_por,
            "encerramento": p.encerramento, "evolucao": evolucao(db, p)}
