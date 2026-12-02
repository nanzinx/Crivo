"""Escopo por equipe (P2/L5): o supervisor só vê as ligações, avaliações e feedbacks das equipes dele.

A unidade de filtro continua sendo o grupo do Argus (`calls.grupo_origem`). O supervisor enxerga a união de:
- grupos ligados direto a ele (`SupervisorGrupo`);
- grupos das equipes ATIVAS criadas pelo admin (`Equipe`/`EquipeGrupo`) às quais ele está vinculado (`SupervisorEquipe`).
Admin, monitora e leitura veem tudo. Supervisor sem vínculo nenhum não vê nada.
"""
from sqlalchemy import false, select
from sqlalchemy.orm import Session

from ..models import Call, Equipe, EquipeGrupo, Operador, SupervisorEquipe, SupervisorGrupo, Usuario


class ConflitoEquipe(Exception):
    """Regra de negócio violada (nome repetido, grupo já em outra equipe). A API devolve 409."""


def grupos_do(db: Session, usuario_id: int) -> list[str]:
    """Só os grupos ligados direto ao supervisor (a tela de usuários edita esta lista)."""
    return list(db.scalars(select(SupervisorGrupo.grupo).where(SupervisorGrupo.usuario_id == usuario_id)
                           .order_by(SupervisorGrupo.grupo)))


def grupos_das_equipes_do(db: Session, usuario_id: int) -> list[str]:
    """Grupos das equipes ativas vinculadas ao supervisor."""
    return list(db.scalars(select(EquipeGrupo.grupo)
                           .join(Equipe, Equipe.id == EquipeGrupo.equipe_id)
                           .join(SupervisorEquipe, SupervisorEquipe.equipe_id == Equipe.id)
                           .where(SupervisorEquipe.usuario_id == usuario_id, Equipe.ativa.is_(True))))


def escopo(db: Session, usuario: Usuario | None) -> list[str] | None:
    """None = sem restrição. Lista (pode ser vazia) = só esses grupos."""
    if usuario is None or usuario.papel != "supervisor":
        return None
    return sorted(set(grupos_do(db, usuario.id)) | set(grupos_das_equipes_do(db, usuario.id)))


def filtro(grupos: list[str]):
    """Condição SQL "ligação de um destes grupos" (lista vazia = nenhuma)."""
    return Call.grupo_origem.in_(grupos) if grupos else false()


def no_escopo(call: Call, grupos: list[str] | None) -> bool:
    return grupos is None or (call.grupo_origem is not None and call.grupo_origem in grupos)


def definir(db: Session, usuario_id: int, grupos: list[str]) -> list[str]:
    limpos = sorted({g.strip() for g in grupos if g and g.strip()})
    db.query(SupervisorGrupo).filter(SupervisorGrupo.usuario_id == usuario_id).delete()
    db.add_all(SupervisorGrupo(usuario_id=usuario_id, grupo=g) for g in limpos)
    db.flush()
    return limpos


# --------------------------------------------------------------------------- equipes criadas pelo admin (L5)
def _limpar(grupos: list[str] | None) -> list[str]:
    return sorted({g.strip() for g in (grupos or []) if g and g.strip()})


def _nome_valido(db: Session, nome: str, ignorar_id: int | None = None) -> str:
    nome = (nome or "").strip()
    if not nome:
        raise ConflitoEquipe("Informe o nome da equipe.")
    outra = db.scalars(select(Equipe).where(Equipe.nome == nome)).first()
    if outra and outra.id != ignorar_id:
        raise ConflitoEquipe(f"Já existe uma equipe chamada “{nome}”.")
    return nome[:128]


def _trocar_grupos(db: Session, equipe: Equipe, grupos: list[str]) -> list[str]:
    limpos = _limpar(grupos)
    if limpos:
        ocupados = db.execute(select(EquipeGrupo.grupo, Equipe.nome).join(Equipe, Equipe.id == EquipeGrupo.equipe_id)
                              .where(EquipeGrupo.grupo.in_(limpos), EquipeGrupo.equipe_id != equipe.id)
                              .order_by(EquipeGrupo.grupo)).all()
        if ocupados:
            raise ConflitoEquipe("; ".join(f"O grupo “{g}” já está na equipe “{n}”." for g, n in ocupados))
    db.query(EquipeGrupo).filter(EquipeGrupo.equipe_id == equipe.id).delete()
    db.flush()
    db.add_all(EquipeGrupo(equipe_id=equipe.id, grupo=g) for g in limpos)
    db.flush()
    return limpos


def criar(db: Session, nome: str, descricao: str | None = None, grupos: list[str] | None = None) -> Equipe:
    eq = Equipe(nome=_nome_valido(db, nome), descricao=(descricao or "").strip()[:500] or None, ativa=True)
    db.add(eq)
    db.flush()
    _trocar_grupos(db, eq, grupos or [])
    return eq


def editar(db: Session, equipe: Equipe, nome: str | None = None, descricao: str | None = None,
           grupos: list[str] | None = None) -> Equipe:
    """Só mexe no que vier (None = não muda). `descricao` vazia limpa o texto."""
    if nome is not None:
        equipe.nome = _nome_valido(db, nome, equipe.id)
    if descricao is not None:
        equipe.descricao = descricao.strip()[:500] or None
    if grupos is not None:
        _trocar_grupos(db, equipe, grupos)
    db.flush()
    return equipe


def ativar(db: Session, equipe: Equipe, ativa: bool = True) -> Equipe:
    equipe.ativa = ativa
    db.flush()
    return equipe


def desativar(db: Session, equipe: Equipe) -> Equipe:
    return ativar(db, equipe, False)


def excluir(db: Session, equipe: Equipe) -> None:
    """Apaga a equipe e os vínculos (grupos e supervisores). Os grupos voltam a ficar sem equipe."""
    db.query(EquipeGrupo).filter(EquipeGrupo.equipe_id == equipe.id).delete()
    db.query(SupervisorEquipe).filter(SupervisorEquipe.equipe_id == equipe.id).delete()
    db.delete(equipe)
    db.flush()


def definir_do_supervisor(db: Session, usuario_id: int, equipe_ids: list[int]) -> list[int]:
    """Troca as equipes do supervisor. Id que não existe é erro (409), não é ignorado em silêncio."""
    ids = sorted(set(equipe_ids))
    if ids:
        achadas = set(db.scalars(select(Equipe.id).where(Equipe.id.in_(ids))))
        faltam = [i for i in ids if i not in achadas]
        if faltam:
            raise ConflitoEquipe(f"Equipe não encontrada: {', '.join(map(str, faltam))}.")
    db.query(SupervisorEquipe).filter(SupervisorEquipe.usuario_id == usuario_id).delete()
    db.add_all(SupervisorEquipe(usuario_id=usuario_id, equipe_id=i) for i in ids)
    db.flush()
    return ids


def equipes_do(db: Session, usuario_id: int) -> list[int]:
    return list(db.scalars(select(SupervisorEquipe.equipe_id).where(SupervisorEquipe.usuario_id == usuario_id)
                           .order_by(SupervisorEquipe.equipe_id)))


def conhecidos(db: Session) -> list[str]:
    """Grupos do Argus vistos em ligações ou operadores."""
    vistos = set(db.scalars(select(Call.grupo_origem).where(Call.grupo_origem.is_not(None)).distinct()))
    vistos |= set(db.scalars(select(Operador.grupo).where(Operador.grupo.is_not(None)).distinct()))
    return sorted(g for g in vistos if g and g.strip())


def mapa_grupo_equipe(db: Session) -> dict[str, str]:
    """{grupo: nome da equipe}. Grupo conhecido (ligações/operadores) sem equipe ativa aparece com o próprio nome."""
    mapa = {g: g for g in conhecidos(db)}
    mapa.update({g: n for g, n in db.execute(select(EquipeGrupo.grupo, Equipe.nome)
                                             .join(Equipe, Equipe.id == EquipeGrupo.equipe_id)
                                             .where(Equipe.ativa.is_(True)))})
    return mapa


def serializar(db: Session, equipe: Equipe) -> dict:
    grupos = list(db.scalars(select(EquipeGrupo.grupo).where(EquipeGrupo.equipe_id == equipe.id).order_by(EquipeGrupo.grupo)))
    sups = db.execute(select(Usuario.id, Usuario.nome).join(SupervisorEquipe, SupervisorEquipe.usuario_id == Usuario.id)
                      .where(SupervisorEquipe.equipe_id == equipe.id).order_by(Usuario.nome)).all()
    return {"id": equipe.id, "nome": equipe.nome, "descricao": equipe.descricao, "ativa": equipe.ativa,
            "grupos": grupos, "supervisores": [{"id": i, "nome": n} for i, n in sups]}
