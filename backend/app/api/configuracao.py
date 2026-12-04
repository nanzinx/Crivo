"""Configuração do administrador: metas e limites (global e por equipe)."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..services import metas
from .auth import exigir_configuracao

router = APIRouter(prefix="/api/v1/config", tags=["configuracao"])


class MetaIn(BaseModel):
    chave: str
    grupo: str | None = Field(None, max_length=128)  # vazio = meta global
    valor: float


def _estado(db: Session) -> dict:
    gravados = metas.definidos(db)
    itens = []
    for chave, (rotulo, unidade, sentido, _padrao, faixa_pct) in metas.METAS.items():
        lo, hi = metas.faixa(chave)
        itens.append({
            "chave": chave, "rotulo": rotulo, "unidade": unidade, "sentido": sentido, "padrao": metas.padrao(chave),
            "faixa_atencao_pct": faixa_pct, "minimo": lo, "maximo": hi, "so_parametro": chave in metas.SO_PARAMETRO,
            "global": gravados.get((chave, metas.GLOBAL)),  # None = usando o padrão
            "equipes": {g: v for (c, g), v in sorted(gravados.items()) if c == chave and g != metas.GLOBAL},
        })
    return {"metas": itens}


@router.get("/metas")
def ler_metas(db: Session = Depends(get_db)):
    """Definição de cada meta, o valor global (null = padrão) e as sobrescritas por equipe. Todos os perfis leem."""
    return _estado(db)


@router.put("/metas", dependencies=[Depends(exigir_configuracao)])
def salvar_meta(dados: MetaIn, request: Request, db: Session = Depends(get_db)):
    u = getattr(request.state, "usuario", None)
    try:
        metas.definir(db, dados.chave, dados.valor, dados.grupo, u.nome if u else None)
    except ValueError as e:
        raise HTTPException(422, str(e))
    db.commit()
    return _estado(db)


@router.delete("/metas/{chave}", dependencies=[Depends(exigir_configuracao)])
def restaurar_meta(chave: str, grupo: str | None = None, db: Session = Depends(get_db)):
    """Volta ao padrão (meta global) ou ao valor global (meta de equipe)."""
    if chave not in metas.METAS:
        raise HTTPException(404, "Meta desconhecida")
    metas.restaurar(db, chave, grupo)
    db.commit()
    return _estado(db)


# --------------------------------------------------------------------------- logins desconsiderados
class IgnoradoIn(BaseModel):
    nome: str = Field(min_length=1, max_length=160)
    motivo: str | None = Field(None, max_length=200)


def _ignorados(db: Session) -> list[dict]:
    from sqlalchemy import select
    from ..models import OperadorIgnorado
    return [{"id": i.id, "nome": i.nome, "motivo": i.motivo, "criado_em": i.criado_em.isoformat() if i.criado_em else None,
             "criado_por": i.criado_por} for i in db.scalars(select(OperadorIgnorado).order_by(OperadorIgnorado.nome))]


@router.get("/operadores-ignorados")
def listar_ignorados(db: Session = Depends(get_db)):
    """Logins desconsiderados (supervisores, testes): somem do ponto, alertas, apontamentos e desempenho."""
    return {"itens": _ignorados(db)}


@router.post("/operadores-ignorados", dependencies=[Depends(exigir_configuracao)])
def ignorar_operador(dados: IgnoradoIn, request: Request, db: Session = Depends(get_db)):
    from sqlalchemy import select
    from ..models import OperadorIgnorado
    from ..services import ponto
    k = ponto.chave(dados.nome)
    if not k:
        raise HTTPException(422, "Informe o nome do login.")
    if db.scalar(select(OperadorIgnorado.id).where(OperadorIgnorado.chave == k)):
        raise HTTPException(409, f"{dados.nome.strip()} já está na lista.")
    u = getattr(request.state, "usuario", None)
    db.add(OperadorIgnorado(chave=k, nome=dados.nome.strip(), motivo=(dados.motivo or "").strip() or None,
                            criado_por=u.nome if u else None))
    db.commit()
    return {"itens": _ignorados(db)}


@router.delete("/operadores-ignorados/{iid}", dependencies=[Depends(exigir_configuracao)])
def voltar_a_considerar(iid: int, db: Session = Depends(get_db)):
    from ..models import OperadorIgnorado
    i = db.get(OperadorIgnorado, iid)
    if not i:
        raise HTTPException(404, "Não encontrado")
    db.delete(i)
    db.commit()
    return {"itens": _ignorados(db)}
