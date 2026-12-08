"""Logins desconsiderados e horário próprio do operador (só de segunda a sexta)."""
from datetime import date

from sqlalchemy import delete, select

from app.database import SessionLocal
from app.models import OperadorHorario, OperadorIgnorado, PontoGrupo, PontoImportacao, PontoJornada
from app.services import ponto

SEG = date(2027, 5, 3)  # segunda-feira
SAB = date(2027, 5, 8)


def _jornada(db, dia, nome, grupo, entrada_h, entrada_m=0):
    imp = PontoImportacao(tipo="ponto", data_ref=dia, arquivo="teste", linhas=1)
    db.add(imp)
    db.flush()
    db.add(PontoJornada(importacao_id=imp.id, data=dia, operador=nome, grupo=grupo,
                        entrada_seg=entrada_h * 3600 + entrada_m * 60, saida_seg=(entrada_h + 6) * 3600))


def _limpar(db):
    db.execute(delete(OperadorIgnorado))
    db.execute(delete(OperadorHorario))
    db.commit()


def test_login_ignorado_some_do_ponto_e_da_api(client):
    with SessionLocal() as db:
        _limpar(db)
        if not db.get(PontoGrupo, "TIME IGN"):
            db.add(PontoGrupo(grupo="TIME IGN", incluir=True, entrada_prevista="08:00", tolerancia_min=10))
        _jornada(db, SEG, "SUPERVISORA TESTE", "TIME IGN", 9)
        _jornada(db, SEG, "OPERADOR NORMAL", "TIME IGN", 9)
        db.commit()
    r = client.post("/api/v1/config/operadores-ignorados", json={"nome": "Supervisora Teste", "motivo": "supervisão"})
    assert r.status_code == 200 and r.json()["itens"][0]["nome"] == "Supervisora Teste"
    assert client.post("/api/v1/config/operadores-ignorados", json={"nome": "SUPERVISORA  TESTE"}).status_code == 409
    with SessionLocal() as db:
        nomes = [l.operador for l in ponto.relatorio(db, SEG, completo=False)]
    assert "OPERADOR NORMAL" in nomes and "SUPERVISORA TESTE" not in nomes
    iid = r.json()["itens"][0]["id"]
    assert client.delete(f"/api/v1/config/operadores-ignorados/{iid}").json()["itens"] == []


def test_horario_proprio_vale_no_atraso_e_fim_de_semana_nao_atrasa(client):
    with SessionLocal() as db:
        _limpar(db)
        if not db.get(PontoGrupo, "TIME HOR"):
            db.add(PontoGrupo(grupo="TIME HOR", incluir=True, entrada_prevista="08:00", tolerancia_min=10))
        _jornada(db, SEG, "OPERADORA TARDE", "TIME HOR", 13, 30)
        _jornada(db, SAB, "OPERADORA TARDE", "TIME HOR", 13, 30)
        db.commit()
        antes = next(l for l in ponto.relatorio(db, SEG, completo=False) if l.operador == "OPERADORA TARDE")
    assert antes.atraso_min > 300, "pelo horário da equipe (08:00) seria atraso enorme"
    assert client.put("/api/v1/ponto/horarios", json={"nome": "Operadora Tarde", "entrada": "13:00", "saida": "19:00"}).status_code == 200
    assert client.put("/api/v1/ponto/horarios", json={"nome": "X", "entrada": "25:99"}).status_code == 422
    with SessionLocal() as db:
        seg = next(l for l in ponto.relatorio(db, SEG, completo=False) if l.operador == "OPERADORA TARDE")
        sab = next(l for l in ponto.relatorio(db, SAB, completo=False) if l.operador == "OPERADORA TARDE")
    assert seg.atraso_min == 30, "13:30 com entrada própria às 13:00 e tolerância de 10 min"
    assert sab.atraso_min == 0, "sábado não conta atraso (trabalho de segunda a sexta)"
    assert client.get("/api/v1/ponto/horarios").json()["itens"][0]["entrada"] == "13:00"


def test_dia_fechado_vem_do_cache_e_recalcula_quando_muda(client):
    from app.models import PontoCache
    dia = date(2025, 5, 12)  # segunda (dia já fechado)
    with SessionLocal() as db:
        _limpar(db)
        if not db.get(PontoGrupo, "TIME CACHE"):
            db.add(PontoGrupo(grupo="TIME CACHE", incluir=True, entrada_prevista="08:00", tolerancia_min=10))
        _jornada(db, dia, "OPERADOR CACHE", "TIME CACHE", 9)
        db.commit()
        assert next(l for l in ponto.relatorio(db, dia, completo=False) if l.operador == "OPERADOR CACHE").atraso_min == 60
        assert db.scalars(select(PontoCache).where(PontoCache.data == dia)).first() is not None, "dia fechado guardado"
        assert next(l for l in ponto.relatorio(db, dia, completo=False) if l.operador == "OPERADOR CACHE").atraso_min == 60
    client.put("/api/v1/ponto/horarios", json={"nome": "Operador Cache", "entrada": "09:00"})  # muda o resultado
    with SessionLocal() as db:
        assert next(l for l in ponto.relatorio(db, dia, completo=False) if l.operador == "OPERADOR CACHE").atraso_min == 0
        _limpar(db)
