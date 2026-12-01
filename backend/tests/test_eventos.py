"""L6a: apontamentos (eventos) manuais do operador e a linha do tempo."""
import itertools
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import Call, EventoTipo, Operador, OperadorEvento, agora
from app.services import eventos
from app.services.ponto import chave
from helpers import criar, login

EQ_A, EQ_B = "EQUIPE EVT A", "EQUIPE EVT B"
_ids = itertools.count(8_600_000)

OP_A = "Joana Açaí Evt"  # nome com acento: a chave ignora acento e caixa
OP_A2 = "Marcos Evt A"
OP_B = "Paulo Evt B"


def _operador(nome, grupo):
    with SessionLocal() as db:
        if not db.get(Operador, chave(nome)):
            db.add(Operador(chave=chave(nome), nome=nome, grupo=grupo))
            db.commit()


def _ligacao(operador, grupo, dias_atras=1) -> int:
    with SessionLocal() as db:
        c = Call(id_ligacao=next(_ids), status="pendente_avaliacao", data_ligacao=agora() - timedelta(days=dias_atras),
                 operador_nome=operador, grupo_origem=grupo)
        db.add(c)
        db.commit()
        return c.id


@pytest.fixture(scope="module", autouse=True)
def operadores():
    for nome, g in ((OP_A, EQ_A), (OP_A2, EQ_A), (OP_B, EQ_B)):
        _operador(nome, g)


@pytest.fixture
def com_login(monkeypatch):
    monkeypatch.setattr(settings, "auth_ativo", True)
    with TestClient(app) as c:
        yield c


def _entrar(c, email, papel, grupos=None):
    criar(email, papel, grupos=grupos)
    c.cookies.clear()
    assert login(c, email).status_code == 200


def _novo(c, operador=OP_A, **kw):
    corpo = {"operador": operador, "tipo": "feedback", "titulo": "Conversa de devolutiva", **kw}
    return c.post("/api/v1/eventos", json=corpo)


def test_seed_dos_tipos_e_idempotente():
    with SessionLocal() as db:
        assert eventos.seed_tipos(db) is False
        codigos = {t.codigo: t for t in db.query(EventoTipo)}
    assert {"elogio", "feedback", "orientacao", "advertencia_verbal", "advertencia_escrita", "ocorrencia"} <= set(codigos)
    assert codigos["advertencia_escrita"].gravidade_padrao == "critico" and codigos["elogio"].origem == "manual"


def test_criar_evento_manual_com_ligacao(com_login):
    _entrar(com_login, "adm.evt@x.com", "admin")
    cid = _ligacao(OP_A, EQ_A)
    r = _novo(com_login, "JOANA ACAI EVT", tipo="orientacao", call_id=cid, descricao="Reforçar a abertura", data=date.today().isoformat())
    assert r.status_code == 200, r.text
    ev = r.json()
    assert ev["operador"] == OP_A, "mesma chave: usa o nome cadastrado"
    assert ev["grupo"] == EQ_A and ev["call_id"] == cid and ev["call_data"]
    assert ev["origem"] == "manual" and ev["gravidade"] == "atencao", "gravidade padrão do tipo"
    assert ev["autor_nome"] and ev["anulado"] is False
    with SessionLocal() as db:
        assert db.get(OperadorEvento, ev["id"]).operador_chave == "JOANA ACAI EVT"

    # editar: autor ou admin; só manual
    r = com_login.patch(f"/api/v1/eventos/{ev['id']}", json={"titulo": "Orientação sobre a abertura", "gravidade": "critico"})
    assert r.status_code == 200 and r.json()["titulo"] == "Orientação sobre a abertura" and r.json()["gravidade"] == "critico"
    assert r.json()["atualizado_em"]


def test_ligacao_de_outro_operador_422(com_login):
    _entrar(com_login, "adm.evt@x.com", "admin")
    de_outro = _ligacao(OP_A2, EQ_A)
    assert _novo(com_login, OP_A, call_id=de_outro).status_code == 422
    assert _novo(com_login, OP_A, call_id=99999999).status_code == 422, "ligação inexistente"
    # a equipe do supervisor também limita a ligação
    _entrar(com_login, "sup.evt.a@x.com", "supervisor", [EQ_A])
    fora = _ligacao(OP_B, EQ_B)
    assert _novo(com_login, OP_B, call_id=fora).status_code == 422, "ligação de outra equipe não é visível"


def test_supervisor_so_ve_e_cria_na_equipe(com_login):
    _entrar(com_login, "adm.evt@x.com", "admin")
    ev_a = _novo(com_login, OP_A, titulo="Evento da equipe A (escopo)").json()
    ev_b = _novo(com_login, OP_B, titulo="Evento da equipe B (escopo)").json()

    _entrar(com_login, "sup.evt.a@x.com", "supervisor", [EQ_A])
    ids = {e["id"] for e in com_login.get("/api/v1/eventos", params={"page_size": 200}).json()["itens"]}
    assert ev_a["id"] in ids and ev_b["id"] not in ids
    assert com_login.get(f"/api/v1/operadores/{OP_B}/eventos").json()["itens"] == []
    assert com_login.get(f"/api/v1/operadores/{OP_A}/eventos").json()["total"] >= 1

    assert _novo(com_login, OP_A2, titulo="Elogio do supervisor A", tipo="elogio").status_code == 200
    r = _novo(com_login, OP_B, titulo="Tentativa em outra equipe")
    assert r.status_code == 403, "operador de outra equipe"
    r = _novo(com_login, OP_B, titulo="Tentativa informando a equipe dele", grupo=EQ_A)
    assert r.status_code == 403, "a equipe real do operador vale mais que a informada"
    assert com_login.post(f"/api/v1/eventos/{ev_b['id']}/anular", json={"motivo": "não é da minha equipe"}).status_code == 404
    assert com_login.patch(f"/api/v1/eventos/{ev_b['id']}", json={"titulo": "x"}).status_code == 404

    # supervisor sem equipe não vê nem registra nada
    _entrar(com_login, "sup.evt.sem@x.com", "supervisor", [])
    assert com_login.get("/api/v1/eventos").json()["total"] == 0
    assert _novo(com_login, OP_A).status_code == 403

    # monitora e admin veem tudo
    _entrar(com_login, "mon.evt@x.com", "monitora")
    ids = {e["id"] for e in com_login.get("/api/v1/eventos", params={"page_size": 200}).json()["itens"]}
    assert {ev_a["id"], ev_b["id"]} <= ids
    assert _novo(com_login, OP_B, titulo="Monitora registra em qualquer equipe").status_code == 200


def test_leitura_nao_cria(com_login):
    _entrar(com_login, "adm.evt@x.com", "admin")
    ev = _novo(com_login, OP_A, titulo="Para a leitura tentar mexer").json()
    _entrar(com_login, "leit.evt@x.com", "leitura")
    assert com_login.get("/api/v1/eventos").status_code == 200
    assert com_login.get("/api/v1/eventos/tipos").status_code == 200
    assert _novo(com_login).status_code == 403
    assert com_login.patch(f"/api/v1/eventos/{ev['id']}", json={"titulo": "x"}).status_code == 403
    assert com_login.post(f"/api/v1/eventos/{ev['id']}/anular", json={"motivo": "teste de leitura"}).status_code == 403
    assert com_login.put("/api/v1/eventos/tipos/elogio", json={"ativo": False}).status_code == 403


def test_anular_guarda_motivo(com_login):
    _entrar(com_login, "adm.evt@x.com", "admin")
    ev = _novo(com_login, OP_A2, titulo="Registrado por engano").json()
    url = f"/api/v1/eventos/{ev['id']}/anular"
    assert com_login.post(url, json={}).status_code == 422
    assert com_login.post(url, json={"motivo": "  "}).status_code == 422

    # monitora não anula
    _entrar(com_login, "mon.evt@x.com", "monitora")
    assert com_login.post(url, json={"motivo": "não posso"}).status_code == 403

    _entrar(com_login, "adm.evt@x.com", "admin")
    r = com_login.post(url, json={"motivo": "Lançado no operador errado"})
    assert r.status_code == 200
    anulado = r.json()
    assert anulado["anulado"] and anulado["anulado_motivo"] == "Lançado no operador errado" and anulado["anulado_por"]
    assert com_login.post(url, json={"motivo": "de novo"}).status_code == 409
    assert com_login.patch(f"/api/v1/eventos/{ev['id']}", json={"titulo": "ressuscitar"}).status_code == 409

    # some da lista padrão, mas continua na linha do tempo do operador (riscado) e com incluir_anulados
    ids = {e["id"] for e in com_login.get("/api/v1/eventos", params={"operador": OP_A2, "page_size": 200}).json()["itens"]}
    assert ev["id"] not in ids
    ids = {e["id"] for e in com_login.get("/api/v1/eventos", params={"operador": OP_A2, "incluir_anulados": True, "page_size": 200}).json()["itens"]}
    assert ev["id"] in ids
    tl = com_login.get(f"/api/v1/operadores/{OP_A2}/eventos").json()["itens"]
    assert next(e for e in tl if e["id"] == ev["id"])["anulado"]

    # supervisor da equipe anula; só o autor (ou admin) edita
    _entrar(com_login, "sup.evt.a@x.com", "supervisor", [EQ_A])
    ev2 = _novo(com_login, OP_A2, titulo="Do supervisor").json()
    assert com_login.patch(f"/api/v1/eventos/{ev2['id']}", json={"titulo": "Do supervisor (editado)"}).status_code == 200
    _entrar(com_login, "sup.evt.a2@x.com", "supervisor", [EQ_A])
    assert com_login.patch(f"/api/v1/eventos/{ev2['id']}", json={"titulo": "invasão"}).status_code == 403
    assert com_login.post(f"/api/v1/eventos/{ev2['id']}/anular", json={"motivo": "duplicado"}).status_code == 200


def test_timeline_ordenada_e_filtrada(com_login):
    _entrar(com_login, "adm.evt@x.com", "admin")
    op = "Teresa Timeline Evt"
    _operador(op, EQ_A)
    hoje = date.today()
    esp = [("elogio", "info", 10, "Mais antigo"), ("ocorrencia", "atencao", 5, "Do meio"),
           ("advertencia_escrita", "critico", 1, "Mais recente"), ("feedback", "info", 5, "Do meio, depois")]
    for tipo, grav, dias, titulo in esp:
        r = _novo(com_login, op, tipo=tipo, gravidade=grav, titulo=titulo, data=(hoje - timedelta(days=dias)).isoformat())
        assert r.status_code == 200, r.text
    outro = _novo(com_login, op, titulo="Anulado").json()
    com_login.post(f"/api/v1/eventos/{outro['id']}/anular", json={"motivo": "teste da linha do tempo"})

    base = f"/api/v1/operadores/{op}/eventos"
    tl = com_login.get(base).json()
    assert [e["titulo"] for e in tl["itens"] if not e["anulado"]] == ["Mais recente", "Do meio, depois", "Do meio", "Mais antigo"]
    datas = [e["data"] for e in tl["itens"]]
    assert datas == sorted(datas, reverse=True), "do mais recente para o mais antigo"
    assert any(e["anulado"] for e in tl["itens"])
    assert all(not e["anulado"] for e in com_login.get(base, params={"incluir_anulados": False}).json()["itens"])
    assert [e["tipo"] for e in com_login.get(base, params={"tipo": "ocorrencia"}).json()["itens"]] == ["ocorrencia"]
    assert [e["titulo"] for e in com_login.get(base, params={"gravidade": "critico"}).json()["itens"]] == ["Mais recente"]
    assert com_login.get(base, params={"origem": "automatico"}).json()["itens"] == []
    cortado = com_login.get(base, params={"data_inicio": (hoje - timedelta(days=6)).isoformat(), "incluir_anulados": False}).json()
    assert [e["titulo"] for e in cortado["itens"]] == ["Mais recente", "Do meio, depois", "Do meio"]

    # lista geral: filtros e paginação
    pg = com_login.get("/api/v1/eventos", params={"operador": "teresa timeline evt", "incluir_anulados": True, "page_size": 2}).json()
    assert pg["total"] == 5 and len(pg["itens"]) == 2
    pg2 = com_login.get("/api/v1/eventos", params={"operador": op, "incluir_anulados": True, "page_size": 2, "page": 3}).json()
    assert len(pg2["itens"]) == 1

    with SessionLocal() as db:
        conta = {r["operador"]: r for r in eventos.contagem(db, hoje - timedelta(days=30), hoje, [EQ_A])}
    assert conta[op]["total"] == 4 and conta[op]["critico"] == 1 and conta[op]["atencao"] == 1 and conta[op]["info"] == 2


def test_tipo_inativo_recusado(com_login):
    _entrar(com_login, "adm.evt@x.com", "admin")
    r = com_login.put("/api/v1/eventos/tipos/orientacao", json={"ativo": False, "nome": "Orientação (teste)", "ordem": 77})
    assert r.status_code == 200 and r.json()["ativo"] is False and r.json()["ordem"] == 77
    try:
        assert _novo(com_login, tipo="orientacao").status_code == 422
        assert _novo(com_login, tipo="nao_existe").status_code == 422
        assert com_login.put("/api/v1/eventos/tipos/orientacao", json={"gravidade_padrao": "gravissima"}).status_code == 422
        assert com_login.put("/api/v1/eventos/tipos/nao_existe", json={"ativo": True}).status_code == 404
        # supervisor não gerencia tipos
        _entrar(com_login, "sup.evt.a@x.com", "supervisor", [EQ_A])
        assert com_login.put("/api/v1/eventos/tipos/orientacao", json={"ativo": True}).status_code == 403
    finally:
        _entrar(com_login, "adm.evt@x.com", "admin")
        com_login.put("/api/v1/eventos/tipos/orientacao", json={"ativo": True, "nome": "Orientação", "ordem": 30})
    assert _novo(com_login, tipo="orientacao", titulo="Voltou a valer").status_code == 200
    assert "orientacao" in {t["codigo"] for t in com_login.get("/api/v1/eventos/tipos").json() if t["ativo"]}


def test_data_futura_recusada(com_login):
    _entrar(com_login, "adm.evt@x.com", "admin")
    amanha = (date.today() + timedelta(days=1)).isoformat()
    assert _novo(com_login, data=amanha).status_code == 422
    ev = _novo(com_login, titulo="Data de hoje").json()
    assert ev["data"] == date.today().isoformat(), "sem data = hoje"
    assert com_login.patch(f"/api/v1/eventos/{ev['id']}", json={"data": amanha}).status_code == 422
    assert _novo(com_login, titulo="").status_code == 422
    assert _novo(com_login, gravidade="gravissima").status_code == 422


def test_sem_login_funciona_como_admin(client):
    r = client.post("/api/v1/eventos", json={"operador": OP_A, "tipo": "elogio", "titulo": "Sem login"})
    assert r.status_code == 200 and r.json()["autor_nome"] == "Acesso local"
