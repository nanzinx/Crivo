"""Filtro por faixa de horário (hora do dia de data_ligacao, independente da data)."""
import itertools
from datetime import datetime, time

from sqlalchemy import select

from app.api.calls import apply_filters
from app.database import SessionLocal
from app.models import Call

_ids = itertools.count(7_300_000)
_tel = itertools.count(1)
TEL = ""


def _criar(horas: list[tuple[int, int, int]]):
    """(dia, hora, minuto) -> cria ligações pseudônimas (telefone único por teste) e devolve os ids_ligacao."""
    global TEL
    TEL = f"55119{next(_tel):06d}"
    with SessionLocal() as db:
        ids = []
        for dia, h, m in horas:
            i = next(_ids)
            db.add(Call(id_ligacao=i, telefone=TEL, operador_nome="OPERADOR TESTE", data_ligacao=datetime(2025, 8, dia, h, m)))
            ids.append(i)
        db.commit()
        return ids


def _buscar(**kw) -> set[int]:
    with SessionLocal() as db:
        stmt = apply_filters(select(Call.id_ligacao).where(Call.telefone == TEL), **kw)
        return set(db.scalars(stmt))


def test_faixa_normal_e_fim_inclusivo():
    a, b, c, d = _criar([(1, 8, 59), (2, 9, 0), (3, 12, 30), (4, 12, 31)])
    r = _buscar(hora_inicio=time(9, 0), hora_fim=time(12, 30))
    assert r == {b, c}  # 08:59 fora; 12:30:xx dentro (fim inclusivo até o minuto); 12:31 fora
    assert a not in r and d not in r


def test_faixa_cruzando_meia_noite():
    ids = _criar([(1, 21, 59), (1, 22, 0), (2, 3, 15), (2, 6, 0), (2, 6, 1), (2, 12, 0)])
    r = _buscar(hora_inicio=time(22, 0), hora_fim=time(6, 0))
    assert r == {ids[1], ids[2], ids[3]}


def test_fim_2359_e_apenas_um_limite():
    ids = _criar([(1, 0, 0), (1, 23, 59), (1, 14, 0)])
    assert ids[1] in _buscar(hora_inicio=time(23, 0), hora_fim=time(23, 59))
    assert _buscar(hora_inicio=time(14, 0)) >= {ids[1], ids[2]} and ids[0] not in _buscar(hora_inicio=time(14, 0))
    assert ids[0] in _buscar(hora_fim=time(0, 0)) and ids[2] not in _buscar(hora_fim=time(0, 0))


def test_sem_filtro_traz_tudo(client):
    ids = _criar([(1, 0, 0), (1, 12, 0), (1, 23, 59)])
    assert set(ids) <= _buscar()
    # via API (Filtros) o parâmetro HH:MM chega ao filtro
    r = client.get("/api/v1/calls", params={"telefone": TEL, "hora_inicio": "12:00", "hora_fim": "12:00", "page_size": 100})
    assert r.status_code == 200, r.text
    assert ids[1] in {x["id_ligacao"] for x in r.json()["items"]}
    assert ids[0] not in {x["id_ligacao"] for x in r.json()["items"]}
