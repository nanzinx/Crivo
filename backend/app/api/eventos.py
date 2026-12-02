"""Apontamentos (eventos) do operador: linha do tempo, registro manual, anulação e tipos.

Perfis: admin, supervisor (só as equipes dele) e monitora registram; leitura só consulta (o middleware
`exigir_login` já recusa qualquer POST/PATCH/PUT de leitura). Anular: administrador ou supervisor da equipe.
"""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import EventoTipo, OperadorEvento, Usuario, agora
from ..services import eventos
from ..services.eventos import ErroEvento
from .auth import escopo_equipe, exigir_papel

router = APIRouter(prefix="/api/v1", tags=["eventos"])

pode_registrar = exigir_papel("admin", "supervisor", "monitora", mensagem="Seu perfil não registra apontamentos.")
pode_anular = exigir_papel("admin", "supervisor", mensagem="Só administrador ou supervisor da equipe anula apontamentos.")
so_admin = exigir_papel("admin", mensagem="Só administradores gerenciam os tipos de apontamento.")
so_admin_gerar = exigir_papel("admin", mensagem="Só administradores geram os apontamentos automáticos do período.")


GERAR_MAX_DIAS = 31


def _erro(e: ErroEvento) -> HTTPException:
    return HTTPException(e.status, str(e))


def _quem(u: Usuario | None) -> tuple[int | None, str | None]:
    return (u.id, u.nome) if u else (None, "Acesso local")


def _evento(db: Session, ev_id: int, grupos: list[str] | None) -> OperadorEvento:
    ev = db.get(OperadorEvento, ev_id)
    if not ev or (grupos is not None and ev.grupo not in grupos):  # supervisor: de outra equipe nem aparece
        raise HTTPException(404, "Apontamento não encontrado")
    return ev


def _pagina(db: Session, filtros: dict, grupos, page: int, page_size: int) -> dict:
    total, itens = eventos.listar(db, filtros, grupos, page, page_size)
    return {"total": total, "page": page, "page_size": page_size, "itens": eventos.serializar_lista(db, itens)}


# --------------------------------------------------------------------------- tipos
@router.get("/eventos/tipos")
def tipos(db: Session = Depends(get_db)):
    return [eventos.serializar_tipo(t) for t in db.scalars(select(EventoTipo).order_by(EventoTipo.ordem, EventoTipo.nome))]


class TipoIn(BaseModel):
    nome: str | None = Field(None, min_length=1, max_length=80)
    ativo: bool | None = None
    gravidade_padrao: str | None = None
    ordem: int | None = None


@router.put("/eventos/tipos/{codigo}")
def editar_tipo(codigo: str, dados: TipoIn, db: Session = Depends(get_db), _u=Depends(so_admin)):
    t = db.get(EventoTipo, codigo)
    if not t:
        raise HTTPException(404, "Tipo não encontrado")
    if dados.gravidade_padrao is not None:
        if dados.gravidade_padrao not in eventos.GRAVIDADES:
            raise HTTPException(422, "Gravidade inválida (use info, atencao ou critico).")
        t.gravidade_padrao = dados.gravidade_padrao
    if dados.nome is not None:
        if not dados.nome.strip():
            raise HTTPException(422, "Informe o nome do tipo.")
        t.nome = dados.nome.strip()
    if dados.ativo is not None:
        t.ativo = dados.ativo
    if dados.ordem is not None:
        t.ordem = dados.ordem
    db.commit()
    return eventos.serializar_tipo(t)


# --------------------------------------------------------------------------- geração automática
@router.post("/eventos/gerar")
def gerar(data_inicio: date, data_fim: date | None = None, db: Session = Depends(get_db), _u=Depends(so_admin_gerar)):
    """Gera (ou refaz) os apontamentos automáticos de um período, no máximo 31 dias. Idempotente."""
    fim = data_fim or data_inicio
    hoje = agora().date()
    if fim < data_inicio:
        raise HTTPException(422, "A data final não pode ser anterior à inicial.")
    if (fim - data_inicio).days + 1 > GERAR_MAX_DIAS:
        raise HTTPException(422, f"Período de no máximo {GERAR_MAX_DIAS} dias.")
    if fim > hoje:
        raise HTTPException(422, "A data final não pode estar no futuro.")
    dias, soma = [], {k: 0 for k in ("criados", "atualizados", "reabertos", "anulados")}
    d = data_inicio
    while d <= fim:
        r = eventos.gerar_automaticos(db, d, parcial=d >= hoje)  # hoje: só o que já dá para saber
        dias.append(r)
        for k in soma:
            soma[k] += r[k]
        d += timedelta(days=1)
    db.commit()
    return {"data_inicio": data_inicio.isoformat(), "data_fim": fim.isoformat(), **soma, "dias": dias}


# --------------------------------------------------------------------------- consulta
@router.get("/eventos")
def listar(operador: str | None = None, grupo: str | None = None, tipo: str | None = None, origem: str | None = None,
           gravidade: str | None = None, data_inicio: date | None = None, data_fim: date | None = None,
           incluir_anulados: bool = False, q: str | None = None, page: int = Query(1, ge=1),
           page_size: int = Query(50, ge=1, le=200), db: Session = Depends(get_db), grupos=Depends(escopo_equipe)):
    filtros = dict(operador=operador, grupo=grupo, tipo=tipo, origem=origem, gravidade=gravidade, data_inicio=data_inicio,
                   data_fim=data_fim, incluir_anulados=incluir_anulados, q=q)
    return _pagina(db, filtros, grupos, page, page_size)


@router.get("/operadores/{nome}/eventos")
def eventos_do_operador(nome: str, tipo: str | None = None, origem: str | None = None, gravidade: str | None = None,
                        data_inicio: date | None = None, data_fim: date | None = None, incluir_anulados: bool = True,
                        db: Session = Depends(get_db), grupos=Depends(escopo_equipe)):
    """Linha do tempo do operador (anulados inclusos por padrão: aparecem riscados, com o motivo)."""
    filtros = dict(tipo=tipo, origem=origem, gravidade=gravidade, data_inicio=data_inicio, data_fim=data_fim,
                   incluir_anulados=incluir_anulados)
    total, itens = eventos.timeline(db, nome, filtros, grupos)
    return {"operador": nome, "total": total, "itens": eventos.serializar_lista(db, itens)}


# --------------------------------------------------------------------------- escrita
class EventoIn(BaseModel):
    operador: str = Field(min_length=1, max_length=160)
    tipo: str
    titulo: str = Field(min_length=1, max_length=eventos.TITULO_MAX)
    descricao: str | None = Field(None, max_length=5000)
    gravidade: str | None = None
    data: date | None = None
    call_id: int | None = None
    grupo: str | None = Field(None, max_length=128)
    valor: float | None = None
    meta: float | None = None


@router.post("/eventos")
def criar(dados: EventoIn, db: Session = Depends(get_db), u: Usuario | None = Depends(pode_registrar),
          grupos=Depends(escopo_equipe)):
    autor_id, autor_nome = _quem(u)
    try:
        ev = eventos.criar_manual(db, operador_nome=dados.operador, tipo=dados.tipo, titulo=dados.titulo,
                                  descricao=dados.descricao, gravidade=dados.gravidade, data=dados.data,
                                  call_id=dados.call_id, grupo=dados.grupo, valor=dados.valor, meta=dados.meta,
                                  autor_id=autor_id, autor_nome=autor_nome, grupos=grupos)
    except ErroEvento as e:
        raise _erro(e)
    db.commit()
    return eventos.serializar_lista(db, [ev])[0]


class EventoEditIn(BaseModel):
    tipo: str | None = None
    titulo: str | None = Field(None, min_length=1, max_length=eventos.TITULO_MAX)
    descricao: str | None = Field(None, max_length=5000)
    gravidade: str | None = None
    data: date | None = None
    call_id: int | None = None
    valor: float | None = None
    meta: float | None = None


@router.patch("/eventos/{ev_id}")
def editar(ev_id: int, dados: EventoEditIn, db: Session = Depends(get_db), u: Usuario | None = Depends(pode_registrar),
           grupos=Depends(escopo_equipe)):
    ev = _evento(db, ev_id, grupos)
    if u is not None and u.papel != "admin" and ev.autor_id != u.id:
        raise HTTPException(403, "Só o autor ou um administrador edita o apontamento.")
    try:
        eventos.editar(db, ev, dados.model_dump(exclude_unset=True), grupos)
    except ErroEvento as e:
        raise _erro(e)
    db.commit()
    return eventos.serializar_lista(db, [ev])[0]


class AnularIn(BaseModel):
    motivo: str = Field(min_length=eventos.MOTIVO_MIN, max_length=1000)


@router.post("/eventos/{ev_id}/anular")
def anular(ev_id: int, dados: AnularIn, db: Session = Depends(get_db), u: Usuario | None = Depends(pode_anular),
           grupos=Depends(escopo_equipe)):
    ev = _evento(db, ev_id, grupos)
    try:
        eventos.anular(db, ev, dados.motivo, _quem(u)[1])
    except ErroEvento as e:
        raise _erro(e)
    db.commit()
    return eventos.serializar_lista(db, [ev])[0]
