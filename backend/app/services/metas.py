"""Metas e limites configuráveis pelo administrador (tela Configuração).

Cada meta tem um padrão (alguns vêm do .env, ver config.py), um valor global opcional e, também opcional,
um valor por equipe. A busca vai da mais específica para a mais geral: equipe > global > padrão.

`sentido`: "max" = o valor não deve passar do limite (tempo, taxa de erro); "min" = o valor não deve ficar
abaixo (nota, volume). `faixa_atencao_pct`: quanto além do limite ainda é só "atenção" e não "ruim".
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Meta, agora

# chave: (rótulo, unidade, sentido, padrão (valor ou função que lê o .env na hora), faixa_atencao_pct)
METAS: dict[str, tuple] = {
    "tma_max_seg": ("Tempo médio de atendimento (TMA) máximo", "s", "max", 300, 10),
    "tmo_max_seg": ("Tempo médio de operação (TMO) máximo", "s", "max", 360, 10),
    "tempo_reacao_max_seg": ("Tempo de reação máximo", "s", "max", 5, 20),
    "nota_minima": ("Nota mínima do script", "pts", "min", lambda: settings.alerta_nota_minima, 10),
    "divergencia_max_pct": ("Divergência de tabulação máxima", "%", "max", lambda: settings.alerta_operador_taxa, 25),
    "pausa_max_min": ("Pausa máxima", "min", "max", 30, 10),
    "almoco_max_min": ("Almoço máximo", "min", "max", 60, 10),
    # tolerado nos últimos ALERTA_ATRASO_DIAS dias de ponto; acima disso, alerta "Atraso recorrente"
    "atrasos_max_periodo": ("Atrasos tolerados (últimos 7 dias de ponto)", "atrasos", "max",
                            lambda: max(0, settings.alerta_atrasos_min - 1), 0),
    "ligacoes_min_dia": ("Ligações mínimas por dia (0 = desligado)", "ligações", "min", 0, 10),
    "curta_seg": ("Ligação curta: até quantos segundos", "s", "max", 10, 0),
    "curtas_max_pct": ("Ligações curtas máximas", "%", "max", 40, 10),
    "mudas_max_pct": ("Ligações mudas máximas", "%", "max", 40, 10),
    "amostra_minima": ("Amostra mínima de ligações para avaliar", "ligações", "min", 10, 0),
}

# Valores que são parâmetros de cálculo, não metas a atingir: não ganham semáforo na tela.
SO_PARAMETRO = {"curta_seg", "amostra_minima"}

# Faixa aceita (mínimo, máximo) para cada meta; as não listadas aceitam de 0 a 86400.
FAIXAS: dict[str, tuple[float, float]] = {
    "nota_minima": (0, 100),
    "divergencia_max_pct": (0, 100),
    "curtas_max_pct": (0, 100),
    "mudas_max_pct": (0, 100),
    "pausa_max_min": (0, 1440),
    "almoco_max_min": (0, 1440),
}
FAIXA_PADRAO = (0.0, 86400.0)

GLOBAL = ""  # valor de `Meta.grupo` para a meta global


def faixa(chave: str) -> tuple[float, float]:
    return FAIXAS.get(chave, FAIXA_PADRAO)


def padrao(chave: str) -> float:
    p = METAS[chave][3]
    return float(p() if callable(p) else p)


def validar(chave: str, v: float) -> None:
    """Levanta ValueError (mensagem em português) para chave desconhecida ou valor fora da faixa."""
    if chave not in METAS:
        raise ValueError(f"Meta desconhecida: {chave}")
    lo, hi = faixa(chave)
    if v != v or not lo <= v <= hi:  # v != v: NaN
        raise ValueError(f"{METAS[chave][0]}: informe um valor entre {lo:g} e {hi:g}.")


def definidos(db: Session) -> dict[tuple[str, str], float]:
    """Todos os valores gravados: {(chave, grupo): valor}. Grupo "" = global."""
    return {(m.chave, m.grupo): m.valor for m in db.scalars(select(Meta))}


def valor(db: Session, chave: str, grupo: str | None = None) -> float:
    """Valor vigente da meta: da equipe, se houver; senão o global; senão o padrão."""
    if chave not in METAS:
        raise KeyError(chave)
    grupos = [grupo, GLOBAL] if grupo else [GLOBAL]
    achados = {m.grupo: m.valor for m in db.scalars(select(Meta).where(Meta.chave == chave, Meta.grupo.in_(grupos)))}
    for g in grupos:
        if g in achados:
            return achados[g]
    return padrao(chave)


def todas(db: Session, grupo: str | None = None) -> dict[str, float]:
    """Valor vigente de todas as metas (da equipe indicada, ou as globais)."""
    gravados = definidos(db)
    out = {}
    for c in METAS:
        v = gravados.get((c, grupo)) if grupo else None
        out[c] = v if v is not None else gravados.get((c, GLOBAL), padrao(c))
    return out


def definir(db: Session, chave: str, v: float, grupo: str | None = None, por: str | None = None) -> Meta:
    validar(chave, v)
    g = (grupo or "").strip()
    m = db.scalars(select(Meta).where(Meta.chave == chave, Meta.grupo == g)).first() or Meta(chave=chave, grupo=g)
    m.valor, m.atualizado_em, m.atualizado_por = float(v), agora(), por
    db.add(m)
    db.flush()
    return m


def restaurar(db: Session, chave: str, grupo: str | None = None) -> bool:
    """Apaga o valor definido (volta ao padrão, ou ao global quando é de equipe). Devolve se havia algo a apagar."""
    m = db.scalars(select(Meta).where(Meta.chave == chave, Meta.grupo == (grupo or "").strip())).first()
    if m is None:
        return False
    db.delete(m)
    db.flush()
    return True


def classificar(chave: str, v: float | None, meta: float | None = None) -> str:
    """ok | atencao | ruim | sem_dado. Atenção = passou do limite, mas dentro da faixa de atenção."""
    if v is None:
        return "sem_dado"
    _, _, sentido, _, faixa_pct = METAS[chave]
    meta = padrao(chave) if meta is None else meta
    folga = abs(meta) * faixa_pct / 100
    if sentido == "max":
        return "ok" if v <= meta else "atencao" if v <= meta + folga else "ruim"
    return "ok" if v >= meta else "atencao" if v >= meta - folga else "ruim"
