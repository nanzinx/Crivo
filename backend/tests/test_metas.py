"""L4: metas configuráveis (global e por equipe) e o uso delas nos alertas."""
import itertools
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import Alerta, Avaliacao, Call, Meta, ScriptVersao
from app.services import alertas, metas, notificacoes
from helpers import criar, login

_ids = itertools.count(996000)
T = datetime(2026, 12, 11, 18, 0)


@pytest.fixture(autouse=True)
def limpo(monkeypatch):
    """Cada teste começa sem metas gravadas e sem enviar notificações."""
    monkeypatch.setattr(notificacoes, "enviar", lambda *a, **k: {"enviado": False, "motivo": "teste"})
    with SessionLocal() as db:
        db.execute(delete(Meta))
        db.commit()
    yield
    with SessionLocal() as db:
        db.execute(delete(Meta))
        db.commit()


# --------------------------------------------------------------------------- valor e herança
def test_meta_padrao_quando_nao_configurada(monkeypatch):
    monkeypatch.setattr(settings, "alerta_nota_minima", 66)
    monkeypatch.setattr(settings, "alerta_operador_taxa", 18)
    with SessionLocal() as db:
        assert metas.valor(db, "tma_max_seg") == 300
        assert metas.valor(db, "ligacoes_min_dia") == 0
        assert metas.valor(db, "nota_minima") == 66  # padrão vem do .env
        assert metas.valor(db, "divergencia_max_pct", "QUALQUER EQUIPE") == 18
        todas = metas.todas(db)
        assert set(todas) == set(metas.METAS) and todas["almoco_max_min"] == 60


def test_meta_da_equipe_sobrepoe_global():
    with SessionLocal() as db:
        metas.definir(db, "tma_max_seg", 280)
        metas.definir(db, "tma_max_seg", 240, "EQUIPE META A")
        db.commit()
        assert metas.valor(db, "tma_max_seg") == 280
        assert metas.valor(db, "tma_max_seg", "EQUIPE META A") == 240
        assert metas.valor(db, "tma_max_seg", "EQUIPE META B") == 280, "equipe sem meta própria usa a global"
        assert metas.todas(db, "EQUIPE META A")["tma_max_seg"] == 240
        assert metas.restaurar(db, "tma_max_seg", "EQUIPE META A") is True
        assert metas.valor(db, "tma_max_seg", "EQUIPE META A") == 280
        assert metas.restaurar(db, "tma_max_seg") is True
        assert metas.valor(db, "tma_max_seg") == 300
        db.commit()


def test_unicidade_meta_global():
    """O grupo global é "" (não NULL): a unicidade (chave, grupo) vale em SQLite e em PostgreSQL."""
    with SessionLocal() as db:
        db.add(Meta(chave="tmo_max_seg", grupo="", valor=1))
        db.commit()
    with SessionLocal() as db:
        db.add(Meta(chave="tmo_max_seg", grupo="", valor=2))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        metas.definir(db, "tmo_max_seg", 350)  # definir atualiza em vez de duplicar
        metas.definir(db, "tmo_max_seg", 340)
        db.commit()
        linhas = db.scalars(select(Meta).where(Meta.chave == "tmo_max_seg")).all()
        assert len(linhas) == 1 and linhas[0].valor == 340


def test_validacao_da_faixa():
    with SessionLocal() as db:
        for chave, v in (("nota_minima", 101), ("nota_minima", -1), ("tma_max_seg", float("nan")), ("nao_existe", 1)):
            with pytest.raises(ValueError):
                metas.definir(db, chave, v)


# --------------------------------------------------------------------------- classificação
def test_classificar_max_e_min():
    # "max": TMA 300 s, atenção até 10% acima (330)
    assert metas.classificar("tma_max_seg", 300, 300) == "ok"
    assert metas.classificar("tma_max_seg", 330, 300) == "atencao"
    assert metas.classificar("tma_max_seg", 331, 300) == "ruim"
    # "min": nota 70, atenção até 10% abaixo (63)
    assert metas.classificar("nota_minima", 70, 70) == "ok"
    assert metas.classificar("nota_minima", 63, 70) == "atencao"
    assert metas.classificar("nota_minima", 62, 70) == "ruim"
    # sem dado; e sem meta informada usa o padrão
    assert metas.classificar("nota_minima", None, 70) == "sem_dado"
    assert metas.classificar("tma_max_seg", 200) == "ok"
    # volume mínimo desligado (0): qualquer valor está ok
    assert metas.classificar("ligacoes_min_dia", 0, 0) == "ok"


# --------------------------------------------------------------------------- API e perfis
@pytest.fixture
def com_login(monkeypatch):
    monkeypatch.setattr(settings, "auth_ativo", True)
    with TestClient(app) as c:
        yield c


def _entrar(c, email, papel):
    criar(email, papel)
    c.cookies.clear()
    assert login(c, email).status_code == 200


def test_so_admin_altera_metas(com_login):
    c = com_login
    corpo = {"chave": "tma_max_seg", "valor": 250}
    assert c.get("/api/v1/config/metas").status_code == 401, "sem login"
    for papel in ("supervisor", "monitora", "leitura"):
        _entrar(c, f"meta.{papel}@x.com", papel)
        r = c.get("/api/v1/config/metas")
        assert r.status_code == 200 and {m["chave"] for m in r.json()["metas"]} == set(metas.METAS)
        assert c.put("/api/v1/config/metas", json=corpo).status_code == 403, papel
        assert c.delete("/api/v1/config/metas/tma_max_seg").status_code == 403, papel

    _entrar(c, "meta.admin@x.com", "admin")
    r = c.put("/api/v1/config/metas", json=corpo)
    assert r.status_code == 200
    tma = next(m for m in r.json()["metas"] if m["chave"] == "tma_max_seg")
    assert tma["global"] == 250 and tma["padrao"] == 300 and tma["sentido"] == "max" and tma["equipes"] == {}

    r = c.put("/api/v1/config/metas", json={**corpo, "grupo": "EQUIPE META API", "valor": 200})
    tma = next(m for m in r.json()["metas"] if m["chave"] == "tma_max_seg")
    assert tma["equipes"] == {"EQUIPE META API": 200} and tma["global"] == 250

    assert c.put("/api/v1/config/metas", json={"chave": "nota_minima", "valor": 150}).status_code == 422
    assert c.put("/api/v1/config/metas", json={"chave": "inventada", "valor": 1}).status_code == 422

    r = c.delete("/api/v1/config/metas/tma_max_seg", params={"grupo": "EQUIPE META API"})
    tma = next(m for m in r.json()["metas"] if m["chave"] == "tma_max_seg")
    assert tma["equipes"] == {} and tma["global"] == 250
    r = c.delete("/api/v1/config/metas/tma_max_seg")
    assert next(m for m in r.json()["metas"] if m["chave"] == "tma_max_seg")["global"] is None
    assert c.delete("/api/v1/config/metas/inventada").status_code == 404


# --------------------------------------------------------------------------- alertas
def _avaliacao(db, operador, grupo, nota):
    v = db.scalars(select(ScriptVersao).where(ScriptVersao.status == "ativa")).first()
    quando = T - timedelta(hours=2)
    c = Call(id_ligacao=next(_ids), status="avaliada", operador_nome=operador, grupo_origem=grupo, data_ligacao=quando,
             categoria="SEM_INTERESSE")
    db.add(c)
    db.flush()
    a = Avaliacao(call_id=c.id, status="finalizada", script_versao_id=v.id, nota=nota, categoria="SEM_INTERESSE",
                  finalizada_em=quando + timedelta(minutes=30), monitora_nome="Monitora")
    db.add(a)
    db.flush()
    c.avaliacao_id = a.id


def _abertos(db):
    return {a.chave: a for a in db.scalars(select(Alerta).where(Alerta.resolvido_em.is_(None)))}


def test_alerta_aderencia_usa_meta():
    equipe = "EQUIPE META ALERTA"
    with SessionLocal() as db:
        for n in (60, 62, 64):
            _avaliacao(db, "Op Meta Alerta", equipe, n)  # média 62
        db.commit()

        alertas.avaliar(db, T)
        a = _abertos(db)["aderencia:Op Meta Alerta"]
        assert "mínimo esperado: 70" in a.mensagem, "sem meta gravada vale o padrão do .env"

        metas.definir(db, "nota_minima", 60, equipe)  # meta da equipe mais branda: 62 passa
        db.commit()
        alertas.avaliar(db, T)
        assert "aderencia:Op Meta Alerta" not in _abertos(db)

        metas.definir(db, "nota_minima", 65, equipe)  # mais rígida: volta a alertar, citando a meta nova
        db.commit()
        alertas.avaliar(db, T)
        assert "mínimo esperado: 65" in _abertos(db)["aderencia:Op Meta Alerta"].mensagem

        metas.restaurar(db, "nota_minima", equipe)
        metas.definir(db, "nota_minima", 50)  # meta global mais branda
        db.commit()
        alertas.avaliar(db, T)
        assert "aderencia:Op Meta Alerta" not in _abertos(db)


def test_alerta_de_divergencia_usa_meta():
    equipe = "EQUIPE META DIV"
    with SessionLocal() as db:
        for i in range(25):  # 20% de divergência em 25 ligações avaliadas
            db.add(Call(id_ligacao=next(_ids), status="avaliada", operador_nome="Op Meta Div", grupo_origem=equipe,
                        categoria="SEM_INTERESSE", data_ligacao=T - timedelta(hours=1, minutes=i),
                        divergencia_tabulacao=i < 5, divergencia_gravidade="media" if i < 5 else None))
        db.commit()
        alertas.avaliar(db, T)
        assert "operador:Op Meta Div" in _abertos(db), "20% >= 20% (padrão)"
        metas.definir(db, "divergencia_max_pct", 30, equipe)
        db.commit()
        alertas.avaliar(db, T)
        assert "operador:Op Meta Div" not in _abertos(db)


def test_alerta_de_atraso_usa_a_meta_da_equipe():
    """Meta "Atrasos tolerados": padrão 2 (alerta a partir do 3º); a equipe pode apertar ou afrouxar."""
    from datetime import date, datetime
    from app.models import PontoGrupo, PontoImportacao, PontoJornada
    from app.services import alertas, metas as _metas
    with SessionLocal() as db:
        if not db.get(PontoGrupo, "TIME ATRASO"):
            db.add(PontoGrupo(grupo="TIME ATRASO", incluir=True, entrada_prevista="08:00", tolerancia_min=10))
        for dia in (date(2033, 3, 7), date(2033, 3, 8)):  # segunda e terça
            imp = PontoImportacao(tipo="ponto", data_ref=dia, arquivo="t", linhas=1)
            db.add(imp)
            db.flush()
            db.add(PontoJornada(importacao_id=imp.id, data=dia, operador="ATRASADA RECORRENTE", grupo="TIME ATRASO",
                                entrada_seg=9 * 3600, saida_seg=15 * 3600))
        db.commit()
        t = datetime(2033, 3, 9, 12)
        chaves = lambda: {a["chave"] for a in alertas._ponto(db, t)}  # noqa: E731
        assert "atraso:ATRASADA RECORRENTE" not in chaves(), "2 atrasos: dentro do tolerado (padrão 2)"
        _metas.definir(db, "atrasos_max_periodo", 1, "TIME ATRASO", "teste")
        db.commit()
        assert "atraso:ATRASADA RECORRENTE" in chaves(), "a equipe tolera só 1"
        _metas.restaurar(db, "atrasos_max_periodo", "TIME ATRASO")
        db.commit()
