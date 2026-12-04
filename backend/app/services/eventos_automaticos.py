"""Apontamentos AUTOMÁTICOS (L6b): o sistema registra na linha do tempo o que os dados do dia mostram.

Cada regra devolve os "candidatos" do dia (um por operador) e a reconciliação com o que já existe é igual para todas:
- chave de deduplicação = "<tipo>:<operador>:<dia>" (um apontamento por operador, tipo e dia);
- a condição continua   -> atualiza valor, meta, gravidade, título, descrição e detalhe;
- a condição sumiu      -> anula (anulado_por = "sistema", motivo "condição deixou de existir"), a menos que
                           alguém já tenha anulado à mão;
- anulado por uma pessoa -> nunca recria nem reabre (a decisão humana vale);
- anulado pelo sistema e a condição voltou -> reabre.
Tipo desativado pelo administrador não gera nada (o que já existia fica como está).

Regras e fontes:
- atraso, falta, pausa_excedida, baixo_volume: ponto importado (entrada/saída e pausas) + metas da equipe;
- tma_acima, tempo_reacao_alto, ligacoes_curtas: ligações do dia (data_ligacao); curta = duração < `curta_seg`;
  o TMA só considera ligações com duração >= `curta_seg`; exigem `amostra_minima` ligações;
- mudas_excesso, divergencia_tabulacao: ligações AVALIADAS do dia (categoria/divergência vêm da monitoria);
- nota_baixa, falha_critica, nao_ligar_ignorado: avaliações FINALIZADAS no dia (finalizada_em), qualquer que
  seja a data da ligação, para que a monitoria feita hoje apareça hoje;
- tmo_acima NÃO é gerado: o Argus ainda não traz o tempo de pós-atendimento, logo não há TMO a medir.

`parcial=True` (dia em andamento): só as regras que fazem sentido antes do fechamento do dia (atraso e as da avaliação).
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (Avaliacao, Call, EventoTipo, Operador, OperadorEvento, PontoGrupo, PontoImportacao, PontoJornada,
                      agora)
from . import eventos, metas, ponto
from .ponto import chave

MOTIVO_SUMIU = "condição deixou de existir"
REGRAS_PARCIAIS = {"atraso", "nota_baixa", "falha_critica", "nao_ligar_ignorado"}
JANELA_FALTA_DIAS = 14
TITULO_MAX = eventos.TITULO_MAX


# --------------------------------------------------------------------------- utilidades
def _dur(seg: float | None) -> str:
    seg = int(round(seg or 0))
    m, s = divmod(seg, 60)
    return f"{m}min{s:02d}s" if m else f"{s}s"


def _min(seg: float | None) -> str:
    return f"{round((seg or 0) / 60):d} min"


def _hora(seg: int | None) -> str:
    return "" if seg is None else f"{seg // 3600:02d}:{seg // 60 % 60:02d}"


def _num(v: float) -> str:
    return f"{v:.1f}".replace(".", ",") if v != int(v) else f"{int(v)}"


@dataclass
class Candidato:
    chave: str
    nome: str
    grupo: str | None
    gravidade: str
    titulo: str
    descricao: str | None = None
    valor: float | None = None
    meta: float | None = None
    call_id: int | None = None
    detalhe: dict | None = None


class _Contexto:
    """Dados compartilhados pelas regras do dia (cadastros, metas em cache, ligações e avaliações)."""

    def __init__(self, db: Session, dia: date, parcial: bool):
        self.db, self.dia, self.parcial = db, dia, parcial
        self.hoje = agora().date()
        self.ini = datetime.combine(dia, time.min)
        self.fim = self.ini + timedelta(days=1)
        self.operadores = {o.chave: o for o in db.scalars(select(Operador))}
        self.tipos = {t.codigo: t for t in db.scalars(select(EventoTipo).where(EventoTipo.origem == "automatico"))}
        self._metas: dict[tuple[str, str | None], float] = {}
        self._linhas: list[ponto.Linha] | None = None
        self._calls: dict[str, list] | None = None

    # metas: da equipe > global > padrão
    def meta(self, nome: str, grupo: str | None) -> float:
        k = (nome, grupo)
        if k not in self._metas:
            self._metas[k] = metas.valor(self.db, nome, grupo)
        return self._metas[k]

    def grupo(self, k: str, preferido: str | None = None) -> str | None:
        op = self.operadores.get(k)
        return preferido or (op.grupo if op else None) or None

    def nome(self, k: str, nome: str | None) -> str:
        op = self.operadores.get(k)
        return (op.nome if op else None) or nome or k

    @property
    def linhas(self) -> list[ponto.Linha]:
        if self._linhas is None:
            self._linhas = ponto.relatorio(self.db, self.dia, completo=not self.parcial)
        return self._linhas

    @property
    def tem_pausas(self) -> bool:
        return bool(self.db.scalar(select(PontoImportacao.id).where(
            PontoImportacao.tipo == "pausas", PontoImportacao.data_ref == self.dia).limit(1)))

    @property
    def calls(self) -> dict[str, list]:
        """Ligações do dia por operador: (id, nome, grupo, duração, reação, status, categoria, divergente, nao_ligar, detalhe)."""
        if self._calls is None:
            self._calls = {}
            rows = self.db.execute(
                select(Call.id, Call.operador_nome, Call.grupo_origem, Call.duracao_segundos, Call.tempo_reacao_operador,
                       Call.status, Call.categoria, Call.divergencia_tabulacao, Call.pediu_nao_ligar,
                       Call.divergencia_detalhe)
                .where(Call.data_ligacao >= self.ini, Call.data_ligacao < self.fim, Call.operador_nome.is_not(None))
                .order_by(Call.id)).all()
            for r in rows:
                if chave(r[1]):
                    self._calls.setdefault(chave(r[1]), []).append(r)
        return self._calls

    @staticmethod
    def mais_comum(grupos) -> str | None:
        grupos = [g for g in grupos if g]
        return max(sorted(set(grupos)), key=grupos.count) if grupos else None


# --------------------------------------------------------------------------- regras do ponto
def _atraso(c: _Contexto) -> list[Candidato]:
    cfgs = {g.grupo.casefold(): g for g in c.db.scalars(select(PontoGrupo))}
    out = []
    for v in c.linhas:
        if v.atraso_min <= 0:
            continue
        k = chave(v.operador)
        cfg = cfgs.get((v.grupo or "").casefold())
        grav = "info" if v.atraso_min <= 10 else "atencao" if v.atraso_min <= 30 else "critico"
        previsto = (cfg.entrada_prevista if cfg else "") or ""
        out.append(Candidato(
            k, c.nome(k, v.operador), c.grupo(k, v.grupo), grav, f"Atraso de {v.atraso_min} min na entrada",
            f"Entrada às {_hora(v.entrada)}" + (f" (turno previsto: {previsto.replace(';', ' / ')}" +
                                                f", tolerância de {cfg.tolerancia_min} min)." if cfg else "."),
            valor=float(v.atraso_min), meta=float(cfg.tolerancia_min) if cfg else None,
            detalhe={"entrada_seg": v.entrada, "previsto": previsto}))
    return out


def _falta(c: _Contexto) -> list[Candidato]:
    if c.dia.weekday() not in ponto.DIAS_UTEIS:
        return []  # a operação trabalha de segunda a sexta
    if c.dia >= c.hoje or not c.db.scalar(select(PontoImportacao.id).where(
            PontoImportacao.tipo == "ponto", PontoImportacao.data_ref == c.dia).limit(1)):
        return []  # dia ainda aberto ou sem ponto importado: não dá para afirmar falta
    ignorar = ponto.parametro(c.db, "ponto_ignorar").strip().upper()
    cfgs = {g.grupo.casefold(): g for g in c.db.scalars(select(PontoGrupo))}
    no_dia = {chave(n) for n in c.db.scalars(select(PontoJornada.operador).where(PontoJornada.data == c.dia))}
    if not no_dia:
        return []
    recentes = {chave(n) for n in c.db.scalars(select(PontoJornada.operador).where(
        PontoJornada.data >= c.dia - timedelta(days=JANELA_FALTA_DIAS), PontoJornada.data < c.dia).distinct())}
    out = []
    for k in sorted(recentes - no_dia):
        op = c.operadores.get(k)
        if op is None or op.ativo is False or not op.grupo or (ignorar and ignorar in op.nome.upper()):
            continue
        cfg = cfgs.get(op.grupo.casefold())
        if cfg is None or not cfg.incluir or not (cfg.entrada_prevista or "").strip():
            continue
        out.append(Candidato(k, op.nome, op.grupo, c.tipos["falta"].gravidade_padrao, "Falta: sem registro de jornada no dia",
                             f"Sem entrada no ponto em {c.dia.strftime('%d/%m/%Y')} (turno previsto: "
                             f"{cfg.entrada_prevista.replace(';', ' / ')}); trabalhou nos últimos {JANELA_FALTA_DIAS} dias."))
    return out


def _pausa_excedida(c: _Contexto) -> list[Candidato]:
    if not c.tem_pausas:
        return []
    out = []
    for v in c.linhas:
        k, g = chave(v.operador), v.grupo
        lim_p, lim_a = c.meta("pausa_max_min", g) * 60, c.meta("almoco_max_min", g) * 60
        exc_p = v.tmp_seg is not None and v.tmp_seg > lim_p
        exc_a = v.almoco_seg is not None and v.almoco_seg > lim_a
        if not (exc_p or exc_a):
            continue
        partes = []
        if exc_p:
            partes.append(f"pausas somaram {_min(v.tmp_seg)} (meta {_min(lim_p)})")
        if exc_a:
            partes.append(f"almoço de {_min(v.almoco_seg)} (meta {_min(lim_a)})")
        valor, meta = (v.tmp_seg, lim_p) if exc_p else (v.almoco_seg, lim_a)
        out.append(Candidato(
            k, c.nome(k, v.operador), c.grupo(k, g), c.tipos["pausa_excedida"].gravidade_padrao,
            "Pausa acima da meta" if exc_p and not exc_a else "Almoço acima da meta" if exc_a and not exc_p
            else "Pausas e almoço acima da meta",
            "No dia, " + " e ".join(partes) + ".", valor=round(valor / 60, 1), meta=round(meta / 60, 1),
            detalhe={"tmp_seg": v.tmp_seg, "pausa_max_seg": lim_p, "almoco_seg": v.almoco_seg, "almoco_max_seg": lim_a,
                     "qtp": v.qtp}))
    return out


def _baixo_volume(c: _Contexto) -> list[Candidato]:
    out = []
    for v in c.linhas:
        if v.entrada is None:  # só quem teve jornada no dia
            continue
        k, g = chave(v.operador), v.grupo
        minimo = c.meta("ligacoes_min_dia", g)
        if minimo <= 0:
            continue
        n = len(c.calls.get(k, []))
        if n >= minimo:
            continue
        out.append(Candidato(
            k, c.nome(k, v.operador), c.grupo(k, g), c.tipos["baixo_volume"].gravidade_padrao,
            f"Baixo volume: {n} ligações no dia", f"{n} ligações no dia, abaixo do mínimo de {_num(minimo)}.",
            valor=float(n), meta=float(minimo), detalhe={"ligacoes": n}))
    return out


# --------------------------------------------------------------------------- regras das ligações
def _por_operador(c: _Contexto):
    """(chave, ligações do dia, nome, equipe) de cada operador com ligações."""
    for k, rows in c.calls.items():
        nome = next((r[1] for r in rows if r[1]), k)
        yield k, rows, c.nome(k, nome), c.grupo(k, c.mais_comum(r[2] for r in rows))


def _tma_acima(c: _Contexto) -> list[Candidato]:
    out = []
    for k, rows, nome, g in _por_operador(c):
        curta, minimo, teto = c.meta("curta_seg", g), c.meta("amostra_minima", g), c.meta("tma_max_seg", g)
        d = [r[3] for r in rows if r[3] is not None and r[3] >= curta]
        if len(d) < max(minimo, 1):
            continue
        tma = sum(d) / len(d)
        if tma <= teto:
            continue
        out.append(Candidato(k, nome, g, c.tipos["tma_acima"].gravidade_padrao,
                             f"TMA de {_dur(tma)} (meta {_dur(teto)})",
                             f"Média de {_dur(tma)} em {len(d)} ligações com mais de {_dur(curta)}; meta da equipe: {_dur(teto)}.",
                             valor=round(tma, 1), meta=float(teto), detalhe={"ligacoes": len(d)}))
    return out


def _tempo_reacao(c: _Contexto) -> list[Candidato]:
    out = []
    for k, rows, nome, g in _por_operador(c):
        minimo, teto = c.meta("amostra_minima", g), c.meta("tempo_reacao_max_seg", g)
        d = [r[4] for r in rows if r[4] is not None]
        if len(d) < max(minimo, 1):
            continue
        media = sum(d) / len(d)
        if media <= teto:
            continue
        out.append(Candidato(k, nome, g, c.tipos["tempo_reacao_alto"].gravidade_padrao,
                             f"Tempo de reação de {_num(round(media, 1))} s (meta {_num(teto)} s)",
                             f"Média de {_num(round(media, 1))} s para atender em {len(d)} ligações; meta: {_num(teto)} s.",
                             valor=round(media, 1), meta=float(teto), detalhe={"ligacoes": len(d)}))
    return out


def _ligacoes_curtas(c: _Contexto) -> list[Candidato]:
    out = []
    for k, rows, nome, g in _por_operador(c):
        curta, minimo, teto = c.meta("curta_seg", g), c.meta("amostra_minima", g), c.meta("curtas_max_pct", g)
        d = [r[3] for r in rows if r[3] is not None]
        if len(d) < max(minimo, 1):
            continue
        n_curtas = sum(1 for x in d if x < curta)
        pct = 100 * n_curtas / len(d)
        if pct <= teto:
            continue
        out.append(Candidato(k, nome, g, c.tipos["ligacoes_curtas"].gravidade_padrao,
                             f"{_num(round(pct, 1))}% de ligações curtas (meta {_num(teto)}%)",
                             f"{n_curtas} de {len(d)} ligações com menos de {_dur(curta)}.",
                             valor=round(pct, 1), meta=float(teto), detalhe={"curtas": n_curtas, "ligacoes": len(d)}))
    return out


def _avaliadas(rows: list) -> list:
    return [r for r in rows if r[5] == "avaliada"]


def _mudas(c: _Contexto) -> list[Candidato]:
    out = []
    for k, rows, nome, g in _por_operador(c):
        minimo, teto = c.meta("amostra_minima", g), c.meta("mudas_max_pct", g)
        av = _avaliadas(rows)
        if len(av) < max(minimo, 1):
            continue
        n = sum(1 for r in av if r[6] == "LIGACAO_MUDA")
        pct = 100 * n / len(av)
        if pct <= teto:
            continue
        out.append(Candidato(k, nome, g, c.tipos["mudas_excesso"].gravidade_padrao,
                             f"{_num(round(pct, 1))}% de ligações mudas (meta {_num(teto)}%)",
                             f"{n} de {len(av)} ligações avaliadas foram mudas.", valor=round(pct, 1), meta=float(teto),
                             detalhe={"mudas": n, "avaliadas": len(av)}))
    return out


def _divergencia(c: _Contexto) -> list[Candidato]:
    out = []
    for k, rows, nome, g in _por_operador(c):
        minimo, teto = c.meta("amostra_minima", g), c.meta("divergencia_max_pct", g)
        av = _avaliadas(rows)
        if len(av) < max(minimo, 1):
            continue
        div = [r for r in av if r[7]]
        pct = 100 * len(div) / len(av)
        if pct <= teto:
            continue
        out.append(Candidato(k, nome, g, c.tipos["divergencia_tabulacao"].gravidade_padrao,
                             f"{_num(round(pct, 1))}% de tabulações divergentes (meta {_num(teto)}%)",
                             f"{len(div)} de {len(av)} ligações avaliadas com a tabulação diferente do resultado.",
                             valor=round(pct, 1), meta=float(teto), call_id=div[0][0],
                             detalhe={"divergentes": len(div), "avaliadas": len(av), "calls": [r[0] for r in div][:20]}))
    return out


# --------------------------------------------------------------------------- regras da avaliação
def _avaliacoes_do_dia(c: _Contexto) -> dict[str, list]:
    """Avaliações finalizadas no dia (que ainda valem para a ligação), por operador."""
    rows = c.db.execute(
        select(Avaliacao.id, Avaliacao.nota, Avaliacao.falha_critica, Call.id, Call.operador_nome, Call.grupo_origem,
               Call.pediu_nao_ligar, Call.divergencia_tabulacao, Call.divergencia_detalhe)
        .join(Call, (Call.id == Avaliacao.call_id) & (Call.avaliacao_id == Avaliacao.id))
        .where(Avaliacao.status == "finalizada", Avaliacao.finalizada_em >= c.ini, Avaliacao.finalizada_em < c.fim,
               Call.operador_nome.is_not(None)).order_by(Avaliacao.id)).all()
    out: dict[str, list] = {}
    for r in rows:
        if chave(r[4]):
            out.setdefault(chave(r[4]), []).append(r)
    return out


def _nota_baixa(c: _Contexto, av: dict[str, list]) -> list[Candidato]:
    out = []
    for k, rows in av.items():
        g = c.grupo(k, c.mais_comum(r[5] for r in rows))
        minima = c.meta("nota_minima", g)
        baixas = [r for r in rows if r[1] is not None and r[1] < minima]
        if not baixas:
            continue
        pior = min(baixas, key=lambda r: (r[1], r[3]))
        nome = c.nome(k, pior[4])
        n = len(baixas)
        out.append(Candidato(
            k, nome, g, c.tipos["nota_baixa"].gravidade_padrao,
            f"Nota {_num(round(pior[1], 1))} (mínima {_num(minima)})" + (f" e mais {n - 1} avaliação(ões) baixas" if n > 1 else ""),
            f"{n} de {len(rows)} avaliações do dia abaixo da nota mínima de {_num(minima)}; a pior foi {_num(round(pior[1], 1))}.",
            valor=round(pior[1], 1), meta=float(minima), call_id=pior[3],
            detalhe={"quantidade": n, "avaliadas": len(rows), "calls": [r[3] for r in baixas][:20]}))
    return out


def _falha_critica(c: _Contexto, av: dict[str, list]) -> list[Candidato]:
    out = []
    for k, rows in av.items():
        falhas = [r for r in rows if r[2]]
        if not falhas:
            continue
        g = c.grupo(k, c.mais_comum(r[5] for r in rows))
        n = len(falhas)
        out.append(Candidato(
            k, c.nome(k, falhas[0][4]), g, c.tipos["falha_critica"].gravidade_padrao,
            "Falha crítica na avaliação" if n == 1 else f"Falha crítica em {n} avaliações",
            f"{n} de {len(rows)} avaliações do dia com falha crítica no script.", call_id=falhas[0][3],
            valor=float(n), detalhe={"quantidade": n, "avaliadas": len(rows), "calls": [r[3] for r in falhas][:20]}))
    return out


def _nao_ligar(c: _Contexto, av: dict[str, list]) -> list[Candidato]:
    out = []
    for k, rows in av.items():
        ign = [r for r in rows if r[6] and r[7] and r[8] and "não ligar" in r[8]]
        if not ign:
            continue
        g = c.grupo(k, c.mais_comum(r[5] for r in rows))
        n = len(ign)
        out.append(Candidato(
            k, c.nome(k, ign[0][4]), g, c.tipos["nao_ligar_ignorado"].gravidade_padrao,
            "Pedido de não ligar sem registro (LGPD)" if n == 1 else f"{n} pedidos de não ligar sem registro (LGPD)",
            f"{n} cliente(s) pediram para não receber mais ligações e a tabulação não registrou.", call_id=ign[0][3],
            valor=float(n), detalhe={"quantidade": n, "calls": [r[3] for r in ign][:20]}))
    return out


REGRAS = {
    "atraso": _atraso, "falta": _falta, "pausa_excedida": _pausa_excedida, "baixo_volume": _baixo_volume,
    "tma_acima": _tma_acima, "tempo_reacao_alto": _tempo_reacao, "ligacoes_curtas": _ligacoes_curtas,
    "mudas_excesso": _mudas, "divergencia_tabulacao": _divergencia,
}
REGRAS_AVALIACAO = {"nota_baixa": _nota_baixa, "falha_critica": _falha_critica, "nao_ligar_ignorado": _nao_ligar}


# --------------------------------------------------------------------------- reconciliação
def _dedup(tipo: str, k: str, dia: date) -> str:
    return f"{tipo}:{k}:{dia.isoformat()}"


def _aplicar(ev: OperadorEvento, cand: Candidato) -> bool:
    """Copia os dados do candidato para o evento; devolve se algo mudou."""
    novos = dict(operador_nome=cand.nome, grupo=cand.grupo, gravidade=cand.gravidade, titulo=cand.titulo[:TITULO_MAX],
                 descricao=cand.descricao, valor=cand.valor, meta=cand.meta, call_id=cand.call_id, detalhe=cand.detalhe)
    mudou = False
    for campo, v in novos.items():
        if getattr(ev, campo) != v:
            setattr(ev, campo, v)
            mudou = True
    return mudou


def _reconciliar(db: Session, tipo: str, dia: date, candidatos: list[Candidato], res: dict) -> None:
    existentes = {e.dedup: e for e in db.scalars(select(OperadorEvento).where(
        OperadorEvento.tipo == tipo, OperadorEvento.data == dia, OperadorEvento.origem == "automatico"))}
    visto = set()
    t = agora()
    fora = ponto.ignorados(db)
    for cand in candidatos:
        if cand.chave in fora:  # login desconsiderado: sem apontamento automático
            continue
        d = _dedup(tipo, cand.chave, dia)
        visto.add(d)
        ev = existentes.get(d)
        if ev is None:
            ev = OperadorEvento(operador_chave=cand.chave, tipo=tipo, origem="automatico", data=dia, dedup=d,
                                autor_nome="Sistema", criado_em=t)
            _aplicar(ev, cand)
            db.add(ev)
            res["criados"] += 1
        elif ev.anulado_em is not None:
            if ev.anulado_por != eventos.SISTEMA:  # anulado por uma pessoa: decisão dela vale
                res["ignorados"] += 1
                continue
            ev.anulado_em = ev.anulado_por = ev.anulado_motivo = None  # a condição voltou
            _aplicar(ev, cand)
            ev.atualizado_em = t
            res["reabertos"] += 1
        elif _aplicar(ev, cand):
            ev.atualizado_em = t
            res["atualizados"] += 1
    for d, ev in existentes.items():
        if d not in visto and ev.anulado_em is None:
            ev.anulado_em, ev.anulado_por, ev.anulado_motivo = t, eventos.SISTEMA, MOTIVO_SUMIU
            res["anulados"] += 1
    db.flush()


def gerar(db: Session, dia: date, parcial: bool = False) -> dict:
    """Gera os apontamentos automáticos do dia. Não faz commit."""
    eventos.seed_tipos(db)
    db.flush()
    c = _Contexto(db, dia, parcial)
    res = {"dia": dia.isoformat(), "parcial": parcial, "criados": 0, "atualizados": 0, "reabertos": 0, "anulados": 0,
           "ignorados": 0, "tipos": 0}
    av: dict[str, list] | None = None
    for tipo in [*REGRAS, *REGRAS_AVALIACAO]:
        t = c.tipos.get(tipo)
        if t is None or not t.ativo or (parcial and tipo not in REGRAS_PARCIAIS):
            continue
        if tipo in REGRAS_AVALIACAO:
            av = _avaliacoes_do_dia(c) if av is None else av
            cands = REGRAS_AVALIACAO[tipo](c, av)
        else:
            cands = REGRAS[tipo](c)
        # operador repetido (nomes que só diferem em acento/caixa já caem na mesma chave): fica o primeiro
        unicos: dict[str, Candidato] = {}
        for cand in cands:
            unicos.setdefault(cand.chave, cand)
        _reconciliar(db, tipo, dia, list(unicos.values()), res)
        res["tipos"] += 1
    return res

