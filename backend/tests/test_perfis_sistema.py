"""Perfis: Alertas, relatórios e Saúde do sistema só para admin e leitura; supervisor e monitora usam as notificações."""
import itertools

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import Alerta, agora
from app.services import notificacoes
from helpers import criar, login

EQ_A, EQ_B = "EQUIPE PERFIS A", "EQUIPE PERFIS B"
_seq = itertools.count(1)

ROTAS_SISTEMA = [
    ("get", "/api/v1/saude"),
    ("get", "/api/v1/alertas"),
    ("get", "/api/v1/relatorios"),
    ("post", "/api/v1/alertas/avaliar"),
    ("post", "/api/v1/relatorios/gerar"),
    ("post", "/api/v1/notificacoes/teste"),
]


@pytest.fixture
def com_login(monkeypatch):
    monkeypatch.setattr(settings, "auth_ativo", True)
    monkeypatch.setattr(notificacoes, "enviar", lambda *a, **k: {"enviado": False, "motivo": "teste"})
    with TestClient(app) as c:
        yield c


def _entrar(c, email, papel, grupos=None):
    criar(email, papel, grupos=grupos)
    c.cookies.clear()
    assert login(c, email).status_code == 200


@pytest.fixture
def alertas_abertos():
    """Um alerta aberto por situação; devolve as chaves (únicas por teste)."""
    n = next(_seq)
    chaves = {k: f"perfis:{k}:{n}" for k in ("eq_a", "eq_b", "geral", "sistema", "resolvido_a")}
    with SessionLocal() as db:
        db.add_all([
            Alerta(chave=chaves["eq_a"], tipo="aderencia", grupo=EQ_A, nivel="critico", titulo="Nota baixa A", mensagem="x"),
            Alerta(chave=chaves["eq_b"], tipo="atraso", grupo=EQ_B, nivel="atencao", titulo="Atraso B", mensagem="x"),
            Alerta(chave=chaves["geral"], tipo="tronco", grupo=None, nivel="atencao", titulo="Tronco mudo", mensagem="x"),
            Alerta(chave=chaves["sistema"], tipo="sistema", grupo=None, nivel="critico", titulo="Integração caída", mensagem="x"),
            Alerta(chave=chaves["resolvido_a"], tipo="aderencia", grupo=EQ_A, nivel="atencao", titulo="Já resolvido",
                   mensagem="x", resolvido_em=agora()),
        ])
        db.commit()
    return chaves


def _status(c, metodo, rota):
    return getattr(c, metodo)(rota).status_code


def _notificacoes(c) -> set[str]:
    r = c.get("/api/v1/notificacoes")
    assert r.status_code == 200, r.text
    return {a["chave"] for a in r.json()["itens"]}


def test_supervisor_nao_acessa_saude_nem_alertas(com_login):
    _entrar(com_login, "sup.perfis@x.com", "supervisor", [EQ_A])
    for metodo, rota in ROTAS_SISTEMA:
        assert _status(com_login, metodo, rota) == 403, f"{metodo.upper()} {rota}"
    r = com_login.get("/api/v1/saude")
    assert "administradores" in r.json()["detail"]
    assert com_login.get("/api/v1/calls").status_code == 200, "o resto do painel continua liberado"
    assert com_login.get("/api/v1/notificacoes").status_code == 200


def test_monitora_nao_acessa_saude_nem_alertas(com_login):
    _entrar(com_login, "mon.perfis@x.com", "monitora")
    for metodo, rota in ROTAS_SISTEMA:
        assert _status(com_login, metodo, rota) == 403, f"{metodo.upper()} {rota}"
    assert com_login.get("/api/v1/notificacoes").status_code == 200


def test_admin_e_leitura_acessam(com_login):
    _entrar(com_login, "adm.perfis@x.com", "admin")
    for rota in ("/api/v1/saude", "/api/v1/alertas", "/api/v1/relatorios", "/api/v1/notificacoes"):
        assert com_login.get(rota).status_code == 200, rota
    assert com_login.post("/api/v1/notificacoes/teste").status_code == 200
    _entrar(com_login, "leit.perfis@x.com", "leitura")
    for rota in ("/api/v1/saude", "/api/v1/alertas", "/api/v1/relatorios", "/api/v1/notificacoes"):
        assert com_login.get(rota).status_code == 200, rota
    r = com_login.post("/api/v1/alertas/avaliar")
    assert r.status_code == 403 and "leitura" in r.json()["detail"], "leitura só consulta"


def test_sem_login_ativo_todos_acessam(client):
    assert client.get("/api/v1/saude").status_code == 200
    assert client.get("/api/v1/alertas").status_code == 200


def test_notificacoes_supervisor_so_da_equipe(com_login, alertas_abertos):
    k = alertas_abertos
    _entrar(com_login, "sup.perfis@x.com", "supervisor", [EQ_A])
    vistas = _notificacoes(com_login)
    assert k["eq_a"] in vistas and k["geral"] in vistas
    assert k["eq_b"] not in vistas, "alerta de outra equipe não aparece"
    assert k["resolvido_a"] not in vistas, "só os abertos"

    _entrar(com_login, "sup.sem.perfis@x.com", "supervisor", [])
    assert _notificacoes(com_login) == set(), "supervisor sem equipe não vê nada"

    _entrar(com_login, "mon.perfis@x.com", "monitora")
    vistas = _notificacoes(com_login)
    assert {k["eq_a"], k["eq_b"], k["geral"]} <= vistas, "monitora vê todas as equipes"


def test_notificacoes_sem_alertas_de_sistema(com_login, alertas_abertos):
    k = alertas_abertos
    for email, papel, grupos in (("adm.perfis@x.com", "admin", None), ("mon.perfis@x.com", "monitora", None),
                                 ("sup.perfis@x.com", "supervisor", [EQ_A])):
        _entrar(com_login, email, papel, grupos)
        vistas = _notificacoes(com_login)
        assert k["sistema"] not in vistas, papel
        assert all(not c.startswith("perfis:sistema") for c in vistas)
    r = com_login.post("/api/v1/notificacoes")
    assert r.status_code == 405, "somente leitura"
