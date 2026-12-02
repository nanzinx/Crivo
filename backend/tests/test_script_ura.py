"""L9: Script de Vendas da URA (migração 004) e seções "se_ocorrer" (objeções que só contam se ocorreram)."""
import itertools
import os
import tempfile
from datetime import datetime

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.database import SessionLocal, init_db
from app.models import Call, ScriptModelo, ScriptVersao
from app.services import script

_ids = itertools.count(9_300_000)
_campanhas = itertools.count(9_301_000)


def _call(**kw) -> int:
    base = dict(id_ligacao=next(_ids), status="pendente_avaliacao", caminho_audio="/tmp/x.mp3",
                data_ligacao=datetime(2025, 9, 1, 10), operador_nome="Operador URA",
                tabulacao_operador="CLIENTE NÃO TEM INTERESSE")
    with SessionLocal() as db:
        c = Call(**{**base, **kw})
        db.add(c)
        db.commit()
        return c.id


def _ura_id() -> int:
    with SessionLocal() as db:
        return db.scalars(select(ScriptModelo.id).where(ScriptModelo.chave == "ura")).one()


def _avaliacao_ura(client) -> dict:
    """Vincula uma campanha exclusiva à URA e abre a avaliação de uma ligação dela."""
    camp = next(_campanhas)
    r = client.put(f"/api/v1/scripts/modelos/{_ura_id()}/regras", json=[{"campo": "campanha", "valor": str(camp)}])
    assert r.status_code == 200, r.text
    av = client.post(f"/api/v1/calls/{_call(id_campanha=camp)}/avaliacao")
    assert av.status_code == 200, av.text
    return av.json()


def _secao(av: dict, trecho: str) -> dict:
    return next(s for s in av["script"]["secoes"] if trecho in s["titulo"])


def _marcar(client, av: dict, estado="acertou", desfecho="venda", extra=()) -> dict:
    """Marca os itens das seções que não são objeção (mais os de `extra`) e devolve a avaliação."""
    marcas = []
    for s in av["script"]["secoes"]:
        if s["aplicabilidade"] == "se_ocorrer" or (s["aplicabilidade"] == "venda" and desfecho != "venda"):
            continue
        marcas += [{"item_id": i["id"], "estado": estado, "comentario": "ok" if estado != "acertou" else None}
                   for i in s["itens"]]
    marcas += list(extra)
    r = client.put(f"/api/v1/avaliacoes/{av['id']}", json={"desfecho": desfecho, "categoria": "SEM_INTERESSE",
                                                           "subcategoria": "CLIENTE_CALMO", "itens": marcas})
    assert r.status_code == 200, r.text
    return r.json()


# --------------------------------------------------------------------------- migração
def test_migracao_ura_cria_modelo_uma_vez(client):
    with SessionLocal() as db:
        m = db.scalars(select(ScriptModelo).where(ScriptModelo.chave == "ura")).one()
        assert m.nome == "Script de Vendas URA" and m.ativo
        v = script.ativo(db, m.id)
        assert v.numero == 1 and v.status == "ativa" and v.publicada_em is not None
        estrutura = script.secoes_e_itens(db, v.id)
        assert [s.aplicabilidade for s, _ in estrutura][:4] == ["sempre", "sempre", "sempre", "venda"]
        assert sum(s.aplicabilidade == "se_ocorrer" for s, _ in estrutura) == 7
        criticos = [i.texto for _, itens in estrutura for i in itens if i.critico]
        assert len(criticos) == 2 and any("senha" in t for t in criticos) and any("prometeu" in t for t in criticos)

    # banco novo: nasce com a URA, sem regras; apagado o modelo, init_db de novo não recria
    eng = create_engine(f"sqlite:///{os.path.join(tempfile.mkdtemp(), 'ura.db')}")
    init_db(eng)
    with eng.begin() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM script_modelos WHERE chave = 'ura'")).scalar() == 1
        assert conn.execute(text("SELECT COUNT(*) FROM script_regras")).scalar() == 0, "sem regras"
        assert [r[0] for r in conn.execute(text("SELECT nome FROM schema_migracoes"))].count("004_script_ura") == 1
        ids = "(SELECT id FROM script_modelos WHERE chave = 'ura')"
        vs = f"(SELECT id FROM script_versoes WHERE modelo_id IN {ids})"
        conn.execute(text(f"DELETE FROM script_itens WHERE secao_id IN (SELECT id FROM script_secoes WHERE versao_id IN {vs})"))
        conn.execute(text(f"DELETE FROM script_secoes WHERE versao_id IN {vs}"))
        conn.execute(text(f"DELETE FROM script_versoes WHERE modelo_id IN {ids}"))
        conn.execute(text("DELETE FROM script_modelos WHERE chave = 'ura'"))
    init_db(eng)
    init_db(eng)
    with Session(eng) as db:
        assert db.scalars(select(ScriptModelo).where(ScriptModelo.chave == "ura")).first() is None
        assert script.ativo(db).numero == 1, "o padrão segue com a versão 1 do seed"
        assert db.scalars(select(ScriptVersao).where(ScriptVersao.modelo_id.is_not(None))).all()
    eng.dispose()


# --------------------------------------------------------------------------- se_ocorrer
def test_se_ocorrer_sem_marcacao_nao_pendente(client):
    av = _avaliacao_ura(client)
    av = _marcar(client, av)
    assert av["calculo"]["pendentes"] == [] and av["calculo"]["nota"] == 100.0 and not av["calculo"]["falha_critica"]
    r = client.post(f"/api/v1/avaliacoes/{av['id']}/finalizar")
    assert r.status_code == 200, r.text
    assert r.json()["nota"] == 100.0


def test_se_ocorrer_marcada_entra_na_nota(client):
    av = _avaliacao_ura(client)
    nao_tenho = _secao(av, "Não tenho interesse")["itens"]
    nao_quero = _secao(av, "Não quero outro")["itens"]
    n_base = sum(len(s["itens"]) for s in av["script"]["secoes"] if s["aplicabilidade"] in ("sempre", "venda"))
    assert _marcar(client, av)["calculo"]["contagem"]["acertou"] == n_base

    av = _marcar(client, av, extra=[{"item_id": nao_tenho[0]["id"], "estado": "acertou"},
                                    {"item_id": nao_tenho[1]["id"], "estado": "errou", "comentario": "não tratou"},
                                    {"item_id": nao_quero[0]["id"], "estado": "nao_se_aplica"}])
    c = av["calculo"]
    assert c["contagem"]["acertou"] == n_base + 1 and c["contagem"]["errou"] == 1 and c["pendentes"] == []
    assert c["nota"] == round(100 * (n_base + 1) / (n_base + 2), 1), "o erro entra; o não se aplica sai"
    assert not c["falha_critica"], "erro em item não crítico"


def test_golpe_pedir_senha_e_falha_critica(client):
    av = _avaliacao_ura(client)
    golpe = _secao(av, "parece golpe")["itens"]
    critico = next(i for i in golpe if i["critico"])
    assert "senha" in critico["texto"]
    av = _marcar(client, av, extra=[{"item_id": golpe[0]["id"], "estado": "acertou"},
                                    {"item_id": critico["id"], "estado": "errou", "comentario": "pediu a senha"},
                                    {"item_id": golpe[2]["id"], "estado": "acertou"}])
    assert av["calculo"]["falha_critica"] is True and av["calculo"]["itens_criticos_errados"] == [critico["id"]]
    fin = client.post(f"/api/v1/avaliacoes/{av['id']}/finalizar")
    assert fin.status_code == 200, fin.text
    assert fin.json()["falha_critica"] is True


def test_ligacao_da_campanha_ura_usa_script_ura(client):
    camp = next(_campanhas)
    with SessionLocal() as db:
        v_id = script.ativo(db, _ura_id()).id
    sem_regra = client.post(f"/api/v1/calls/{_call(id_campanha=camp)}/avaliacao").json()
    assert sem_regra["script"]["modelo"]["chave"] == "padrao", "sem regra, a URA não vale sozinha"
    assert client.put(f"/api/v1/scripts/modelos/{_ura_id()}/regras",
                      json=[{"campo": "campanha", "valor": str(camp)}]).status_code == 200
    av = client.post(f"/api/v1/calls/{_call(id_campanha=camp)}/avaliacao").json()
    assert av["script"]["id"] == v_id and av["script"]["modelo"]["chave"] == "ura"
    assert av["script"]["secoes"][0]["titulo"] == "Abertura"
    assert _secao(av, "Vou pensar")["aplicabilidade"] == "se_ocorrer"
    assert _secao(av, "Vou pensar")["aplicabilidade_label"] == "Só se a objeção ocorreu"


def test_sem_conversa_ignora_objecoes(client):
    av = _avaliacao_ura(client)
    golpe = _secao(av, "parece golpe")["itens"]
    critico = next(i for i in golpe if i["critico"])
    r = client.put(f"/api/v1/avaliacoes/{av['id']}", json={"desfecho": "sem_conversa", "categoria": "CAIXA_POSTAL",
                                                            "itens": [{"item_id": critico["id"], "estado": "errou",
                                                                       "comentario": "x"}]})
    assert r.status_code == 200, r.text
    c = r.json()["calculo"]
    assert c["nota"] is None and c["pendentes"] == [] and not c["falha_critica"]
    assert all(v == 0 for v in c["contagem"].values()), "nada conta quando não houve conversa"
    # o editor aceita a aplicabilidade nova; valor inválido continua recusado
    rasc = client.post("/api/v1/scripts/versoes").json()
    corpo = {"nome": "X", "secoes": [{"titulo": "Obj", "aplicabilidade": "se_ocorrer", "itens": [{"texto": "a"}]}]}
    assert client.put(f"/api/v1/scripts/versoes/{rasc['id']}", json=corpo).status_code == 200
    corpo["secoes"][0]["aplicabilidade"] = "talvez"
    assert client.put(f"/api/v1/scripts/versoes/{rasc['id']}", json=corpo).status_code == 422
    client.delete(f"/api/v1/scripts/versoes/{rasc['id']}")
