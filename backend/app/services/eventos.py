"""Apontamentos (eventos) do operador: elogios, orientações, advertências e ocorrências registrados à mão.

Regras:
- o evento nunca é apagado: o que está errado é anulado, com motivo (fica na linha do tempo, riscado);
- o operador é identificado pela chave normalizada (sem acento/caixa), a mesma do ponto;
- a equipe (grupo) do evento vem do operador/ligação e é o que define o escopo do supervisor;
- a ligação vinculada precisa existir, ser visível para quem registra e ser do mesmo operador.
"""
from datetime import date

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from ..models import Call, EventoTipo, Operador, OperadorEvento, agora
from . import equipes
from .ponto import chave

GRAVIDADES = ("info", "atencao", "critico")
ORIGENS = ("manual", "automatico")
TITULO_MAX = 160
MOTIVO_MIN = 3

# (codigo, nome, gravidade padrão, descrição)
TIPOS_MANUAIS = [
    ("elogio", "Elogio", "info", "Reconhecimento de um bom atendimento ou de uma boa atitude."),
    ("feedback", "Feedback", "info", "Conversa de devolutiva com o operador."),
    ("orientacao", "Orientação", "atencao", "Orientação sobre um ponto a corrigir."),
    ("advertencia_verbal", "Advertência verbal", "atencao", "Advertência feita de forma verbal."),
    ("advertencia_escrita", "Advertência escrita", "critico", "Advertência formal, por escrito."),
    ("ocorrencia", "Ocorrência", "atencao", "Fato relevante que merece registro."),
]

# Tipos automáticos (gerados por services/eventos_automaticos.py): (codigo, nome, gravidade padrão, ativo, descrição).
# O administrador pode desativar qualquer um (PUT /eventos/tipos/{codigo}). "falta" nasce desligado: depende da
# qualidade do ponto importado. "tmo_acima" não existe: o Argus ainda não traz o tempo de pós-atendimento, então
# não há como calcular o TMO (quando houver o campo, basta incluir o tipo aqui e a regra no módulo automático).
TIPOS_AUTOMATICOS = [
    ("atraso", "Atraso", "info", True, "Entrada acima da tolerância do turno (gravidade pelos minutos de atraso)."),
    ("falta", "Falta", "atencao", False, "Operador ativo, visto no ponto nos últimos 14 dias, sem jornada num dia fechado."),
    ("pausa_excedida", "Pausa excedida", "atencao", True, "Tempo total de pausas ou almoço acima da meta da equipe."),
    ("tma_acima", "TMA acima da meta", "atencao", True, "Tempo médio de atendimento do dia acima da meta da equipe."),
    ("tempo_reacao_alto", "Tempo de reação alto", "atencao", True, "Tempo médio de reação do operador acima da meta."),
    ("nota_baixa", "Nota baixa", "atencao", True, "Avaliação do script com nota abaixo da mínima da equipe."),
    ("falha_critica", "Falha crítica", "critico", True, "Avaliação do script com falha crítica marcada."),
    ("divergencia_tabulacao", "Divergência de tabulação", "atencao", True, "Taxa de divergência do dia acima da meta."),
    ("nao_ligar_ignorado", "Pedido de não ligar sem registro", "critico", True,
     "Cliente pediu para não ser contatado e a tabulação não registrou (LGPD)."),
    ("ligacoes_curtas", "Muitas ligações curtas", "atencao", True, "Percentual de ligações curtas acima da meta."),
    ("mudas_excesso", "Muitas ligações mudas", "atencao", True, "Percentual de ligações mudas acima da meta."),
    ("baixo_volume", "Baixo volume de ligações", "atencao", True, "Menos ligações que o mínimo diário de quem trabalhou."),
]
SISTEMA = "sistema"  # anulado_por dos eventos que o próprio sistema anulou (a condição deixou de existir)


class ErroEvento(Exception):
    """Regra de negócio violada; `status` é o código HTTP sugerido."""

    def __init__(self, mensagem: str, status: int = 422):
        super().__init__(mensagem)
        self.status = status


def seed_tipos(db: Session) -> bool:
    """Cria os tipos de fábrica que faltam (idempotente: não mexe no que o administrador já editou)."""
    existentes = set(db.scalars(select(EventoTipo.codigo)))
    novos = [EventoTipo(codigo=c, nome=n, origem="manual", gravidade_padrao=g, ativo=True, sistema=True,
                        ordem=i * 10, descricao=d)
             for i, (c, n, g, d) in enumerate(TIPOS_MANUAIS, start=1) if c not in existentes]
    existentes |= {t.codigo for t in novos}
    base = len(TIPOS_MANUAIS) + 1
    auto = [EventoTipo(codigo=c, nome=n, origem="automatico", gravidade_padrao=g, ativo=a, sistema=True,
                       ordem=(base + i) * 10, descricao=d)
            for i, (c, n, g, a, d) in enumerate(TIPOS_AUTOMATICOS) if c not in existentes]
    db.add_all(novos + auto)
    return bool(novos or auto)


def gerar_automaticos(db: Session, dia: date, parcial: bool = False) -> dict:
    """Gera/atualiza/anula os apontamentos automáticos do dia (idempotente). Ver services/eventos_automaticos."""
    from . import eventos_automaticos

    return eventos_automaticos.gerar(db, dia, parcial)


# --------------------------------------------------------------------------- escrita
def _tipo_manual(db: Session, codigo: str) -> EventoTipo:
    t = db.get(EventoTipo, (codigo or "").strip())
    if t is None:
        raise ErroEvento("Tipo de apontamento inexistente.")
    if t.origem != "manual":
        raise ErroEvento("Este tipo é registrado automaticamente pelo sistema.")
    if not t.ativo:
        raise ErroEvento(f"O tipo \"{t.nome}\" está desativado.")
    return t


def _gravidade(g: str | None, padrao: str) -> str:
    g = g or padrao
    if g not in GRAVIDADES:
        raise ErroEvento("Gravidade inválida (use info, atencao ou critico).")
    return g


def _data(d: date | None) -> date:
    hoje = agora().date()
    d = d or hoje
    if d > hoje:
        raise ErroEvento("A data do apontamento não pode estar no futuro.")
    return d


def _operador(db: Session, nome: str) -> tuple[str, str, str | None]:
    """(chave, nome, equipe conhecida). Usa o nome cadastrado quando o operador é conhecido."""
    nome = " ".join((nome or "").split())
    k = chave(nome)
    if not k:
        raise ErroEvento("Informe o operador.")
    op = db.get(Operador, k)
    if op:
        return k, op.nome, op.grupo or None
    ult = db.execute(select(Call.operador_nome, Call.grupo_origem).where(Call.operador_nome.is_not(None))
                     .where(func.upper(Call.operador_nome) == nome.upper())
                     .order_by(Call.data_ligacao.desc()).limit(1)).first()
    return (k, ult[0] or nome, ult[1]) if ult else (k, nome, None)


def _ligacao(db: Session, call_id: int, k: str, grupos: list[str] | None) -> Call:
    c = db.get(Call, call_id)
    if c is None or not equipes.no_escopo(c, grupos):
        raise ErroEvento("Ligação não encontrada.")
    if chave(c.operador_nome) != k:
        raise ErroEvento("A ligação vinculada é de outro operador.")
    return c


def _grupo_do_evento(informado: str | None, conhecido: str | None, call: Call | None,
                     grupos: list[str] | None) -> str | None:
    grupo = (call.grupo_origem if call and call.grupo_origem else None) or conhecido or ((informado or "").strip() or None)
    if grupos is not None and grupo not in grupos:  # supervisor: só operadores das equipes dele
        raise ErroEvento("Este operador não é de uma equipe sua.", 403)
    return grupo


def criar_manual(db: Session, *, operador_nome: str, tipo: str, titulo: str, descricao: str | None = None,
                 gravidade: str | None = None, data: date | None = None, call_id: int | None = None,
                 grupo: str | None = None, valor: float | None = None, meta: float | None = None,
                 autor_id: int | None = None, autor_nome: str | None = None,
                 grupos: list[str] | None = None) -> OperadorEvento:
    titulo = (titulo or "").strip()
    if not titulo:
        raise ErroEvento("Informe o título do apontamento.")
    t = _tipo_manual(db, tipo)
    k, nome, conhecido = _operador(db, operador_nome)
    call = _ligacao(db, call_id, k, grupos) if call_id else None
    ev = OperadorEvento(
        operador_chave=k, operador_nome=nome, grupo=_grupo_do_evento(grupo, conhecido, call, grupos),
        tipo=t.codigo, origem="manual", gravidade=_gravidade(gravidade, t.gravidade_padrao), titulo=titulo[:TITULO_MAX],
        descricao=(descricao or "").strip() or None, data=_data(data), call_id=call.id if call else None,
        valor=valor, meta=meta, autor_id=autor_id, autor_nome=autor_nome, criado_em=agora())
    db.add(ev)
    db.flush()
    return ev


def editar(db: Session, ev: OperadorEvento, campos: dict, grupos: list[str] | None = None) -> OperadorEvento:
    """Altera um apontamento manual ainda válido. `campos` traz só o que mudou."""
    if ev.origem != "manual":
        raise ErroEvento("Só apontamentos manuais podem ser editados.", 409)
    if ev.anulado_em:
        raise ErroEvento("Apontamento anulado não pode ser editado.", 409)
    if campos.get("tipo") and campos["tipo"] != ev.tipo:
        ev.tipo = _tipo_manual(db, campos["tipo"]).codigo
    if "titulo" in campos:
        titulo = (campos["titulo"] or "").strip()
        if not titulo:
            raise ErroEvento("Informe o título do apontamento.")
        ev.titulo = titulo[:TITULO_MAX]
    if "descricao" in campos:
        ev.descricao = (campos["descricao"] or "").strip() or None
    if campos.get("gravidade"):
        ev.gravidade = _gravidade(campos["gravidade"], ev.gravidade)
    if campos.get("data"):
        ev.data = _data(campos["data"])
    if "valor" in campos:
        ev.valor = campos["valor"]
    if "meta" in campos:
        ev.meta = campos["meta"]
    if "call_id" in campos:
        ev.call_id = _ligacao(db, campos["call_id"], ev.operador_chave, grupos).id if campos["call_id"] else None
    ev.atualizado_em = agora()
    db.flush()
    return ev


def anular(db: Session, ev: OperadorEvento, motivo: str, por: str | None) -> OperadorEvento:
    motivo = (motivo or "").strip()
    if len(motivo) < MOTIVO_MIN:
        raise ErroEvento("Informe o motivo da anulação.")
    if ev.anulado_em:
        raise ErroEvento("Este apontamento já foi anulado.", 409)
    ev.anulado_em, ev.anulado_por, ev.anulado_motivo = agora(), por, motivo
    db.flush()
    return ev


# --------------------------------------------------------------------------- consulta
def _filtrar(stmt, *, grupos: list[str] | None = None, operador: str | None = None, grupo: str | None = None,
             tipo: str | None = None, origem: str | None = None, gravidade: str | None = None,
             data_inicio: date | None = None, data_fim: date | None = None, incluir_anulados: bool = False,
             q: str | None = None):
    E = OperadorEvento
    if grupos is not None:  # supervisor: só as equipes dele (lista vazia = nada)
        stmt = stmt.where(E.grupo.in_(grupos)) if grupos else stmt.where(E.id < 0)
    if operador:
        stmt = stmt.where(E.operador_chave == chave(operador))
    if grupo:
        stmt = stmt.where(E.grupo == grupo)
    if tipo:
        stmt = stmt.where(E.tipo == tipo)
    if origem:
        stmt = stmt.where(E.origem == origem)
    if gravidade:
        stmt = stmt.where(E.gravidade == gravidade)
    if data_inicio:
        stmt = stmt.where(E.data >= data_inicio)
    if data_fim:
        stmt = stmt.where(E.data <= data_fim)
    if not incluir_anulados:
        stmt = stmt.where(E.anulado_em.is_(None))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(E.titulo.ilike(like), E.descricao.ilike(like)))
    return stmt


def listar(db: Session, filtros: dict, grupos: list[str] | None = None, page: int = 1,
           page_size: int = 50) -> tuple[int, list[OperadorEvento]]:
    """Página de apontamentos, do mais recente para o mais antigo. Devolve (total, itens)."""
    page, page_size = max(1, page), max(1, min(page_size, 500))
    base = _filtrar(select(OperadorEvento), grupos=grupos, **filtros)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    itens = db.scalars(base.order_by(OperadorEvento.data.desc(), OperadorEvento.id.desc())
                       .offset((page - 1) * page_size).limit(page_size)).all()
    return total, list(itens)


def timeline(db: Session, nome: str, filtros: dict | None = None, grupos: list[str] | None = None,
             limite: int = 500) -> tuple[int, list[OperadorEvento]]:
    """Linha do tempo de um operador (mais recente primeiro; só o escopo visível para quem consulta)."""
    return listar(db, {**(filtros or {}), "operador": nome}, grupos, 1, limite)


def contagem(db: Session, ini: date | None, fim: date | None, grupos: list[str] | None = None) -> list[dict]:
    """Apontamentos válidos por operador e gravidade no período (base para os indicadores do L6b)."""
    E = OperadorEvento

    def soma(g):
        return func.sum(case((E.gravidade == g, 1), else_=0))

    stmt = _filtrar(select(E.operador_chave, func.max(E.operador_nome), func.max(E.grupo), func.count(E.id),
                           soma("info"), soma("atencao"), soma("critico")),
                    grupos=grupos, data_inicio=ini, data_fim=fim).group_by(E.operador_chave)
    linhas = [{"operador_chave": k, "operador": n, "grupo": g, "total": t, "info": i or 0, "atencao": a or 0,
               "critico": c or 0} for k, n, g, t, i, a, c in db.execute(stmt).all()]
    return sorted(linhas, key=lambda r: (-r["critico"], -r["atencao"], r["operador"]))


def contagem_por_origem(db: Session, ini: date | None, fim: date | None, grupos: list[str] | None = None) -> dict[str, dict]:
    """Apontamentos válidos por operador: {chave: {manual, automatico, critico}} (painel de desempenho)."""
    E = OperadorEvento
    stmt = _filtrar(select(E.operador_chave, func.sum(case((E.origem == "manual", 1), else_=0)),
                           func.sum(case((E.origem == "automatico", 1), else_=0)),
                           func.sum(case((E.gravidade == "critico", 1), else_=0))),
                    grupos=grupos, data_inicio=ini, data_fim=fim).group_by(E.operador_chave)
    return {k: {"manual": int(m or 0), "automatico": int(a or 0), "critico": int(c or 0)}
            for k, m, a, c in db.execute(stmt).all()}


# --------------------------------------------------------------------------- serialização
def serializar(ev: OperadorEvento, tipos: dict[str, EventoTipo] | None = None,
               calls: dict[int, Call] | None = None) -> dict:
    t = (tipos or {}).get(ev.tipo)
    c = (calls or {}).get(ev.call_id) if ev.call_id else None
    return {
        "id": ev.id, "operador": ev.operador_nome, "operador_chave": ev.operador_chave, "grupo": ev.grupo,
        "tipo": ev.tipo, "tipo_nome": t.nome if t else ev.tipo, "origem": ev.origem, "gravidade": ev.gravidade,
        "titulo": ev.titulo, "descricao": ev.descricao, "data": ev.data.isoformat(), "call_id": ev.call_id,
        "call_data": c.data_ligacao.isoformat() if c and c.data_ligacao else None,
        "valor": ev.valor, "meta": ev.meta, "detalhe": ev.detalhe,
        "autor_id": ev.autor_id, "autor_nome": ev.autor_nome,
        "criado_em": ev.criado_em.isoformat() if ev.criado_em else None,
        "atualizado_em": ev.atualizado_em.isoformat() if ev.atualizado_em else None,
        "anulado": ev.anulado_em is not None, "anulado_em": ev.anulado_em.isoformat() if ev.anulado_em else None,
        "anulado_por": ev.anulado_por, "anulado_motivo": ev.anulado_motivo,
    }


def serializar_lista(db: Session, itens: list[OperadorEvento]) -> list[dict]:
    tipos = {t.codigo: t for t in db.scalars(select(EventoTipo))}
    ids = {e.call_id for e in itens if e.call_id}
    calls = {c.id: c for c in db.scalars(select(Call).where(Call.id.in_(ids)))} if ids else {}
    return [serializar(e, tipos, calls) for e in itens]


def serializar_tipo(t: EventoTipo) -> dict:
    return {"codigo": t.codigo, "nome": t.nome, "origem": t.origem, "gravidade_padrao": t.gravidade_padrao,
            "ativo": t.ativo, "sistema": t.sistema, "ordem": t.ordem, "descricao": t.descricao}
