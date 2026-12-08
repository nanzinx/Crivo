"""Plano de ação da devolutiva: combinado com o operador e a evolução no trecho do script."""
from datetime import datetime, timedelta

from sqlalchemy import select

from app.database import SessionLocal
from app.models import Avaliacao, AvaliacaoItem, Call, PlanoAcao, ScriptItem
from app.services import planos

_ids = iter(range(9_800_000, 9_900_000))


def _avaliacao(db, operador, item_id, estado, quando):
    c = Call(id_ligacao=next(_ids), status="avaliada", operador_nome=operador, grupo_origem="TIME PLANO")
    db.add(c)
    db.flush()
    a = Avaliacao(call_id=c.id, status="finalizada", finalizada_em=quando, nota=80)
    db.add(a)
    db.flush()
    db.add(AvaliacaoItem(avaliacao_id=a.id, item_id=item_id, estado=estado))


def test_criar_plano_e_acompanhar_a_evolucao(client):
    with SessionLocal() as db:
        item = db.scalars(select(ScriptItem)).first()
        texto, iid = item.texto, item.id
    r = client.post("/api/v1/planos", json={"operador": "Operadora Plano", "combinado": "Treinar a abertura",
                                            "item_texto": texto, "prazo": "2030-01-10"})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["status"] == "aberto" and p["evolucao"]["tendencia"] in ("aguardando", "sem_base")
    with SessionLocal() as db:
        criado = db.get(PlanoAcao, p["id"]).criado_em
        for d in (2, 3, 4):  # antes: errou 3 de 3
            _avaliacao(db, "OPERADORA PLANO", iid, "errou", criado - timedelta(days=d))
        for d in (1, 2):  # depois: acertou 2 de 2
            _avaliacao(db, "Operadora Plano", iid, "acertou", criado + timedelta(hours=d))
        _avaliacao(db, "Outra Pessoa", iid, "errou", criado + timedelta(hours=3))  # de outro operador: não conta
        db.commit()
    ev = client.get("/api/v1/planos", params={"operador": "operadora plano"}).json()["itens"][0]["evolucao"]
    assert ev["antes"] == {"avaliados": 3, "erros": 3, "erro_pct": 100.0}
    assert ev["depois"]["erro_pct"] == 0.0 and ev["tendencia"] == "melhorou"
    r = client.patch(f"/api/v1/planos/{p['id']}", json={"status": "concluido", "encerramento": "acertou nas últimas"})
    assert r.json()["status"] == "concluido" and r.json()["encerrado_por"]
    assert client.patch(f"/api/v1/planos/{p['id']}", json={"status": "x"}).status_code == 422


def test_plano_livre_sem_trecho_nao_tem_evolucao(client):
    r = client.post("/api/v1/planos", json={"operador": "Op Livre", "combinado": "Chegar no horário"})
    assert r.status_code == 200 and r.json()["evolucao"] is None
    assert client.post("/api/v1/planos", json={"operador": "Op Livre", "combinado": "x"}).status_code == 422
