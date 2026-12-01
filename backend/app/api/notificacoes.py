"""Notificações: os alertas abertos de negócio (sem os de sistema) no escopo de quem está logado.

É o que supervisor e monitora veem no sino do painel (Alertas e Saúde do sistema são só para administradores).
Somente leitura: reconhecer e reavaliar alertas continua em /alertas.
"""
from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import agora
from ..services import alertas, eventos
from .auth import escopo_equipe

router = APIRouter(prefix="/api/v1", tags=["notificacoes"])


@router.get("/notificacoes")
def listar(db: Session = Depends(get_db), grupos=Depends(escopo_equipe)):
    """Supervisor: alertas das equipes dele e os gerais (sem equipe vinculada, nada). Demais perfis: todos."""
    if grupos == []:
        return {"itens": [], "total": 0, "apontamentos": []}
    itens = [alertas.serializar(a) for a in alertas.visiveis(db, grupos, incluir_sistema=False)]
    return {"itens": itens, "total": len(itens), "apontamentos": _apontamentos_criticos(db, grupos)}


def _apontamentos_criticos(db: Session, grupos: list[str] | None) -> list[dict]:
    """Apontamentos automáticos críticos dos últimos 3 dias (hoje e os 2 anteriores), no escopo de quem consulta."""
    ini = agora().date() - timedelta(days=2)
    _, evs = eventos.listar(db, {"origem": "automatico", "gravidade": "critico", "data_inicio": ini}, grupos, 1, 20)
    return eventos.serializar_lista(db, evs)
