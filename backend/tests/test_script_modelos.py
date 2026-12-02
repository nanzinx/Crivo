"""Scripts por campanha/grupo: modelos de script, regras de escolha, versões por modelo e troca no rascunho."""
import itertools
import os
import tempfile
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal, init_db
from app.main import app
from app.models import Call, ScriptModelo, ScriptRegra, ScriptVersao, Usuario
from app.services import auth, script

_ids = itertools.count(1_080_000)
_seq = itertools.count(1)


def _call(**kw) -> int:
    base = dict(id_ligacao=next(_ids), status="pendente_avaliacao", caminho_audio="/tmp/x.mp3",
                data_ligacao=datetime(2025, 9, 1, 10), operador_nome="Operador Modelos",
                tabulacao_operador="CLIENTE NÃO TEM INTERESSE")
    with SessionLocal() as db:
        c = Call(**{**base, **kw})
        db.add(c)
        db.commit()
        return c.id


SECOES = [{"titulo": "Abertura URA", "aplicabilidade": "sempre",
           "itens": [{"texto": "Confirmou o nome do cliente", "peso": 1}, {"texto": "Leu o aviso", "peso": 1}]}]


def _modelo(client, nome="Script URA", publicar=True) -> dict:
    n = next(_seq)
    r = client.post("/api/v1/scripts/modelos", json={"chave": f"l8-{n}", "nome": f"{nome} {n}"})
    assert r.status_code == 200, r.text
    m = r.json()
    if publicar:
        _publicar(client, m["id"])
    return m


def _publicar(client, modelo_id: int) -> dict:
    rasc = client.post("/api/v1/scripts/versoes", json={"modelo_id": modelo_id}).json()
    assert rasc["status"] == "rascunho" and rasc["modelo_id"] == modelo_id
    r = client.put(f"/api/v1/scripts/versoes/{rasc['id']}", json={"nome": "URA", "secoes": SECOES})
    assert r.status_code == 200, r.text
    return client.post(f"/api/v1/scripts/versoes/{rasc['id']}/publicar").json()


def _regras(client, modelo_id: int, regras: list[dict]):
    return client.put(f"/api/v1/scripts/modelos/{modelo_id}/regras", json=regras)


def _resolver(cid: int) -> ScriptModelo:
    with SessionLocal() as db:
        return script.resolver_modelo(db, db.get(Call, cid))


# --------------------------------------------------------------------------- migração
@pytest.fixture
def banco_sem_modelos():
    """Banco anterior aos modelos: script_versoes sem a coluna modelo_id, com duas versões."""
    esquema = "modelos_teste"
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        with create_engine(url).begin() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {esquema} CASCADE"))
            conn.execute(text(f"CREATE SCHEMA {esquema}"))
        eng = create_engine(url, connect_args={"options": f"-csearch_path={esquema}"})
    else:
        eng = create_engine(f"sqlite:///{os.path.join(tempfile.mkdtemp(), 'sem_modelos.db')}")
    with eng.begin() as conn:
        conn.execute(text(f"CREATE TABLE script_versoes (id {'SERIAL' if url else 'INTEGER'} PRIMARY KEY, nome VARCHAR(120), numero INTEGER, "
                          "status VARCHAR(20), valor_divergencia FLOAT, criado_em TIMESTAMP, criado_por VARCHAR(80), "
                          "publicada_em TIMESTAMP)"))
        conn.execute(text("INSERT INTO script_versoes (id, nome, numero, status, valor_divergencia) VALUES "
                          "(1, 'Script antigo', 1, 'arquivada', 0.5), (2, 'Script atual', 2, 'ativa', 0.5)"))
        if url:  # a migração 004 insere a versão da URA: a sequência precisa seguir os ids já usados
            conn.execute(text("SELECT setval(pg_get_serial_sequence('script_versoes', 'id'), 2)"))
    yield eng
    eng.dispose()
    if url:
        with create_engine(url).begin() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {esquema} CASCADE"))


def test_migracao_associa_versoes_ao_padrao(banco_sem_modelos):
    init_db(banco_sem_modelos)
    init_db(banco_sem_modelos)  # idempotente
    with banco_sem_modelos.connect() as conn:
        modelos = conn.execute(text("SELECT id, chave, nome, ativo FROM script_modelos")).all()
        # a migração 004 também cria o modelo da URA (versão 3, de outro modelo)
        assert [m.chave for m in modelos] == ["padrao", "ura"] and modelos[0].nome == "Script de vendas"
        versoes = conn.execute(text("SELECT id, modelo_id, status FROM script_versoes ORDER BY id")).all()
        assert [(v.id, v.modelo_id) for v in versoes] == [(1, modelos[0].id), (2, modelos[0].id), (3, modelos[1].id)]
        assert "003_script_modelos" in [r[0] for r in conn.execute(text("SELECT nome FROM schema_migracoes"))]
    with Session(banco_sem_modelos) as db:
        assert script.ativo(db).id == 2, "a versão ativa antiga continua ativa, agora no modelo padrão"


def test_banco_novo_ja_nasce_com_o_padrao(client):
    with SessionLocal() as db:
        p = db.scalars(select(ScriptModelo).where(ScriptModelo.chave == "padrao")).one()
        assert db.scalar(select(ScriptVersao.modelo_id).where(ScriptVersao.numero == 1,
                                                              ScriptVersao.criado_por == "Sistema")) == p.id
    ms = client.get("/api/v1/scripts/modelos").json()
    assert ms[0]["chave"] == "padrao" and ms[0]["padrao"] and ms[0]["versao_ativa"]


# --------------------------------------------------------------------------- escolha do script
def test_campanha_antes_de_grupo(client):
    por_campanha, por_grupo, por_disc = _modelo(client, "Camp"), _modelo(client, "Grupo"), _modelo(client, "Disc")
    assert _regras(client, por_campanha["id"], [{"campo": "campanha", "valor": "88001"}]).status_code == 200
    assert _regras(client, por_grupo["id"], [{"campo": "grupo", "valor": "GRUPO_L8_A"}]).status_code == 200
    assert _regras(client, por_disc["id"], [{"campo": "tipo_discagem", "valor": "DISC_L8"}]).status_code == 200

    assert _resolver(_call(id_campanha=88001, grupo_origem="GRUPO_L8_A", tipo_discagem="DISC_L8")).id == \
        por_campanha["id"]
    assert _resolver(_call(id_campanha=88002, grupo_origem="GRUPO_L8_A", tipo_discagem="DISC_L8")).id == \
        por_grupo["id"]
    assert _resolver(_call(id_campanha=88002, grupo_origem="OUTRO", tipo_discagem="DISC_L8")).id == por_disc["id"]

    # regra de modelo inativo é ignorada: cai no próximo critério
    assert client.patch(f"/api/v1/scripts/modelos/{por_campanha['id']}", json={"ativo": False}).status_code == 200
    assert _resolver(_call(id_campanha=88001, grupo_origem="GRUPO_L8_A")).id == por_grupo["id"]


def test_sem_regra_usa_padrao(client):
    assert _resolver(_call(id_campanha=88999, grupo_origem="SEM_REGRA_L8", tipo_discagem="SEM_REGRA")).chave == \
        "padrao"
    assert _resolver(_call()).chave == "padrao"
    inativo = _modelo(client, "Inativo")
    _regras(client, inativo["id"], [{"campo": "grupo", "valor": "GRUPO_L8_INATIVO"}])
    client.patch(f"/api/v1/scripts/modelos/{inativo['id']}", json={"ativo": False})
    assert _resolver(_call(grupo_origem="GRUPO_L8_INATIVO")).chave == "padrao"
    # o padrão não pode ser desativado
    padrao = client.get("/api/v1/scripts/modelos").json()[0]
    assert client.patch(f"/api/v1/scripts/modelos/{padrao['id']}", json={"ativo": False}).status_code == 409


# --------------------------------------------------------------------------- versões por modelo
def test_publicar_arquiva_so_mesmo_modelo(client):
    padrao_antes = client.get("/api/v1/scripts/ativo").json()
    m = _modelo(client)
    v1 = client.get("/api/v1/scripts/ativo", params={"modelo": m["id"]}).json()
    assert v1["status"] == "ativa" and v1["modelo"]["id"] == m["id"]
    assert client.get("/api/v1/scripts/ativo").json()["id"] == padrao_antes["id"], "publicar a URA não mexe no padrão"

    v2 = _publicar(client, m["id"])
    assert client.get(f"/api/v1/scripts/versoes/{v1['id']}").json()["status"] == "arquivada"
    assert client.get("/api/v1/scripts/ativo", params={"modelo": m["chave"]}).json()["id"] == v2["id"]
    assert client.get(f"/api/v1/scripts/versoes/{padrao_antes['id']}").json()["status"] == "ativa"


def test_numeracao_por_modelo(client):
    m = _modelo(client, publicar=False)
    assert client.get("/api/v1/scripts/ativo", params={"modelo": m["id"]}).status_code == 404
    r1 = client.post("/api/v1/scripts/versoes", json={"modelo_id": m["id"]}).json()
    assert r1["numero"] == 1 and r1["secoes"] == [] and r1["nome"] == m["nome"]
    assert client.post("/api/v1/scripts/versoes", json={"modelo_id": m["id"]}).json()["id"] == r1["id"], \
        "um rascunho por modelo"
    client.put(f"/api/v1/scripts/versoes/{r1['id']}", json={"nome": "URA", "secoes": SECOES})
    client.post(f"/api/v1/scripts/versoes/{r1['id']}/publicar")
    r2 = client.post("/api/v1/scripts/versoes", json={"modelo_id": m["id"]}).json()
    assert r2["numero"] == 2 and len(r2["secoes"]) == 1, "copia a ativa do mesmo modelo"
    versoes = client.get("/api/v1/scripts/versoes", params={"modelo": m["id"]}).json()
    assert [v["numero"] for v in versoes] == [2, 1] and all(v["modelo_id"] == m["id"] for v in versoes)
    # o rascunho do padrão segue a numeração do padrão
    padrao = client.get("/api/v1/scripts/ativo").json()
    rp = client.post("/api/v1/scripts/versoes").json()
    assert rp["modelo_id"] == padrao["modelo_id"] and rp["numero"] > padrao["numero"]
    client.delete(f"/api/v1/scripts/versoes/{rp['id']}")


# --------------------------------------------------------------------------- avaliação
def test_iniciar_usa_script_da_campanha(client):
    m = _modelo(client)
    _regras(client, m["id"], [{"campo": "campanha", "valor": "88101"}])
    av = client.post(f"/api/v1/calls/{_call(id_campanha=88101)}/avaliacao").json()
    assert av["script"]["modelo"]["id"] == m["id"] and av["script"]["secoes"][0]["titulo"] == "Abertura URA"
    outra = client.post(f"/api/v1/calls/{_call(id_campanha=88102)}/avaliacao").json()
    assert outra["script"]["modelo"]["chave"] == "padrao"


def test_modelo_sem_versao_409(client):
    m = _modelo(client, "Sem versão", publicar=False)
    _regras(client, m["id"], [{"campo": "grupo", "valor": "GRUPO_L8_SEM_VERSAO"}])
    r = client.post(f"/api/v1/calls/{_call(grupo_origem='GRUPO_L8_SEM_VERSAO')}/avaliacao")
    assert r.status_code == 409
    assert f"O script “{m['nome']}” ainda não tem versão publicada" in r.json()["detail"]


def test_trocar_script_rascunho_sem_itens(client):
    m = _modelo(client)
    av = client.post(f"/api/v1/calls/{_call()}/avaliacao").json()
    assert av["script"]["modelo"]["chave"] == "padrao" and av["pode_trocar_script"] is True
    r = client.put(f"/api/v1/avaliacoes/{av['id']}/script", json={"modelo_id": m["id"]})
    assert r.status_code == 200, r.text
    av = r.json()
    assert av["script"]["modelo"]["id"] == m["id"]
    assert any(e["acao"] == "script_trocado" for e in av["eventos"])

    # com item marcado não troca mais
    item = av["script"]["secoes"][0]["itens"][0]["id"]
    av = client.put(f"/api/v1/avaliacoes/{av['id']}", json={"itens": [{"item_id": item, "estado": "acertou"}]}).json()
    assert av["pode_trocar_script"] is False
    padrao = client.get("/api/v1/scripts/modelos").json()[0]
    assert client.put(f"/api/v1/avaliacoes/{av['id']}/script", json={"modelo_id": padrao["id"]}).status_code == 409

    # modelo sem versão publicada também não
    av2 = client.post(f"/api/v1/calls/{_call()}/avaliacao").json()
    vazio = _modelo(client, publicar=False)
    r = client.put(f"/api/v1/avaliacoes/{av2['id']}/script", json={"modelo_id": vazio["id"]})
    assert r.status_code == 409 and "ainda não tem versão publicada" in r.json()["detail"]

    # avaliação finalizada nunca muda de script
    marc = [{"item_id": i["id"], "estado": "acertou"} for s in av["script"]["secoes"] for i in s["itens"]]
    client.put(f"/api/v1/avaliacoes/{av['id']}", json={"desfecho": "outro", "categoria": "SEM_INTERESSE",
                                                       "subcategoria": "CLIENTE_CALMO", "itens": marc})
    fin = client.post(f"/api/v1/avaliacoes/{av['id']}/finalizar")
    assert fin.status_code == 200, fin.text
    assert client.put(f"/api/v1/avaliacoes/{av['id']}/script", json={"modelo_id": padrao["id"]}).status_code == 409


# --------------------------------------------------------------------------- permissões e conflitos
def _usuario(db, email, papel):
    u = db.scalars(select(Usuario).where(Usuario.email == email)).first()
    return u or auth.criar_usuario(db, email, email.split("@")[0].title(), "senha-forte-1", papel)


def _entrar(c, email, papel):
    with SessionLocal() as db:
        _usuario(db, email, papel)
        db.commit()
    c.cookies.clear()
    assert c.post("/api/v1/auth/login", json={"email": email, "senha": "senha-forte-1"}).status_code == 200


def test_regras_so_admin(monkeypatch):
    monkeypatch.setattr(settings, "auth_ativo", True)
    with TestClient(app) as c:
        _entrar(c, "admin.l8@x.com", "admin")
        m1, m2 = _modelo(c, "Regra A"), _modelo(c, "Regra B")
        assert _regras(c, m1["id"], [{"campo": "grupo", "valor": "GRUPO_L8_CONFLITO"}]).status_code == 200
        r = _regras(c, m2["id"], [{"campo": "grupo", "valor": "GRUPO_L8_CONFLITO"}])
        assert r.status_code == 409 and m1["nome"] in r.json()["detail"]
        assert _regras(c, m2["id"], [{"campo": "bairro", "valor": "x"}]).status_code == 422
        regras = c.get(f"/api/v1/scripts/modelos/{m1['id']}/regras").json()
        assert [(x["campo"], x["valor"]) for x in regras] == [("grupo", "GRUPO_L8_CONFLITO")]
        # PUT substitui a lista inteira
        assert _regras(c, m1["id"], [{"campo": "campanha", "valor": "88201"}]).status_code == 200
        assert [x["valor"] for x in c.get(f"/api/v1/scripts/modelos/{m1['id']}/regras").json()] == ["88201"]
        assert _regras(c, m2["id"], [{"campo": "grupo", "valor": "GRUPO_L8_CONFLITO"}]).status_code == 200

        for papel in ("monitora", "supervisor", "leitura"):
            _entrar(c, f"{papel}.l8@x.com", papel)
            assert c.get("/api/v1/scripts/modelos").status_code == 200, "todos veem os modelos"
            assert c.get(f"/api/v1/scripts/modelos/{m1['id']}/regras").status_code == 403, papel
            assert _regras(c, m1["id"], []).status_code == 403, papel
            assert c.post("/api/v1/scripts/modelos", json={"chave": f"x-{papel}", "nome": "X"}).status_code == 403
            assert c.patch(f"/api/v1/scripts/modelos/{m1['id']}", json={"nome": "Y"}).status_code == 403
            assert c.post("/api/v1/scripts/versoes", json={"modelo_id": m1["id"]}).status_code == 403
    with SessionLocal() as db:
        assert db.scalar(select(ScriptRegra.valor).where(ScriptRegra.modelo_id == m1["id"])) == "88201"
