"""Resultados novos a partir de "Outros".

A monitora marca "Outros" e descreve o que foi. Aqui as descrições são agrupadas (textos iguais ou muito parecidos)
para o admin decidir: criar um resultado novo com um grupo ou juntar o grupo num resultado que já existe.
Quem cria somos nós (o admin): nada vira resultado sozinho.
"""
import re
import unicodedata
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Avaliacao, Call, ResultadoExtra, SubcategoriaExtra
from ..taxonomy import CATEGORIES, registrar_extras
from . import tabulacoes

SEMELHANCA = 0.82  # textos com essa semelhança (0 a 1) caem no mesmo grupo
_PALAVRAS_VAZIAS = {"o", "a", "os", "as", "de", "da", "do", "das", "dos", "e", "que", "um", "uma", "no", "na", "em",
                    "pra", "para", "com", "por", "ja", "foi", "era", "cliente", "senhor", "senhora", "ele", "ela"}


def normalizar(texto: str | None) -> str:
    t = "".join(c for c in unicodedata.normalize("NFD", (texto or "").lower()) if unicodedata.category(c) != "Mn")
    palavras = [p for p in re.findall(r"[a-z0-9]+", t) if p not in _PALAVRAS_VAZIAS]
    return " ".join(palavras)


def _parecidos(a: str, b: str) -> bool:
    """Mesmo assunto: textos quase iguais ou um contido no outro (ex.: "pediu boleto" × "pediu boleto atrasado")."""
    if SequenceMatcher(None, a, b).ratio() >= SEMELHANCA:
        return True
    ta, tb = set(a.split()), set(b.split())
    menor, maior = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return len(menor) >= 2 and menor <= maior


def carregar(db: Session) -> None:
    """Põe os resultados criados na taxonomia (validação, rótulos, filtros, Desempenho). Chamado ao subir e ao criar."""
    from . import desempenho
    extras = db.scalars(select(ResultadoExtra).order_by(ResultadoExtra.id)).all()
    subs = db.scalars(select(SubcategoriaExtra).order_by(SubcategoriaExtra.id)).all()
    registrar_extras([(e.codigo, e.label) for e in extras], [(s.categoria, s.codigo, s.label) for s in subs])
    tabulacoes.CONVERSA |= {e.codigo for e in extras if e.conversa}
    desempenho.atualizar_colunas()


def agrupar(db: Session) -> list[dict]:
    """Ligações avaliadas como "Outros", agrupadas pela descrição (as maiores primeiro)."""
    rows = db.execute(select(Call.id, Call.outros_descricao, Call.operador_nome, Call.data_ligacao)
                      .where(Call.categoria == "OUTROS").order_by(Call.data_ligacao.desc())).all()
    grupos: list[dict] = []
    for cid, texto, operador, quando in rows:
        n = normalizar(texto) or "(sem descrição)"
        alvo = next((g for g in grupos if g["chave"] == n), None) or next(
            (g for g in grupos if _parecidos(g["chave"], n)), None)
        if alvo is None:
            alvo = {"chave": n, "textos": {}, "ligacoes": []}
            grupos.append(alvo)
        t = (texto or "").strip() or "(sem descrição)"
        alvo["textos"][t] = alvo["textos"].get(t, 0) + 1
        alvo["ligacoes"].append({"id": cid, "texto": t, "operador": operador,
                                 "data": quando.isoformat() if quando else None})
    out = []
    for g in grupos:
        textos = sorted(g["textos"].items(), key=lambda kv: -kv[1])
        out.append({"chave": g["chave"], "rotulo": textos[0][0], "total": len(g["ligacoes"]),
                    "textos": [{"texto": t, "n": n} for t, n in textos], "exemplos": g["ligacoes"][:5],
                    "ids": [l["id"] for l in g["ligacoes"]]})
    return sorted(out, key=lambda g: -g["total"])


def codigo_para(label: str) -> str:
    base = normalizar(label).upper().replace(" ", "_")[:34] or "RESULTADO"
    return base


def criar(db: Session, label: str, conversa: bool, autor: str | None) -> ResultadoExtra:
    label = " ".join(label.split())[:80]
    if not label:
        raise ValueError("Dê um nome ao resultado.")
    if any(v["label"].casefold() == label.casefold() for v in CATEGORIES.values()):
        raise ValueError(f"Já existe um resultado chamado \"{label}\".")
    codigo, n = codigo_para(label), 2
    while codigo in CATEGORIES:
        codigo = f"{codigo_para(label)[:36]}_{n}"
        n += 1
    e = ResultadoExtra(codigo=codigo, label=label, conversa=conversa, criado_por=autor)
    db.add(e)
    db.flush()
    carregar(db)
    return e


def criar_sub(db: Session, categoria: str, label: str, autor: str | None) -> str:
    """Nova subcategoria dentro de um resultado. Devolve o código."""
    label = " ".join(label.split())[:80]
    if categoria not in CATEGORIES or categoria == "OUTROS":
        raise ValueError("Resultado inválido para a subcategoria.")
    if not label:
        raise ValueError("Dê um nome à subcategoria.")
    subs = CATEGORIES[categoria]["subs"]
    if any(v.casefold() == label.casefold() for v in subs.values()):
        raise ValueError(f"\"{label}\" já existe em {CATEGORIES[categoria]['label']}.")
    codigo, n = codigo_para(label)[:56], 2
    while codigo in subs:
        codigo = f"{codigo_para(label)[:54]}_{n}"
        n += 1
    db.add(SubcategoriaExtra(categoria=categoria, codigo=codigo, label=label, criado_por=autor))
    db.flush()
    carregar(db)
    return codigo


def aplicar(db: Session, ids: list[int], destino: str, subcategoria: str | None = None) -> int:
    """Passa as ligações "Outros" de `ids` para o resultado `destino` e recalcula a divergência de cada uma."""
    from . import pipeline
    if destino not in CATEGORIES or destino == "OUTROS":
        raise ValueError("Resultado de destino inválido.")
    n = 0
    for c in db.scalars(select(Call).where(Call.id.in_(ids), Call.categoria == "OUTROS")):
        a = db.get(Avaliacao, c.avaliacao_id) if c.avaliacao_id else None
        if a is not None:
            a.categoria, a.subcategoria = destino, subcategoria
        c.categoria, c.subcategoria = destino, subcategoria  # a descrição fica guardada (histórico)
        pipeline.atualizar_divergencia(db, c)
        n += 1
    return n
