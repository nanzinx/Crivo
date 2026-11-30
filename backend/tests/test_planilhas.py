"""Exportações em Excel com a identidade da BenConsig (ligações, avaliações, ponto)."""
import io
from datetime import datetime
from pathlib import Path

import openpyxl
import pytest

from app.database import SessionLocal
from app.models import Call
from app.services import planilha

AZUL = "FF0756A8"
FIX = Path(__file__).parent / "fixtures" / "ponto"


def _abrir(r) -> openpyxl.Workbook:
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert "BenCrivo_" in r.headers["content-disposition"] and ".xlsx" in r.headers["content-disposition"]
    return openpyxl.load_workbook(io.BytesIO(r.content))


def _marca(ws):
    """Cabeçalho na cor da marca, filtro nas colunas e cabeçalho fixo."""
    assert ws["A1"].fill.start_color.rgb == AZUL and ws["A1"].font.color.rgb == "FFFFFFFF"
    assert ws.auto_filter.ref and ws.freeze_panes == "B2"
    assert ws.conditional_formatting, "destaques e listras"


def test_ligacoes_em_excel(client):
    with SessionLocal() as db:
        for i, (cat, grav) in enumerate((("SEM_INTERESSE", "alta"), ("LIGACAO_MUDA", None))):
            db.add(Call(id_ligacao=999100 + i, status="avaliada", operador_nome="Op Planilha", grupo_origem="EQUIPE XL",
                        categoria=cat, tabulacao_operador="EM NEGOCIAÇÃO", divergencia_tabulacao=grav is not None,
                        divergencia_gravidade=grav, data_ligacao=datetime(2026, 10, 5, 10, i), duracao_segundos=90))
        db.commit()
    wb = _abrir(client.get("/api/v1/calls/export.xlsx", params={"operador": "Op Planilha"}))
    assert wb.sheetnames == ["Resumo", "Ligações", "Por resultado", "Por operador"]
    r = wb["Resumo"]
    assert r["C3"].value == "Ligações" and r["C2"].value == "BenCrivo" and r._images, "título e logo"
    assert r["B9"].value == 2, "indicador: total de ligações"
    assert r._charts, "gráfico no resumo"
    ws = wb["Ligações"]
    _marca(ws)
    assert ws["D2"].value == "Op Planilha" and ws["K2"].value in ("Alta", None)
    assert ws.cell(4, 1).value == "Total / média" and "SUBTOTAL" in str(ws.cell(4, 14).value)


def test_avaliacoes_em_excel(client):
    import itertools

    from tests import test_supervisao  # reaproveita a avaliação de script completa, com IDs próprios

    test_supervisao._ids = itertools.count(998500)
    _avaliada = test_supervisao._avaliada
    _avaliada("EQUIPE XL AV", "Op Planilha Av", nota_erros=2)
    _avaliada("EQUIPE XL AV", "Op Planilha Av 2", critico=True)
    wb = _abrir(client.get("/api/v1/supervisao/exportar.xlsx", params={"grupo": "EQUIPE XL AV"}))
    assert wb.sheetnames[:3] == ["Resumo", "Avaliações", "Por operador"]
    ws = wb["Avaliações"]
    _marca(ws)
    linhas = list(ws.iter_rows(min_row=2, max_row=3, values_only=True))
    assert {l[3] for l in linhas} == {"Op Planilha Av", "Op Planilha Av 2"}
    assert "Sim" in {l[5] for l in linhas}, "falha crítica"
    assert any(l[11] == "Treinar abertura" for l in linhas), "feedback a melhorar"
    assert "Trechos mais errados" in wb.sheetnames


def test_ponto_em_excel(client):
    arquivos = [("arquivos", (n, (FIX / n).read_bytes(), "text/csv")) for n in ("entrada-saida-ontem.csv", "pausas-ontem.csv")]
    client.post("/api/v1/ponto/importar", files=arquivos)
    wb = _abrir(client.get("/api/v1/ponto/exportar.xlsx", params={"data": "2026-11-25"}))
    assert wb.sheetnames == ["Resumo", "Ponto 25-11", "Por equipe"]
    ws = wb["Ponto 25-11"]
    _marca(ws)
    rel = client.get("/api/v1/ponto/relatorio", params={"data": "2026-11-25"}).json()["linhas"]
    primeiro = rel[0]
    assert ws["A2"].value == primeiro["operador"]
    e = ws["C2"].value  # o Excel guarda hora como fração do dia; ao reabrir vira hora
    assert ws["C2"].number_format == "hh:mm" and e.hour * 3600 + e.minute * 60 == primeiro["entrada_seg"]
    atrasados = [r for r in ws.iter_rows(min_row=2, values_only=True) if r[11]]
    assert len(atrasados) == sum(1 for l in rel if l["atraso_min"])
    entradas = _abrir(client.get("/api/v1/ponto/exportar.xlsx", params={"data": "2026-11-25", "modo": "entrada"}))
    assert [c.value for c in entradas.worksheets[1][1]] == ["Colaborador", "Equipe", "Entrada", "Atraso (min)", "Observação"]


def test_link_para_o_bencrivo_so_com_painel_url(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "painel_url", "https://bencrivo.exemplo.com.br")
    wb = _abrir(client.get("/api/v1/calls/export.xlsx", params={"operador": "Op Planilha"}))
    c = wb["Ligações"].cell(2, 18)
    assert c.value == "Abrir" and c.hyperlink.target.startswith("https://bencrivo.exemplo.com.br/ligacoes?ligacao=")


def test_segundos_viram_hora_do_excel():
    assert planilha.seg(3600) == pytest.approx(1 / 24) and planilha.seg(None) is None
