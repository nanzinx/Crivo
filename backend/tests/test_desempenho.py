"""Painel de desempenho (L7): tabela por operador/equipe, status pelas metas, escopo do supervisor e exportação em Excel."""
import io
import itertools
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import Avaliacao, Call, OperadorEvento, PontoGrupo, PontoImportacao, PontoJornada, ScriptVersao
from app.services import desempenho, metas
from tests.helpers import criar, login

_ids = itertools.count(9_100_000)
EQ_A, EQ_B = "DESEMP EQUIPE A", "DESEMP EQUIPE B"
ANA, BETO, CAIO = "Ana Desemp", "Beto Desemp", "Caio Desemp"
DIA = datetime(2024, 3, 4, 10)
INI, FIM = "2024-03-04", "2024-03-08"


def _ligacao(operador, grupo, duracao, **kw) -> int:
    with SessionLocal() as db:
        c = Call(id_ligacao=next(_ids), status=kw.pop("status", "pendente_avaliacao"), caminho_audio="/tmp/x.mp3",
                 data_ligacao=kw.pop("data", DIA), operador_nome=operador, grupo_origem=grupo, duracao_segundos=duracao, **kw)
        db.add(c)
        db.commit()
        return c.id


def _avaliar(call_id, nota, falha=False, desfecho="recusa"):
    with SessionLocal() as db:
        script = db.scalar(select(ScriptVersao.id))
        a = Avaliacao(call_id=call_id, status="finalizada", script_versao_id=script, nota=nota, falha_critica=falha,
                      desfecho=desfecho)
        db.add(a)
        db.flush()
        db.get(Call, call_id).avaliacao_id = a.id
        db.commit()


@pytest.fixture(scope="module", autouse=True)
def dados():
    # Ana: 5 ligações (duas curtas, de 5 s), duas avaliadas e tabuladas, uma divergente, uma venda com falha crítica
    _ligacao(ANA, EQ_A, 100, tempo_reacao_operador=2)
    _ligacao(ANA, EQ_A, 5, tempo_reacao_operador=4)
    _ligacao(ANA, EQ_A, 5)
    a1 = _ligacao(ANA, EQ_A, 100, status="avaliada", tabulacao_operador="X", categoria="EM_NEGOCIACAO", divergencia_tabulacao=False)
    a2 = _ligacao(ANA, EQ_A, 100, status="avaliada", tabulacao_operador="X", categoria="LIGACAO_MUDA", divergencia_tabulacao=True)
    _avaliar(a1, 80, desfecho="venda")
    _avaliar(a2, 40, falha=True)
    # Beto: uma ligação longa (500 s), no mesmo dia; só ele tem ponto (chegou 1 h atrasado)
    _ligacao(BETO, EQ_A, 500)
    # Caio, da outra equipe: 160 s
    _ligacao(CAIO, EQ_B, 160)
    with SessionLocal() as db:
        db.add(OperadorEvento(operador_chave="ANA DESEMP", operador_nome=ANA, grupo=EQ_A, tipo="ocorrencia", origem="manual",
                              gravidade="critico", titulo="Teste", data=date(2024, 3, 5)))
        db.add(PontoGrupo(grupo=EQ_A, incluir=True, entrada_prevista="08:00", tolerancia_min=10))
        imp = PontoImportacao(tipo="ponto", data_ref=date(2024, 3, 4), arquivo="t.csv", linhas=1)
        db.add(imp)
        db.flush()
        db.add(PontoJornada(importacao_id=imp.id, data=date(2024, 3, 4), grupo=EQ_A, operador=BETO,
                            entrada_seg=9 * 3600, saida_seg=17 * 3600))
        db.commit()


@pytest.fixture
def com_login(monkeypatch):
    monkeypatch.setattr(settings, "auth_ativo", True)
    with TestClient(app) as c:
        yield c


def _tab(client, agrupar="operador", grupo=EQ_A, ini=INI, fim=FIM):
    r = client.get("/api/v1/desempenho", params={"data_inicio": ini, "data_fim": fim, "grupo": grupo, "agrupar": agrupar})
    assert r.status_code == 200, r.text
    return r.json()


def _linhas(j):
    return {l["nome"]: l["celulas"] for l in j["linhas"]}


def test_ligacoes_e_tma_por_operador(client):
    j = _tab(client)
    assert [c["grupo_coluna"] for c in j["colunas"] if c["chave"] in ("ligacoes", "tma", "nota", "tmp", "apont_criticos")] == \
        ["Volume", "Tempo", "Qualidade", "Ponto", "Apontamentos"]
    ana = _linhas(j)[ANA]
    assert ana["ligacoes"]["v"] == 5 and ana["ligacoes_dia"]["v"] == 5
    assert ana["tma"]["v"] == 100  # as ligações de 5 s são curtas e não entram no TMA
    assert ana["reacao"]["v"] == 3
    assert ana["curtas"]["v"] == 40  # 2 de 5
    assert ana["avaliacoes"]["v"] == 2 and ana["nota"]["v"] == 60 and ana["falhas"]["v"] == 1 and ana["vendas"]["v"] == 1
    assert ana["divergencia"]["v"] == 50 and ana["mudas"]["v"] == 50
    assert ana["cat_EM_NEGOCIACAO"]["v"] == 1 and ana["cat_LIGACAO_MUDA"]["v"] == 1
    assert ana["tmo"]["v"] is None and ana["tmo"]["status"] == "sem_dado"
    assert ana["apont_manuais"]["v"] == 1 and ana["apont_criticos"]["v"] == 1
    assert _linhas(j)[BETO]["tma"]["v"] == 500
    assert CAIO not in _linhas(j)  # filtro por equipe
    assert j["totais"]["celulas"]["ligacoes"]["v"] == 6 and j["linhas"][0]["equipe"] == EQ_A


def test_status_respeita_meta(client):
    j = _tab(client, grupo=None)
    ana, beto, caio = (_linhas(j)[n] for n in (ANA, BETO, CAIO))
    assert ana["tma"]["status"] == "ok" and beto["tma"]["status"] == "ruim" and caio["tma"]["status"] == "ok"
    assert ana["falhas"]["status"] == "ruim" and ana["apont_criticos"]["status"] == "ruim"
    assert ana["nota"]["meta"] == metas.padrao("nota_minima")
    with SessionLocal() as db:  # meta própria da equipe B: 150 s (+10% de faixa de atenção = 165 s)
        metas.definir(db, "tma_max_seg", 150, EQ_B)
        db.commit()
    try:
        caio = _linhas(_tab(client, grupo=None))[CAIO]
        assert caio["tma"]["meta"] == 150 and caio["tma"]["status"] == "atencao"
        assert _linhas(_tab(client, grupo=None))[ANA]["tma"]["meta"] == metas.padrao("tma_max_seg")
    finally:
        with SessionLocal() as db:
            metas.restaurar(db, "tma_max_seg", EQ_B)
            db.commit()


def test_supervisor_so_ve_sua_equipe(com_login):
    criar("sup.desemp@x.com", "supervisor", grupos=[EQ_A])
    assert login(com_login, "sup.desemp@x.com").status_code == 200
    j = _tab(com_login, grupo=None)
    assert set(_linhas(j)) == {ANA, BETO} and j["escopo"] == {"restrito": True, "grupos": [EQ_A]}
    assert j["totais"]["celulas"]["ligacoes"]["v"] >= 6
    assert _tab(com_login, grupo=EQ_B)["linhas"] == []  # pedir a equipe dos outros não vaza nada
    assert com_login.get("/api/v1/desempenho/exportar.xlsx", params={"data_inicio": INI, "data_fim": FIM}).status_code == 200
    com_login.cookies.clear()
    assert com_login.get("/api/v1/desempenho").status_code == 401


def test_agrupado_por_equipe_pondera(client):
    j = _tab(client, agrupar="equipe")
    (linha,) = j["linhas"]
    assert linha["nome"] == EQ_A and linha["operadores"] == 2
    c = linha["celulas"]
    # (3 x 100 + 1 x 500) / 4 = 200: ponderado pelo volume, e não a média das médias (300)
    assert c["tma"]["v"] == 200 and c["ligacoes"]["v"] == 6
    assert c["nota"]["v"] == 60 and c["divergencia"]["v"] == 50


def test_periodo_maximo_422(client):
    r = client.get("/api/v1/desempenho", params={"data_inicio": "2024-01-01", "data_fim": "2024-04-02"})  # 93 dias
    assert r.status_code == 422 and "92" in r.json()["detail"]
    assert client.get("/api/v1/desempenho/exportar.xlsx", params={"data_inicio": "2024-01-01", "data_fim": "2024-04-02"}).status_code == 422
    assert client.get("/api/v1/desempenho", params={"data_inicio": "2024-01-01", "data_fim": "2024-04-01", "grupo": EQ_A}).status_code == 200
    assert client.get("/api/v1/desempenho", params={"data_inicio": FIM, "data_fim": INI}).status_code == 422
    assert client.get("/api/v1/desempenho", params={"agrupar": "time"}).status_code == 422
    with SessionLocal() as db:
        with pytest.raises(desempenho.PeriodoInvalido):
            desempenho.tabela(db, date(2024, 1, 1), date(2024, 4, 2), None)


def test_sem_ponto_sem_dado(client):
    c = _linhas(_tab(client))
    for k in ("dias_presentes", "atrasos", "atrasos_min", "tmp", "almoco_acima"):
        assert c[ANA][k]["v"] is None and c[ANA][k]["status"] == "sem_dado", k
    beto = c[BETO]  # com ponto: entrou às 09:00 para um turno de 08:00 (tolerância 10 min)
    assert beto["dias_presentes"]["v"] == 1 and beto["atrasos"]["v"] == 1 and beto["atrasos_min"]["v"] == 60
    assert beto["atrasos"]["status"] == metas.classificar("atrasos_max_periodo", 1)
    assert beto["tmp"]["v"] is None  # sem relatório de pausas no dia


def test_exportar_xlsx_abas_e_formatacao_condicional(client):
    r = client.get("/api/v1/desempenho/exportar.xlsx", params={"data_inicio": INI, "data_fim": FIM, "grupo": EQ_A})
    assert r.status_code == 200
    assert "BenCrivo_desempenho_" in r.headers["content-disposition"] and r.headers["content-disposition"].endswith('.xlsx"')
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames[:4] == ["Resumo", "Operadores", "Equipes", "Metas"]
    ops = wb["Operadores"]
    assert ops["A1"].value == "Operador" and ops["C1"].value.startswith("Volume")
    assert [ops.cell(i, 1).value for i in (2, 3)] == [ANA, BETO]
    assert ops["C2"].value == 5
    regras = {str(cf.sqref): [f for r in cf.rules for f in r.formula] for cf in ops.conditional_formatting}
    assert any(sq.startswith("E") and any(">" in f for f in fs) for sq, fs in regras.items())  # TMA (coluna E) com meta máxima
    assert any(sq.startswith("I") and any("<" in f for f in fs) for sq, fs in regras.items())  # nota (mínima): regra de "menor que"
    assert wb["Equipes"]["A2"].value == EQ_A and wb["Metas"]["A2"].value


def test_operador_virtual_e_login_ignorado_ficam_fora(client):
    from datetime import date as _d, datetime as _dt
    from app.models import Call as _C, OperadorIgnorado as _OI
    with SessionLocal() as db:
        for i, nome in enumerate(("OPER VIRTUAL 12", "OPERADOR VIRTUAL - DTMF", "SUPERVISORA FORA", "PESSOA REAL")):
            db.add(_C(id_ligacao=9_190_000 + i, operador_nome=nome, grupo_origem="TIME V", status="pendente_avaliacao",
                      data_ligacao=_dt(2029, 3, 5, 10), duracao_segundos=60))
        db.add(_OI(chave="SUPERVISORA FORA", nome="Supervisora Fora"))
        db.commit()
    r = client.get("/api/v1/desempenho", params={"data_inicio": "2029-03-05", "data_fim": "2029-03-05", "grupo": ["TIME V", "OUTRO"]})
    assert r.status_code == 200, r.text
    assert [l["nome"] for l in r.json()["linhas"]] == ["PESSOA REAL"]
