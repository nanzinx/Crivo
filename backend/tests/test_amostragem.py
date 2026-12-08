"""Fila com amostragem inteligente: cota por operador, sinais de risco e sorteio."""
import itertools
from datetime import date, datetime

from app.database import SessionLocal
from app.models import Call
from app.services import amostragem

_ids = itertools.count(9_700_000)
DIA = datetime(2031, 9, 2, 10)  # período só deste arquivo


def _call(db, op, dur, tab, minuto=0):
    c = Call(id_ligacao=next(_ids), status="pendente_avaliacao", operador_nome=op, duracao_segundos=dur,
             tabulacao_normalizada=tab, data_ligacao=DIA.replace(minute=minuto), grupo_origem="TIME AMOSTRA")
    db.add(c)
    return c


def test_cota_por_operador_vem_primeiro_e_em_rodizio():
    with SessionLocal() as db:
        calls = [_call(db, "OP A", 30, "SEM_INTERESSE", m) for m in range(4)] + [_call(db, "OP B", 30, "SEM_INTERESSE", 10)]
        db.flush()
        fila = amostragem.ordenar(db, calls, date(2031, 9, 3), cota=2, sorteio_pct=0)
        ops = [i.call.operador_nome for i in fila[:3]]
        assert ops == ["OP A", "OP B", "OP A"], "rodízio: cada operador recebe sua cota antes do resto"
        assert fila[0].motivos[0].startswith("cota da semana")
        db.rollback()


def test_sinais_de_risco_sobem_na_fila():
    with SessionLocal() as db:
        normal = _call(db, "OP C", 90, "SEM_INTERESSE", 0)
        muda_longa = _call(db, "OP C", 240, "MUDA_OU_CAIXA", 5)
        curta = _call(db, "OP C", 3, "SEM_INTERESSE", 6)
        db.flush()
        fila = amostragem.ordenar(db, [normal, muda_longa, curta], date(2031, 9, 3), cota=0, sorteio_pct=0)
        assert [i.call.id for i in fila] == [muda_longa.id, curta.id, normal.id]
        assert "tabulou muda/caixa postal, mas durou 4min00s" in fila[0].motivos
        assert "curta demais para a tabulação" in fila[1].motivos
        db.rollback()


def test_sorteio_fixo_no_dia_e_rascunho_primeiro():
    with SessionLocal() as db:
        calls = [_call(db, f"OP {i}", 60, "SEM_INTERESSE", i) for i in range(10)]
        calls[7].status = "em_avaliacao"
        db.flush()
        a = amostragem.ordenar(db, calls, date(2031, 9, 3), cota=0, sorteio_pct=20)
        b = amostragem.ordenar(db, calls, date(2031, 9, 3), cota=0, sorteio_pct=20)
        assert a[0].call.id == calls[7].id and a[0].motivos == ["rascunho em andamento"]
        assert [i.call.id for i in a] == [i.call.id for i in b], "o mesmo sorteio o dia todo"
        assert sum("sorteio" in i.motivos for i in a) >= 1
        assert sorted(i.call.id for i in a) == sorted(c.id for c in calls), "ninguém some nem repete"
        db.rollback()


def test_fila_padrao_e_prioridade_e_traz_motivos(client):
    r = client.get("/api/v1/avaliacoes/fila", params={"data_inicio": "2031-01-01", "data_fim": "2031-01-02"})
    assert r.status_code == 200 and r.json()["total"] == 0
    assert client.get("/api/v1/avaliacoes/fila", params={"ordem": "aleatoria"}).status_code == 422
    assert client.put("/api/v1/parametros", json={"fila_sorteio_pct": "80"}).status_code == 422
    assert client.put("/api/v1/parametros", json={"cota_semanal": "3"}).json()["cota_semanal"]["valor"] == "3"
    client.put("/api/v1/parametros", json={"cota_semanal": "5"})
