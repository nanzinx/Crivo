"""Amostragem inteligente da fila da monitoria: o que vale ouvir primeiro.

Ordem (padrão "prioridade"):
1. rascunhos em andamento;
2. cota: operadores com menos de `cota_semanal` avaliações na semana entram em rodízio (ninguém fica sem monitoria);
3. o resto por sinais de risco (tabulação que não combina com a duração, operador com nota baixa ou em queda);
4. `fila_sorteio_pct`% das posições sorteadas (sorteio fixo no dia), para a monitoria não ficar previsível.
Cada ligação leva os motivos de estar onde está.
"""
import random
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Avaliacao, Call
from . import metas, ponto, tabulacoes

SEM_CONTATO = {"MUDA_OU_CAIXA", "LIGACAO_MUDA", "CAIXA_POSTAL"}
LONGA_SEG = 60  # "muda/caixa postal" com mais que isso merece ser ouvida


@dataclass
class Item:
    call: Call
    pontos: float = 0
    motivos: list[str] = field(default_factory=list)


def _notas_por_operador(db: Session, hoje: date) -> dict[str, tuple[float | None, float | None, float | None]]:
    """(média 30 dias, média das últimas 2 semanas, média das 2 anteriores) das avaliações do script, por operador."""
    desde = datetime.combine(hoje - timedelta(days=30), time.min)
    corte = datetime.combine(hoje - timedelta(days=14), time.min)
    rows = db.execute(select(Call.operador_nome, Avaliacao.nota, Avaliacao.finalizada_em)
                      .join(Call, Call.id == Avaliacao.call_id)
                      .where(Avaliacao.status == "finalizada", Avaliacao.nota.is_not(None),
                             Avaliacao.finalizada_em >= desde)).all()
    acc: dict[str, list] = {}
    for nome, nota, quando in rows:
        acc.setdefault(ponto.chave(nome), []).append((nota, quando >= corte))
    media = lambda xs: sum(xs) / len(xs) if xs else None  # noqa: E731
    return {k: (media([n for n, _ in v]), media([n for n, r in v if r]), media([n for n, r in v if not r]))
            for k, v in acc.items()}


def feitas_na_semana(db: Session, hoje: date) -> dict[str, int]:
    """Avaliações finalizadas (ou não avaliáveis) desde segunda-feira, por operador."""
    segunda = datetime.combine(hoje - timedelta(days=hoje.weekday()), time.min)
    out: dict[str, int] = {}
    for (nome,) in db.execute(select(Call.operador_nome).join(Avaliacao, Avaliacao.call_id == Call.id)
                              .where(Avaliacao.finalizada_em >= segunda,
                                     Avaliacao.status.in_(("finalizada", "nao_avaliavel")))):
        k = ponto.chave(nome)
        out[k] = out.get(k, 0) + 1
    return out


def pontuar(db: Session, calls: list[Call], hoje: date) -> list[Item]:
    curta = metas.valor(db, "curta_seg") or 10
    nota_min = metas.valor(db, "nota_minima") or 0
    notas = _notas_por_operador(db, hoje)
    itens = []
    for c in calls:
        it = Item(c)
        tab, dur = c.tabulacao_normalizada, c.duracao_segundos
        if tab in SEM_CONTATO and dur is not None and dur >= LONGA_SEG:
            it.pontos += 30
            it.motivos.append(f"tabulou muda/caixa postal, mas durou {int(dur // 60)}min{int(dur % 60):02d}s")
        elif tab in tabulacoes.CONVERSA and dur is not None and dur < curta:
            it.pontos += 25
            it.motivos.append("curta demais para a tabulação")
        elif tab == "NAO_TABULADO" and dur is not None and dur >= LONGA_SEG:
            it.pontos += 20
            it.motivos.append("não tabulou")
        elif tab in SEM_CONTATO and dur is not None and dur < 15:
            it.pontos -= 10  # muda curtinha: pouco a aprender
        m30, recente, antes = notas.get(ponto.chave(c.operador_nome), (None, None, None))
        if m30 is not None and m30 < nota_min:
            it.pontos += 15
            it.motivos.append("operador com nota baixa")
        elif recente is not None and antes is not None and antes - recente >= 10:
            it.pontos += 10
            it.motivos.append("nota do operador em queda")
        itens.append(it)
    return itens


def ordenar(db: Session, calls: list[Call], hoje: date, cota: int, sorteio_pct: int) -> list[Item]:
    rasc = [Item(c, motivos=["rascunho em andamento"]) for c in calls if c.status == "em_avaliacao"]
    resto = pontuar(db, [c for c in calls if c.status != "em_avaliacao"], hoje)
    data_ = lambda it: it.call.data_ligacao or datetime.max  # noqa: E731
    resto.sort(key=lambda it: (-it.pontos, data_(it), it.call.id))

    # cota: rodízio entre operadores abaixo da cota da semana, o melhor de cada um primeiro
    feitas = feitas_na_semana(db, hoje)
    por_op: dict[str, list[Item]] = {}
    for it in resto:
        por_op.setdefault(ponto.chave(it.call.operador_nome), []).append(it)
    falta = {k: max(0, cota - feitas.get(k, 0)) for k in por_op if k}
    cota_lista: list[Item] = []
    while any(falta[k] > 0 and por_op[k] for k in falta):
        for k in sorted(falta, key=lambda k: (-falta[k], k)):
            if falta[k] > 0 and por_op[k]:
                it = por_op[k].pop(0)
                it.motivos.insert(0, f"cota da semana ({feitas.get(k, 0)} de {cota})")
                cota_lista.append(it)
                falta[k] -= 1
    usados = {id(i) for i in cota_lista}
    resto = cota_lista + [it for it in resto if id(it) not in usados]

    # sorteio fixo no dia: a cada N posições, uma ligação sorteada do que sobrou
    if sorteio_pct > 0 and len(resto) > 2:
        passo = max(2, round(100 / sorteio_pct))
        rng = random.Random(hoje.toordinal())
        final, pool = [], list(resto)
        while pool:
            if (len(final) + 1) % passo == 0 and len(pool) > 1:
                it = pool.pop(rng.randrange(1, len(pool)))
                it.motivos.insert(0, "sorteio")
            else:
                it = pool.pop(0)
            final.append(it)
        resto = final
    return rasc + resto
