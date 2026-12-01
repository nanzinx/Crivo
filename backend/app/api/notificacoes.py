"""Notificações: os alertas abertos de negócio (sem os de sistema) no escopo de quem está logado.

É o que supervisor e monitora veem no sino do painel (Alertas e Saúde do sistema são só para administradores).
Somente leitura: reconhecer e reavaliar alertas continua em /alertas.
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..services import alertas
from .auth import escopo_equipe

router = APIRouter(prefix="/api/v1", tags=["notificacoes"])


@router.get("/notificacoes")
def listar(db: Session = Depends(get_db), grupos=Depends(escopo_equipe)):
    """Supervisor: alertas das equipes dele e os gerais (sem equipe vinculada, nada). Demais perfis: todos."""
    if grupos == []:
        return {"itens": [], "total": 0}
    itens = [alertas.serializar(a) for a in alertas.visiveis(db, grupos, incluir_sistema=False)]
    return {"itens": itens, "total": len(itens)}
