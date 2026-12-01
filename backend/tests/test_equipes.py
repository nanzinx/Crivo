"""L5: o admin cria e edita equipes (grupos do Argus + supervisores); o supervisor vê os grupos das equipes dele."""
import itertools

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import Call, EquipeGrupo, SupervisorEquipe, Usuario
from app.services import equipes

from helpers import criar, login

_ids = itertools.count(8_800_000)
G1, G2, G3 = "GRUPO EQ 1", "GRUPO EQ 2", "GRUPO EQ 3"


@pytest.fixture(scope="module", autouse=True)
def ligacoes():
    with SessionLocal() as db:
        for g, op in ((G1, "Op Eq 1"), (G2, "Op Eq 2"), (G3, "Op Eq 3")):
            db.add(Call(id_ligacao=next(_ids), status="pendente_avaliacao", caminho_audio="/tmp/x.mp3",
                        operador_nome=op, grupo_origem=g))
        db.commit()


@pytest.fixture
def c(monkeypatch):
    monkeypatch.setattr(settings, "auth_ativo", True)
    with TestClient(app) as cl:
        yield cl


def _entrar(c, email, papel):
    criar(email, papel)
    c.cookies.clear()
    assert login(c, email).status_code == 200


def _admin(c):
    _entrar(c, "adm.eq@x.com", "admin")


def _nova(c, nome, grupos=(), **kw):
    r = c.post("/api/v1/equipes", json={"nome": nome, "grupos": list(grupos), **kw})
    assert r.status_code == 200, r.text
    return r.json()


def _escopo(sid):
    with SessionLocal() as db:
        return equipes.escopo(db, db.get(Usuario, sid))


def test_criar_equipe_com_grupos(c):
    _admin(c)
    e = _nova(c, "Equipe Criar", [G1, G2], descricao="Time da manhã")
    assert e["nome"] == "Equipe Criar" and e["ativa"] and e["grupos"] == [G1, G2] and e["descricao"] == "Time da manhã"
    lista = c.get("/api/v1/equipes").json()
    achada = next(x for x in lista["equipes"] if x["id"] == e["id"])
    assert achada["grupos"] == [G1, G2] and achada["supervisores"] == []
    assert G1 not in lista["grupos_sem_equipe"] and G3 in lista["grupos_sem_equipe"]
    assert {"grupos", "supervisores"} <= lista.keys(), "campos antigos continuam"
    r = c.patch(f"/api/v1/equipes/{e['id']}", json={"nome": "Equipe Criar 2", "grupos": [G2]})
    assert r.status_code == 200 and r.json()["nome"] == "Equipe Criar 2" and r.json()["grupos"] == [G2]
    assert G1 in c.get("/api/v1/equipes").json()["grupos_sem_equipe"], "grupo tirado da equipe volta a ficar solto"
    assert c.post("/api/v1/equipes", json={"nome": "Equipe Criar 2"}).status_code == 409, "nome repetido"
    with SessionLocal() as db:
        mapa = equipes.mapa_grupo_equipe(db)
        assert mapa[G2] == "Equipe Criar 2" and mapa[G3] == G3
    c.delete(f"/api/v1/equipes/{e['id']}")


def test_grupo_em_uma_equipe_so(c):
    _admin(c)
    a = _nova(c, "Equipe Unica A", [G1])
    r = c.post("/api/v1/equipes", json={"nome": "Equipe Unica B", "grupos": [G1, G3]})
    assert r.status_code == 409 and G1 in r.json()["detail"] and "Equipe Unica A" in r.json()["detail"]
    assert all(x["nome"] != "Equipe Unica B" for x in c.get("/api/v1/equipes").json()["equipes"]), "nada foi criado"
    b = _nova(c, "Equipe Unica B", [G3])
    r = c.patch(f"/api/v1/equipes/{b['id']}", json={"grupos": [G3, G1]})
    assert r.status_code == 409 and "Equipe Unica A" in r.json()["detail"]
    atual = next(x for x in c.get("/api/v1/equipes").json()["equipes"] if x["id"] == b["id"])
    assert atual["grupos"] == [G3], "a edição recusada não muda nada"
    for e in (a, b):
        c.delete(f"/api/v1/equipes/{e['id']}")


def test_supervisor_da_equipe_ve_os_grupos_dela(c):
    _admin(c)
    e = _nova(c, "Equipe Visao", [G1, G2])
    outra = _nova(c, "Equipe Outra", [G3])
    sid = criar("sup.eq@x.com", "supervisor", grupos=[])
    r = c.put(f"/api/v1/usuarios/{sid}/equipes", json={"equipe_ids": [e["id"]]})
    assert r.status_code == 200 and r.json()["equipe_ids"] == [e["id"]]
    assert c.put(f"/api/v1/usuarios/{sid}/equipes", json={"equipe_ids": [99999]}).status_code == 409
    eq = next(x for x in c.get("/api/v1/equipes").json()["equipes"] if x["id"] == e["id"])
    assert [s["id"] for s in eq["supervisores"]] == [sid]

    c.cookies.clear()
    assert login(c, "sup.eq@x.com").status_code == 200
    lista = c.get("/api/v1/calls", params={"page_size": 500}).json()["items"]
    assert {x["grupo_origem"] for x in lista} == {G1, G2}, "só os grupos da equipe, não os da outra"
    _admin(c)
    for x in (e, outra):
        c.delete(f"/api/v1/equipes/{x['id']}")


def test_equipe_desativada_sai_do_escopo(c):
    _admin(c)
    e = _nova(c, "Equipe Desativar", [G1])
    sid = criar("sup.desat@x.com", "supervisor", grupos=[])
    c.put(f"/api/v1/usuarios/{sid}/equipes", json={"equipe_ids": [e["id"]]})
    assert _escopo(sid) == [G1]
    r = c.patch(f"/api/v1/equipes/{e['id']}", json={"ativa": False})
    assert r.status_code == 200 and r.json()["ativa"] is False
    assert _escopo(sid) == [], "equipe inativa não dá acesso"
    with SessionLocal() as db:
        assert equipes.mapa_grupo_equipe(db)[G1] == G1, "grupo de equipe inativa volta ao próprio nome"
    c.cookies.clear()
    assert login(c, "sup.desat@x.com").status_code == 200
    assert c.get("/api/v1/calls").json()["total"] == 0
    _admin(c)
    c.patch(f"/api/v1/equipes/{e['id']}", json={"ativa": True})
    assert _escopo(sid) == [G1]
    c.delete(f"/api/v1/equipes/{e['id']}")


def test_grupos_diretos_somam_com_os_da_equipe(c):
    _admin(c)
    e = _nova(c, "Equipe Soma", [G1])
    sid = criar("sup.soma@x.com", "supervisor", grupos=[G3])
    c.put(f"/api/v1/usuarios/{sid}/equipes", json={"equipe_ids": [e["id"]]})
    assert _escopo(sid) == [G1, G3]
    c.delete(f"/api/v1/equipes/{e['id']}")


def test_excluir_equipe_remove_vinculos(c):
    _admin(c)
    e = _nova(c, "Equipe Excluir", [G1, G2])
    sid = criar("sup.excl@x.com", "supervisor", grupos=[])
    c.put(f"/api/v1/usuarios/{sid}/equipes", json={"equipe_ids": [e["id"]]})
    assert c.delete(f"/api/v1/equipes/{e['id']}").status_code == 200
    assert c.delete(f"/api/v1/equipes/{e['id']}").status_code == 404
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(EquipeGrupo).where(EquipeGrupo.equipe_id == e["id"])) == 0
        assert db.scalar(select(func.count()).select_from(SupervisorEquipe).where(SupervisorEquipe.equipe_id == e["id"])) == 0
    assert {G1, G2} <= set(c.get("/api/v1/equipes").json()["grupos_sem_equipe"]), "os grupos voltam a ficar sem equipe"
    assert _escopo(sid) == []
    nova = _nova(c, "Equipe Reusa", [G1])  # o grupo liberado pode entrar em outra equipe
    c.delete(f"/api/v1/equipes/{nova['id']}")


def test_so_admin_gerencia_equipes(c):
    _admin(c)
    e = _nova(c, "Equipe Permissao", [G1])
    sid = criar("sup.perm@x.com", "supervisor", grupos=[])
    mid = criar("mon.perm@x.com", "monitora")
    for email, papel in (("sup.perm@x.com", "supervisor"), ("mon.perm@x.com", "monitora"), ("leit.perm@x.com", "leitura")):
        _entrar(c, email, papel)
        assert c.get("/api/v1/equipes").status_code == 403
        assert c.post("/api/v1/equipes", json={"nome": "Invasora"}).status_code == 403
        assert c.patch(f"/api/v1/equipes/{e['id']}", json={"ativa": False}).status_code == 403
        assert c.delete(f"/api/v1/equipes/{e['id']}").status_code == 403
        assert c.put(f"/api/v1/usuarios/{sid}/equipes", json={"equipe_ids": [e["id"]]}).status_code == 403
    _admin(c)
    assert c.put(f"/api/v1/usuarios/{mid}/equipes", json={"equipe_ids": []}).status_code == 409, "só supervisor tem equipes"
    assert next(x for x in c.get("/api/v1/equipes").json()["equipes"] if x["id"] == e["id"])["ativa"] is True
    c.delete(f"/api/v1/equipes/{e['id']}")
