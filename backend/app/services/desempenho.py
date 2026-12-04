"""Painel "Desempenho" (L7): uma planilha viva com um operador (ou uma equipe) por linha e os indicadores em colunas.

Grupos de colunas: Volume, Tempo, Qualidade, Resultados, Ponto e Apontamentos. Cada célula traz o valor e o status
(`ok | atencao | ruim | sem_dado | sem_meta`) calculado por `metas.classificar` com a meta da equipe do operador
(equipe > global > padrão). A linha de uma equipe (e o total) não é média de médias: somam-se os numeradores e os
denominadores dos operadores, o que equivale à média ponderada pelo volume de cada indicador.

Regras de cálculo (as mesmas dos alertas e da tela de supervisão):
- TMA = duração média das ligações com pelo menos `curta_seg`; TMO ainda não existe (o Argus não traz o pós-atendimento);
- % divergência = divergentes / avaliadas com tabulação; % mudas = mudas / avaliadas; % curtas = curtas / com duração;
- nota, falha crítica e venda vêm das avaliações do script finalizadas (data da ligação);
- ponto vem de `ponto.relatorio` dia a dia (atraso, TMP e almoço); operador sem ponto no período fica "sem dado".
"""
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from sqlalchemy import and_, case, false, func, select
from sqlalchemy.orm import Session

from ..models import Avaliacao, Call, Operador, OperadorEvento, PontoJornada
from ..taxonomy import CATEGORIES
from . import equipes, eventos, metas, ponto
from .avaliacoes import AVALIADA
from .ponto import chave

PERIODO_MAX_DIAS = 92
AGRUPAMENTOS = ("operador", "equipe")
SEM_EQUIPE = "Sem equipe"


class PeriodoInvalido(ValueError):
    """Período fora do permitido; a API devolve 422."""


# --------------------------------------------------------------------------- colunas
@dataclass(frozen=True)
class Col:
    chave: str
    rotulo: str
    grupo: str
    unidade: str  # s | % | pts | min | n | por dia
    formato: str  # duracao | segundos | pct | decimal | inteiro
    meta: str | None = None  # chave em metas.METAS
    zero: str | None = None  # "ruim" | "atencao": qualquer valor acima de zero já é problema (sem meta configurável)


VOLUME, TEMPO, QUALIDADE, RESULTADOS, PONTO, APONT = "Volume", "Tempo", "Qualidade", "Resultados", "Ponto", "Apontamentos"

_FIXAS = [
    Col("ligacoes", "Ligações", VOLUME, "n", "inteiro"),
    Col("ligacoes_dia", "Ligações/dia", VOLUME, "n", "decimal", meta="ligacoes_min_dia"),
    Col("tma", "TMA", TEMPO, "s", "duracao", meta="tma_max_seg"),
    Col("tmo", "TMO", TEMPO, "s", "duracao", meta="tmo_max_seg"),
    Col("reacao", "Tempo de reação", TEMPO, "s", "segundos", meta="tempo_reacao_max_seg"),
    Col("avaliacoes", "Avaliações", QUALIDADE, "n", "inteiro"),
    Col("nota", "Nota média", QUALIDADE, "pts", "decimal", meta="nota_minima"),
    Col("falhas", "Falhas críticas", QUALIDADE, "n", "inteiro", zero="ruim"),
    Col("divergencia", "% divergência", QUALIDADE, "%", "pct", meta="divergencia_max_pct"),
    Col("mudas", "% mudas", QUALIDADE, "%", "pct", meta="mudas_max_pct"),
    Col("curtas", "% curtas", QUALIDADE, "%", "pct", meta="curtas_max_pct"),
]
_PONTO = [
    Col("dias_presentes", "Dias presentes", PONTO, "n", "inteiro"),
    Col("atrasos", "Atrasos", PONTO, "n", "inteiro", meta="atrasos_max_periodo"),
    Col("atrasos_min", "Min. de atraso", PONTO, "min", "inteiro"),
    Col("tmp", "TMP médio", PONTO, "s", "duracao", meta="pausa_max_min"),
    Col("almoco_acima", "Almoço acima da meta", PONTO, "n", "inteiro", zero="atencao"),
]
_APONT = [
    Col("apont_manuais", "Manuais", APONT, "n", "inteiro"),
    Col("apont_auto", "Automáticos", APONT, "n", "inteiro"),
    Col("apont_criticos", "Críticos", APONT, "n", "inteiro", zero="ruim"),
]


def _colunas() -> list[Col]:
    cats = [Col(f"cat_{c}", d["label"], RESULTADOS, "n", "inteiro") for c, d in CATEGORIES.items()]
    return _FIXAS + cats + [Col("vendas", "Vendas", RESULTADOS, "n", "inteiro")] + _PONTO + _APONT


COLUNAS = _colunas()


def atualizar_colunas() -> None:
    """Resultados novos (criados a partir de "Outros") ganham coluna própria."""
    COLUNAS[:] = _colunas()


class _Metas:
    """Valores vigentes das metas (equipe > global > padrão) lidos do banco uma única vez."""

    def __init__(self, db: Session):
        self._g = metas.definidos(db)
        self._padrao: dict[str, float] = {}

    def __call__(self, nome: str, grupo: str | None = None) -> float:
        if grupo and (nome, grupo) in self._g:
            return self._g[(nome, grupo)]
        if (nome, metas.GLOBAL) in self._g:
            return self._g[(nome, metas.GLOBAL)]
        if nome not in self._padrao:
            self._padrao[nome] = metas.padrao(nome)
        return self._padrao[nome]

    def da_coluna(self, col: Col, grupo: str | None) -> float | None:
        """Meta da coluna na unidade da coluna (TMP em segundos); None = sem meta."""
        if col.zero:
            return 0.0
        if not col.meta:
            return None
        v = self(col.meta, grupo)
        if col.chave == "tmp":
            return v * 60
        if col.chave == "ligacoes_dia" and v <= 0:
            return None  # 0 = desligado
        return v


def _status(col: Col, v: float | None, meta: float | None) -> str:
    if v is None:
        return "sem_dado"
    if meta is None:
        return "sem_meta"
    if col.zero:
        return col.zero if v > 0 else "ok"
    if col.chave == "tmp":  # a meta da pausa é em minutos
        return metas.classificar(col.meta, v / 60, meta / 60)
    return metas.classificar(col.meta, v, meta)


# --------------------------------------------------------------------------- acumuladores
@dataclass
class Acc:
    nome: str = ""
    n: int = 0
    dias: int = 0  # dias com ligação
    com_duracao: int = 0
    dur_longas: float = 0.0
    n_longas: int = 0
    curtas: int = 0
    reacao_soma: float = 0.0
    reacao_n: int = 0
    avaliadas: int = 0
    comparaveis: int = 0
    divergentes: int = 0
    mudas: int = 0
    cats: Counter = field(default_factory=Counter)
    av: int = 0
    nota_soma: float = 0.0
    nota_n: int = 0
    falhas: int = 0
    vendas: int = 0
    ponto_linhas: int = 0
    presentes: int = 0
    atrasos: int = 0
    atrasos_min: int = 0
    tmp_soma: float = 0.0
    tmp_n: int = 0
    almoco_acima: int = 0
    manuais: int = 0
    auto: int = 0
    criticos: int = 0
    operadores: int = 0
    # só para achar a equipe do operador
    grupos_ligacoes: Counter = field(default_factory=Counter)
    grupos_outros: Counter = field(default_factory=Counter)
    # linhas de ponto (atraso_min, tmp_seg, almoco_seg, grupo) até a equipe ser conhecida
    _ponto: list = field(default_factory=list, repr=False)

    def grupo(self) -> str | None:
        for c in (self.grupos_ligacoes, self.grupos_outros):
            if c:
                return max(sorted(c), key=c.get)
        return None

    def somar(self, o: "Acc") -> None:
        for f in ("n", "dias", "com_duracao", "dur_longas", "n_longas", "curtas", "reacao_soma", "reacao_n", "avaliadas",
                  "comparaveis", "divergentes", "mudas", "av", "nota_soma", "nota_n", "falhas", "vendas", "ponto_linhas",
                  "presentes", "atrasos", "atrasos_min", "tmp_soma", "tmp_n", "almoco_acima", "manuais", "auto", "criticos",
                  "operadores"):
            setattr(self, f, getattr(self, f) + getattr(o, f))
        self.cats.update(o.cats)


def _r(v: float | None, d: int = 1) -> float | None:
    return None if v is None else round(v, d)


def _valores(a: Acc) -> dict[str, float | None]:
    sem_ponto = a.ponto_linhas == 0
    v: dict[str, float | None] = {
        "ligacoes": a.n,
        "ligacoes_dia": _r(a.n / a.dias) if a.dias else None,
        "tma": _r(a.dur_longas / a.n_longas) if a.n_longas else None,
        "tmo": None,  # o Argus ainda não traz o tempo de pós-atendimento
        "reacao": _r(a.reacao_soma / a.reacao_n) if a.reacao_n else None,
        "avaliacoes": a.av,
        "nota": _r(a.nota_soma / a.nota_n) if a.nota_n else None,
        "falhas": a.falhas if a.av else None,
        "divergencia": _r(100 * a.divergentes / a.comparaveis) if a.comparaveis else None,
        "mudas": _r(100 * a.mudas / a.avaliadas) if a.avaliadas else None,
        "curtas": _r(100 * a.curtas / a.com_duracao) if a.com_duracao else None,
        "vendas": a.vendas if a.av else None,
        "dias_presentes": None if sem_ponto else a.presentes,
        "atrasos": None if sem_ponto else a.atrasos,
        "atrasos_min": None if sem_ponto else a.atrasos_min,
        "tmp": _r(a.tmp_soma / a.tmp_n) if a.tmp_n else None,
        "almoco_acima": None if sem_ponto else a.almoco_acima,
        "apont_manuais": a.manuais,
        "apont_auto": a.auto,
        "apont_criticos": a.criticos,
    }
    for c in CATEGORIES:
        v[f"cat_{c}"] = a.cats.get(c, 0) if a.avaliadas else None
    return v


def _celulas(a: Acc, m: _Metas, grupo: str | None) -> dict[str, dict]:
    vals = _valores(a)
    out = {}
    for col in COLUNAS:
        meta = m.da_coluna(col, grupo)
        out[col.chave] = {"v": vals[col.chave], "status": _status(col, vals[col.chave], meta), "meta": meta}
    return out


def limiares(col: Col, meta: float | None) -> tuple[str, float, float] | None:
    """(sentido, limite de atenção, limite de "ruim") em torno da meta, para a formatação condicional da planilha."""
    if meta is None:
        return None
    if col.zero:
        return "max", 0.0, 0.0
    faixa_pct = metas.METAS[col.meta][4]
    folga = abs(meta) * faixa_pct / 100
    sentido = metas.METAS[col.meta][2]
    return (sentido, meta, meta + folga) if sentido == "max" else (sentido, meta, meta - folga)


# --------------------------------------------------------------------------- coleta
VIRTUAL = re.compile(r"\bVIRTUAL\b")  # "OPER VIRTUAL 12", "OPERADOR VIRTUAL - DTMF"

def validar_periodo(ini: date, fim: date) -> None:
    if fim < ini:
        raise PeriodoInvalido("A data final não pode ser anterior à inicial.")
    if (fim - ini).days + 1 > PERIODO_MAX_DIAS:
        raise PeriodoInvalido(f"Período máximo de {PERIODO_MAX_DIAS} dias.")


def grupos_efetivos(escopo: list[str] | None, grupo: str | list[str] | None, mapa: dict[str, str]) -> list[str] | None:
    """Escopo do usuário (None = tudo) restringido pelo filtro `grupo` (um ou vários: grupos do Argus ou equipes)."""
    escolhidos = [g for g in ([grupo] if isinstance(grupo, str) else (grupo or [])) if g]
    if escolhidos:
        pedidos = {g for g, eq in mapa.items() if g in escolhidos or eq in escolhidos} | set(escolhidos)
        return sorted(pedidos if escopo is None else pedidos & set(escopo))
    return None if escopo is None else sorted(escopo)


@dataclass
class Dados:
    ini: date
    fim: date
    grupos: list[str] | None
    escopo: list[str] | None
    grupo_filtro: str | list[str] | None
    operadores: dict[str, Acc]
    mapa: dict[str, str]
    m: _Metas


def coletar(db: Session, ini: date, fim: date, escopo: list[str] | None = None,
            grupo: str | list[str] | None = None) -> Dados:
    validar_periodo(ini, fim)
    mapa: dict[str, str] = {}  # a equipe é o próprio grupo do Argus
    grupos = grupos_efetivos(escopo, grupo, mapa)
    m = _Metas(db)
    ini_dt = datetime.combine(ini, time.min)
    fim_dt = datetime.combine(fim + timedelta(days=1), time.min)
    ops: dict[str, Acc] = {}
    fora = ponto.ignorados(db)

    def acc(nome: str | None) -> Acc | None:
        k = chave(nome)
        if not k or k in fora or VIRTUAL.search(k):  # operador virtual (URA/discador) não é gente
            return None
        a = ops.get(k)
        if a is None:
            a = ops[k] = Acc(nome=(nome or "").strip(), operadores=1)
        return a

    def restringe(stmt, col):
        return stmt if grupos is None else stmt.where(col.in_(grupos) if grupos else false())

    # ligações -----------------------------------------------------------------------------------
    janela = [Call.data_ligacao >= ini_dt, Call.data_ligacao < fim_dt, Call.operador_nome.is_not(None)]
    sobre = {g: v for (c, g), v in m._g.items() if c == "curta_seg" and g != metas.GLOBAL}
    curta = case(*[(Call.grupo_origem == g, v) for g, v in sobre.items()], else_=m("curta_seg")) if sobre else m("curta_seg")
    dur, avaliada = Call.duracao_segundos, Call.status == AVALIADA
    um = lambda cond: func.sum(case((cond, 1), else_=0))  # noqa: E731
    comparavel = and_(avaliada, Call.tabulacao_operador.is_not(None))
    stmt = (select(Call.operador_nome, Call.grupo_origem, func.count(Call.id), um(dur.is_not(None)),
                   func.sum(case((dur >= curta, dur), else_=0)), um(dur >= curta), um(dur < curta),
                   func.sum(Call.tempo_reacao_operador), func.count(Call.tempo_reacao_operador), um(avaliada),
                   um(comparavel), um(and_(comparavel, Call.divergencia_tabulacao.is_(True))),
                   um(and_(avaliada, Call.categoria == "LIGACAO_MUDA")))
            .where(*janela).group_by(Call.operador_nome, Call.grupo_origem))
    for nome, g, n, c_dur, s_long, n_long, n_curta, r_soma, r_n, n_aval, n_comp, n_div, n_muda in db.execute(
            restringe(stmt, Call.grupo_origem)).all():
        a = acc(nome)
        if a is None:
            continue
        a.n += n
        a.com_duracao += int(c_dur or 0)
        a.dur_longas += float(s_long or 0)
        a.n_longas += int(n_long or 0)
        a.curtas += int(n_curta or 0)
        a.reacao_soma += float(r_soma or 0)
        a.reacao_n += int(r_n or 0)
        a.avaliadas += int(n_aval or 0)
        a.comparaveis += int(n_comp or 0)
        a.divergentes += int(n_div or 0)
        a.mudas += int(n_muda or 0)
        if g:
            a.grupos_ligacoes[g] += n
    dias: dict[str, set] = {}
    for nome, d in db.execute(restringe(select(Call.operador_nome, func.date(Call.data_ligacao)).where(*janela).distinct(),
                                        Call.grupo_origem)).all():
        if chave(nome):
            dias.setdefault(chave(nome), set()).add(str(d))
    for k, ds in dias.items():
        if k in ops:  # virtual / login desconsiderado não entra
            ops[k].dias = len(ds)
    cat_stmt = (select(Call.operador_nome, Call.categoria, func.count(Call.id))
                .where(*janela, avaliada, Call.categoria.is_not(None)).group_by(Call.operador_nome, Call.categoria))
    for nome, cat, n in db.execute(restringe(cat_stmt, Call.grupo_origem)).all():
        a = acc(nome)
        if a is not None:
            a.cats[cat] += n

    # avaliações do script ---------------------------------------------------------------------
    av_stmt = (select(Call.operador_nome, Call.grupo_origem, func.count(Avaliacao.id), func.sum(Avaliacao.nota),
                      func.count(Avaliacao.nota), um(Avaliacao.falha_critica.is_(True)), um(Avaliacao.desfecho == "venda"))
               .join(Call, Call.id == Avaliacao.call_id)
               .where(*janela, Avaliacao.status == "finalizada", Avaliacao.script_versao_id.is_not(None))
               .group_by(Call.operador_nome, Call.grupo_origem))
    for nome, g, n, s_nota, n_nota, falhas, vendas in db.execute(restringe(av_stmt, Call.grupo_origem)).all():
        a = acc(nome)
        if a is None:
            continue
        a.av += n
        a.nota_soma += float(s_nota or 0)
        a.nota_n += int(n_nota or 0)
        a.falhas += int(falhas or 0)
        a.vendas += int(vendas or 0)

    # apontamentos --------------------------------------------------------------------------------
    nomes_ev = dict(db.execute(select(OperadorEvento.operador_chave, func.max(OperadorEvento.operador_nome))
                               .group_by(OperadorEvento.operador_chave)).all())
    for k, e in eventos.contagem_por_origem(db, ini, fim, grupos).items():
        a = ops.get(k)
        if a is None:
            if k in fora or VIRTUAL.search(k):
                continue
            a = ops[k] = Acc(nome=nomes_ev.get(k) or k, operadores=1)
        a.manuais, a.auto, a.criticos = e["manual"], e["automatico"], e["critico"]

    # ponto (dia a dia, como a tela de Controle de ponto) ----------------------------------------
    dias_ponto = list(db.scalars(select(PontoJornada.data).where(PontoJornada.data >= ini, PontoJornada.data <= fim)
                                 .distinct().order_by(PontoJornada.data)))
    for dia in dias_ponto:
        for v in ponto.relatorio(db, dia, True, grupos):
            a = acc(v.operador)
            if a is None:
                continue
            a.ponto_linhas += 1
            a.presentes += int(v.entrada is not None)
            a._ponto.append((v.atraso_min, v.tmp_seg, v.almoco_seg))
            if v.grupo:
                a.grupos_outros[v.grupo] += 1

    # nomes e equipes de quem só aparece no cadastro / apontamentos -----------------------------
    cadastro = {o.chave: o for o in db.scalars(select(Operador))}
    for k, a in ops.items():
        o = cadastro.get(k)
        if o is not None:
            if not a.nome or a.nome == k:
                a.nome = o.nome
            if o.grupo and not a.grupos_ligacoes:
                a.grupos_outros[o.grupo] += 1
        g = a.grupo()
        for atraso, tmp, almoco in a._ponto:
            a.atrasos += int(bool(atraso))
            a.atrasos_min += atraso or 0
            if tmp is not None:
                a.tmp_soma += tmp
                a.tmp_n += 1
            if almoco is not None and almoco > m("almoco_max_min", g) * 60:
                a.almoco_acima += 1
        a._ponto = []
    return Dados(ini, fim, grupos, escopo, grupo, ops, mapa, m)


# --------------------------------------------------------------------------- montagem
def _equipe_de(d: Dados, grupo: str | None) -> str:
    return d.mapa.get(grupo, grupo) if grupo else SEM_EQUIPE


def _def_colunas(m: _Metas) -> list[dict]:
    return [{"chave": c.chave, "rotulo": c.rotulo, "unidade": c.unidade, "formato": c.formato, "meta": m.da_coluna(c, None),
             "sentido": ("max" if c.zero else metas.METAS[c.meta][2]) if (c.zero or c.meta) else None,
             "grupo_coluna": c.grupo} for c in COLUNAS]


def montar(d: Dados, agrupar: str = "operador") -> dict:
    if agrupar not in AGRUPAMENTOS:
        raise ValueError("agrupar deve ser 'operador' ou 'equipe'.")
    linhas = []
    if agrupar == "operador":
        for k, a in sorted(d.operadores.items(), key=lambda kv: (-kv[1].n, (kv[1].nome or kv[0]).casefold())):
            g = a.grupo()
            linhas.append({"chave": k, "nome": a.nome or k, "equipe": _equipe_de(d, g), "grupo": g,
                           "celulas": _celulas(a, d.m, g)})
    else:
        equipes_: dict[str, Acc] = {}
        peso: dict[str, Counter] = {}
        for a in d.operadores.values():
            g = a.grupo()
            nome = _equipe_de(d, g)
            e = equipes_.setdefault(nome, Acc(nome=nome))
            e.somar(a)
            peso.setdefault(nome, Counter())[g] += a.n + 1
        for nome, a in sorted(equipes_.items(), key=lambda kv: (-kv[1].n, kv[0])):
            g = max(sorted(peso[nome], key=lambda x: x or ""), key=peso[nome].get)  # grupo de maior volume: dá a meta
            linhas.append({"chave": nome, "nome": nome, "equipe": nome, "grupo": g, "operadores": a.operadores,
                           "celulas": _celulas(a, d.m, g)})
    total = Acc(nome="Total")
    for a in d.operadores.values():
        total.somar(a)
    return {
        "periodo": {"data_inicio": d.ini.isoformat(), "data_fim": d.fim.isoformat(), "dias": (d.fim - d.ini).days + 1},
        "agrupar": agrupar,
        "escopo": {"restrito": d.escopo is not None, "grupos": d.escopo},
        "colunas": _def_colunas(d.m),
        "linhas": linhas,
        "totais": {"chave": "total", "nome": "Total", "equipe": None, "operadores": total.operadores,
                   "celulas": _celulas(total, d.m, None)},
    }


def tabela(db: Session, ini: date, fim: date, grupos: list[str] | None = None, agrupar: str = "operador",
           grupo: str | list[str] | None = None) -> dict:
    """Tabela do painel. `grupos` = escopo do usuário (None = tudo); `grupo` = filtro de equipe/grupo escolhido na tela."""
    if agrupar not in AGRUPAMENTOS:
        raise ValueError("agrupar deve ser 'operador' ou 'equipe'.")
    return montar(coletar(db, ini, fim, grupos, grupo), agrupar)
