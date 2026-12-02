"""Ordenação e paginação da lista de ligações (GET /api/v1/calls)."""
import itertools
from datetime import datetime

from app.database import SessionLocal
from app.models import Call

_ids = itertools.count(7_400_000)
_tel = itertools.count(1)


def _criar(dados: list[tuple[datetime, str | None]]) -> tuple[str, list[int]]:
    """(data, gravidade) -> cria ligações pseudônimas com telefone único e devolve (telefone, ids em ordem de criação)."""
    tel = f"55118{next(_tel):06d}"
    ids = []
    with SessionLocal() as db:
        for data, grav in dados:
            i = next(_ids)
            db.add(Call(id_ligacao=i, telefone=tel, operador_nome="OPERADOR TESTE", data_ligacao=data, divergencia_gravidade=grav))
            ids.append(i)
        db.commit()
        pks = {c.id_ligacao: c.id for c in db.query(Call).filter(Call.telefone == tel)}
    return tel, [pks[i] for i in ids]


def _lista(client, tel, **params):
    params = {"telefone": tel, "page_size": 100, **params}
    r = client.get("/api/v1/calls", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_ordem_antigas_primeiro(client):
    tel, ids = _criar([(datetime(2025, 8, 3, 10), None), (datetime(2025, 8, 1, 10), None), (datetime(2025, 8, 2, 10), None)])
    r = _lista(client, tel, ordenar="antigas")
    assert [c["id"] for c in r["items"]] == [ids[1], ids[2], ids[0]]


def test_ordem_recentes_padrao(client):
    tel, ids = _criar([(datetime(2025, 8, 3, 10), None), (datetime(2025, 8, 1, 10), None), (datetime(2025, 8, 2, 10), None)])
    esperado = [ids[0], ids[2], ids[1]]
    for ordenar in ({}, {"ordenar": "recentes"}, {"ordenar": "data"}):
        assert [c["id"] for c in _lista(client, tel, **ordenar)["items"]] == esperado


def test_resposta_informa_paginas(client):
    tel, _ = _criar([(datetime(2025, 8, 1, h), None) for h in range(7)])
    assert _lista(client, tel, page_size=3)["paginas"] == 3  # ceil(7/3)
    assert _lista(client, tel, page_size=7)["paginas"] == 1
    vazio = _lista(client, "55118999999999")
    assert vazio["total"] == 0 and vazio["paginas"] == 1  # nunca menos que 1


def test_ordenar_invalido_422(client):
    r = client.get("/api/v1/calls", params={"ordenar": "aleatoria"})
    assert r.status_code == 422


def test_gravidade_desempata_por_data(client):
    tel, ids = _criar([
        (datetime(2025, 8, 1, 10), "baixa"),
        (datetime(2025, 8, 1, 11), "alta"),
        (datetime(2025, 8, 2, 11), "alta"),
        (datetime(2025, 8, 3, 11), None),
        (datetime(2025, 8, 2, 9), "media"),
    ])
    r = _lista(client, tel, ordenar="gravidade")
    # alta (mais recente primeiro), média, baixa, sem gravidade
    assert [c["id"] for c in r["items"]] == [ids[2], ids[1], ids[4], ids[0], ids[3]]
