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
