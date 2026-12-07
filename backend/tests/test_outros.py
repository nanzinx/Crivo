"""Resultado "Outros" com descrição e resultados novos criados pelo admin a partir dos grupos."""
import itertools

from sqlalchemy import delete, select

from app.database import SessionLocal
from app.models import Avaliacao, Call, ResultadoExtra
from app.services import avaliacoes, resultados
from app.taxonomy import CATEGORIES, valid

_ids = itertools.count(9_500_000)


def _outros(db, texto, tab="CLIENTE NÃO TEM INTERESSE"):
    c = Call(id_ligacao=next(_ids), status="pendente_avaliacao", tabulacao_operador=tab, operador_nome="Op Outros")
    db.add(c)
    db.flush()
    a = avaliacoes.registrar_resultado(db, c, "OUTROS", origem="importada")
    a.outros_descricao = texto
    c.outros_descricao = texto
    return c


def test_outros_agrupa_cria_resultado_e_recalcula(client):
    with SessionLocal() as db:
        db.execute(delete(ResultadoExtra))
        resultados.carregar(db)
        ids = [_outros(db, t).id for t in ("Cliente pediu boleto", "cliente pediu o boleto", "Pediu boleto!",
                                           "Ligação de cobrança")]
        db.commit()
        assert all(db.get(Call, i).divergencia_tabulacao is False for i in ids), "Outros não é divergência"

    r = client.get("/api/v1/config/outros").json()
    boleto = next(g for g in r["grupos"] if "boleto" in g["chave"])
    assert boleto["total"] == 3 and set(ids[:3]) <= set(boleto["ids"])
    assert any("cobranca" in g["chave"] for g in r["grupos"])

    r = client.post("/api/v1/config/outros/aplicar", json={"ids": boleto["ids"], "novo": {"label": "Pediu boleto"}})
    assert r.status_code == 200 and r.json()["movidas"] >= 3
    cod = r.json()["destino"]
    assert valid(cod, None) and CATEGORIES[cod]["label"] == "Pediu boleto"
    assert client.get("/api/v1/taxonomy").json()[cod]["label"] == "Pediu boleto", "aparece para a monitora escolher"
    with SessionLocal() as db:
        c = db.get(Call, ids[0])
        assert c.categoria == cod and c.outros_descricao == "Cliente pediu boleto"
        assert db.get(Avaliacao, c.avaliacao_id).categoria == cod
        assert c.divergencia_tabulacao is True, "tabulou sem interesse, mas o resultado novo (com conversa) é outro"

    assert client.post("/api/v1/config/outros/aplicar", json={"ids": [ids[3]], "novo": {"label": "pediu BOLETO"}}).status_code == 422
    r = client.post("/api/v1/config/outros/aplicar", json={"ids": [ids[3]], "destino": "SEM_INTERESSE"})
    assert r.status_code == 200 and r.json()["movidas"] == 1


def test_subcategoria_nova_aparece_na_taxonomia_e_no_aplicar(client):
    r = client.post("/api/v1/config/subcategorias", json={"categoria": "SEM_INTERESSE", "label": "Já fez com outro banco"})
    assert r.status_code == 200
    subs = client.get("/api/v1/taxonomy").json()["SEM_INTERESSE"]["subs"]
    cod = next(k for k, v in subs.items() if v == "Já fez com outro banco")
    assert valid("SEM_INTERESSE", cod)
    assert client.post("/api/v1/config/subcategorias", json={"categoria": "SEM_INTERESSE", "label": "já fez com outro BANCO"}).status_code == 422
    with SessionLocal() as db:
        c = _outros(db, "fechou com outro banco")
        db.commit()
        cid = c.id
    r = client.post("/api/v1/config/outros/aplicar", json={"ids": [cid], "destino": "SEM_INTERESSE", "subcategoria": "Portou para outro banco"})
    assert r.status_code == 200
    with SessionLocal() as db:
        c = db.get(Call, cid)
        assert c.categoria == "SEM_INTERESSE" and CATEGORIES["SEM_INTERESSE"]["subs"][c.subcategoria] == "Portou para outro banco"


def test_resultado_novo_ganha_coluna_no_desempenho_na_hora(client):
    with SessionLocal() as db:
        c = _outros(db, "quer cancelar contrato antigo")
        db.commit()
        cid = c.id
    r = client.post("/api/v1/config/outros/aplicar", json={"ids": [cid], "novo": {"label": "Quer cancelar contrato"}})
    cod = r.json()["destino"]
    cols = client.get("/api/v1/desempenho", params={"data_inicio": "2026-12-01", "data_fim": "2026-12-01"}).json()["colunas"]
    assert f"cat_{cod}" in {c["chave"] for c in cols}, "sem reiniciar o servidor"
