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


# --------------------------------------------------------------------------- "Outros" -> resultados novos
class NovoResultadoIn(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    conversa: bool = True


class AplicarOutrosIn(BaseModel):
    ids: list[int] = Field(min_length=1)
    destino: str | None = None  # código de um resultado que já existe
    novo: NovoResultadoIn | None = None  # ou cria um resultado com este nome
    subcategoria: str | None = Field(None, max_length=80)  # opcional: nova subcategoria (nome) dentro do destino


class SubcategoriaIn(BaseModel):
    categoria: str
    label: str = Field(min_length=1, max_length=80)


def _estado_outros(db: Session) -> dict:
    from sqlalchemy import select
    from ..models import ResultadoExtra
    from ..services import resultados
    from ..taxonomy import CATEGORIES
    extras = [{"codigo": e.codigo, "label": e.label, "conversa": bool(e.conversa), "criado_por": e.criado_por,
               "criado_em": e.criado_em.isoformat() if e.criado_em else None}
              for e in db.scalars(select(ResultadoExtra).order_by(ResultadoExtra.label))]
    destinos = [{"codigo": k, "label": v["label"], "subs": [{"codigo": c, "label": l} for c, l in v["subs"].items()]}
                for k, v in CATEGORIES.items() if k != "OUTROS"]
    return {"grupos": resultados.agrupar(db), "criados": extras, "destinos": destinos}


@router.get("/outros", dependencies=[Depends(exigir_configuracao)])
def ver_outros(db: Session = Depends(get_db)):
    """Ligações avaliadas como "Outros", agrupadas pela descrição, e os resultados já criados a partir delas."""
    return _estado_outros(db)


@router.post("/outros/aplicar", dependencies=[Depends(exigir_configuracao)])
def aplicar_outros(dados: AplicarOutrosIn, request: Request, db: Session = Depends(get_db)):
    """Cria um resultado novo (ou usa um existente) e passa para ele as ligações escolhidas."""
    from ..services import resultados
    if bool(dados.destino) == bool(dados.novo):
        raise HTTPException(422, "Escolha um resultado existente ou dê o nome de um novo.")
    u = getattr(request.state, "usuario", None)
    try:
        destino = dados.destino
        if dados.novo:
            destino = resultados.criar(db, dados.novo.label, dados.novo.conversa, u.nome if u else None).codigo
        sub = resultados.criar_sub(db, destino, dados.subcategoria, u.nome if u else None) if dados.subcategoria else None
        n = resultados.aplicar(db, dados.ids, destino, sub)
    except ValueError as e:
        db.rollback()
        raise HTTPException(422, str(e))
    db.commit()
    return {"movidas": n, "destino": destino, **_estado_outros(db)}


@router.post("/subcategorias", dependencies=[Depends(exigir_configuracao)])
def nova_subcategoria(dados: SubcategoriaIn, request: Request, db: Session = Depends(get_db)):
    """Cria uma subcategoria dentro de um resultado (aparece na avaliação e nos filtros)."""
    from ..services import resultados
    u = getattr(request.state, "usuario", None)
    try:
        resultados.criar_sub(db, dados.categoria, dados.label, u.nome if u else None)
    except ValueError as e:
        db.rollback()
        raise HTTPException(422, str(e))
    db.commit()
    return _estado_outros(db)
