"""Planos de ação da devolutiva (supervisor/monitoria) e a evolução do operador no trecho combinado."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Avaliacao, Call, Operador, PlanoAcao, agora
from ..services import planos, ponto
from .auth import escopo_equipe, exigir_papel

router = APIRouter(prefix="/api/v1", tags=["planos"])
quem_registra = exigir_papel("admin", "supervisor", "monitora", mensagem="Só supervisão, monitoria e administradores.")


class PlanoIn(BaseModel):
    operador: str = Field(min_length=1, max_length=160)
    combinado: str = Field(min_length=3, max_length=2000)
    item_texto: str | None = Field(None, max_length=2000)
    prazo: date | None = None
    avaliacao_id: int | None = None


class EncerrarIn(BaseModel):
    status: str = Field(pattern="^(aberto|concluido|cancelado)$")
    encerramento: str | None = Field(None, max_length=2000)


def _grupo_do(db: Session, nome: str, avaliacao_id: int | None) -> str | None:
    if avaliacao_id:
        a = db.get(Avaliacao, avaliacao_id)
        c = db.get(Call, a.call_id) if a else None
        if c and c.grupo_origem:
            return c.grupo_origem
    o = db.get(Operador, ponto.chave(nome))
    if o and o.grupo:
        return o.grupo
    return db.scalar(select(Call.grupo_origem).where(Call.operador_nome == nome, Call.grupo_origem.is_not(None))
                     .order_by(Call.data_ligacao.desc()).limit(1))


@router.get("/planos")
def listar(operador: str | None = None, status: str | None = None, db: Session = Depends(get_db),
           grupos=Depends(escopo_equipe)):
    stmt = select(PlanoAcao).order_by(PlanoAcao.status != "aberto", PlanoAcao.criado_em.desc())
    if operador:
        stmt = stmt.where(PlanoAcao.operador_chave == ponto.chave(operador))
    if status:
        stmt = stmt.where(PlanoAcao.status == status)
    if grupos is not None:
        stmt = stmt.where(PlanoAcao.grupo.in_(grupos) if grupos else PlanoAcao.id < 0)
    return {"itens": [planos.serializar(db, p) for p in db.scalars(stmt.limit(200))]}


@router.post("/planos")
def criar(dados: PlanoIn, request: Request, db: Session = Depends(get_db), grupos=Depends(escopo_equipe),
          _u=Depends(quem_registra)):
    grupo = _grupo_do(db, dados.operador, dados.avaliacao_id)
    if grupos is not None and grupo not in grupos:
        raise HTTPException(403, "Esse operador não é da sua equipe.")
    u = getattr(request.state, "usuario", None)
    p = PlanoAcao(operador_chave=ponto.chave(dados.operador), operador_nome=dados.operador.strip(), grupo=grupo,
                  item_texto=(dados.item_texto or "").strip() or None, combinado=dados.combinado.strip(),
                  prazo=dados.prazo, avaliacao_id=dados.avaliacao_id, criado_por=(u.nome if u else "Acesso local"))
    db.add(p)
    db.commit()
    return planos.serializar(db, p)


@router.patch("/planos/{pid}")
def encerrar(pid: int, dados: EncerrarIn, request: Request, db: Session = Depends(get_db),
             grupos=Depends(escopo_equipe), _u=Depends(quem_registra)):
    p = db.get(PlanoAcao, pid)
    if not p or (grupos is not None and p.grupo not in grupos):
        raise HTTPException(404, "Plano não encontrado")
    u = getattr(request.state, "usuario", None)
    p.status = dados.status
    if dados.status == "aberto":
        p.encerrado_em = p.encerrado_por = p.encerramento = None
    else:
        p.encerrado_em, p.encerrado_por = agora(), (u.nome if u else "Acesso local")
        p.encerramento = (dados.encerramento or "").strip() or None
    db.commit()
    return planos.serializar(db, p)
