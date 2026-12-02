"""Exportação das gravações em .zip, dividido em Equipe / Operador / Cliente / Tabulação."""
import io
import itertools
import time
import zipfile

import openpyxl
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import AudioDownload, Call, Usuario
from app.services import argus_client, auth, equipes, exportar_zip
from helpers import ArgusFalso

_ids = itertools.count(980000)


def _call(tmp_path, audio=True, **kw) -> int:
    i = next(_ids)
    caminho = None
    if audio:
        caminho = tmp_path / f"{i}.mp3"
        caminho.write_bytes(b"ID3fake-mp3-" + str(i).encode())
    base = dict(id_ligacao=i, status="avaliada", caminho_audio=str(caminho) if caminho else None,
                data_ligacao=datetime(2025, 10, 6, 14, 30, 5), grupo_origem="EQUIPE ZIP", operador_nome="Op Zip",
                nome_esperado="Maria Zip", tabulacao_operador="CLIENTE NÃO TEM INTERESSE", telefone="11999990000")
    with SessionLocal() as db:
        c = Call(**{**base, **kw})
        db.add(c)
        db.commit()
        return c.id


def _zip(r) -> zipfile.ZipFile:
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    return zipfile.ZipFile(io.BytesIO(r.content))


def test_pastas_por_equipe_operador_cliente_e_tabulacao(client, tmp_path):
    a = _call(tmp_path)
    b = _call(tmp_path, nome_esperado="João/Zip?", tabulacao_operador="MUDA: CAIXA POSTAL")
    sem = _call(tmp_path, audio=False)
    z = _zip(client.get("/api/v1/calls/gravacoes.zip", params={"ids": f"{a},{b},{sem}"}))
    nomes = z.namelist()
    with SessionLocal() as db:
        id_a = db.get(Call, a).id_ligacao
    assert f"EQUIPE ZIP/Op Zip/Maria Zip/CLIENTE NÃO TEM INTERESSE/2025-10-06_143005_lig{id_a}.mp3" in nomes
    assert any(n.startswith("EQUIPE ZIP/Op Zip/João Zip/MUDA CAIXA POSTAL/") for n in nomes), "sem / ? : no nome"
    assert z.read(nomes[0]).startswith(b"ID3fake")
    wb = openpyxl.load_workbook(io.BytesIO(z.read("lista_gravacoes.xlsx")))
    assert wb.sheetnames[:2] == ["Resumo", "Gravações"]
    ws = wb["Gravações"]
    linhas = [r for r in ws.iter_rows(min_row=2, values_only=True) if r[2]]
    assert len(linhas) == 3 and sum(1 for r in linhas if r[11] == "sem gravação no servidor") == 1
    ouvir = [ws.cell(i, 1) for i in range(2, 5) if ws.cell(i, 1).value == "Ouvir"]
    assert len(ouvir) == 2 and all(c.hyperlink.target.endswith(".mp3") for c in ouvir), "o link toca o áudio extraído"
    assert len([n for n in nomes if n.endswith(".mp3")]) == 2


def test_usa_os_filtros_da_tela(client, tmp_path):
    _call(tmp_path, operador_nome="Op Filtro Zip", grupo_origem="EQUIPE FZ")
    _call(tmp_path, operador_nome="Outro Zip", grupo_origem="EQUIPE FZ")
    z = _zip(client.get("/api/v1/calls/gravacoes.zip", params={"operador": "Op Filtro Zip"}))
    mp3 = [n for n in z.namelist() if n.endswith(".mp3")]
    assert len(mp3) == 1 and mp3[0].startswith("EQUIPE FZ/Op Filtro Zip/")


def test_limite_e_filtro_vazio(client, tmp_path, monkeypatch):
    assert client.get("/api/v1/calls/gravacoes.zip", params={"operador": "Ninguém Zip"}).status_code == 404
    _call(tmp_path, operador_nome="Op Limite Zip")
    _call(tmp_path, operador_nome="Op Limite Zip")
    monkeypatch.setattr(settings, "zip_max_gravacoes", 1)
    r = client.get("/api/v1/calls/gravacoes.zip", params={"operador": "Op Limite Zip"})
    assert r.status_code == 413 and "limite" in r.json()["detail"]


def test_nome_de_pasta_seguro():
    assert exportar_zip.pasta('  a<b>c:"d|e?*  ', "x") == "a b c d e"
    assert exportar_zip.pasta(None, "Sem equipe") == "Sem equipe"
    assert exportar_zip.pasta("...", "Sem equipe") == "Sem equipe"
    assert len(exportar_zip.pasta("x" * 200, "p")) == 60


@pytest.fixture
def com_login(monkeypatch):
    monkeypatch.setattr(settings, "auth_ativo", True)
    with TestClient(app) as c:
        yield c


def _entrar(c, email, papel, grupos=None):
    with SessionLocal() as db:
        u = db.scalars(select(Usuario).where(Usuario.email == email)).first()
        u = u or auth.criar_usuario(db, email, "Pessoa Zip", "senha-forte-1", papel)
        db.flush()
        if grupos is not None:
            equipes.definir(db, u.id, grupos)
        db.commit()
    c.cookies.clear()
    assert c.post("/api/v1/auth/login", json={"email": email, "senha": "senha-forte-1"}).status_code == 200


def test_permissoes_e_equipe_do_supervisor(com_login, tmp_path):
    minha = _call(tmp_path, grupo_origem="EQUIPE ZIP SUP")
    outra = _call(tmp_path, grupo_origem="EQUIPE ZIP OUTRA")
    _entrar(com_login, "leitura.zip@x.com", "leitura")
    assert com_login.get("/api/v1/calls/gravacoes.zip", params={"ids": str(minha)}).status_code == 403
    _entrar(com_login, "monitora.zip@x.com", "monitora")
    assert com_login.get("/api/v1/calls/gravacoes.zip", params={"ids": f"{minha},{outra}"}).status_code == 200
    _entrar(com_login, "sup.zip@x.com", "supervisor", ["EQUIPE ZIP SUP"])
    z = _zip(com_login.get("/api/v1/calls/gravacoes.zip", params={"ids": f"{minha},{outra}"}))
    assert {n.split("/")[0] for n in z.namelist() if n.endswith(".mp3")} == {"EQUIPE ZIP SUP"}


# --------------------------------------------------------------------------- gravações que faltam (sob demanda)
@pytest.fixture
def argus(monkeypatch, tmp_path):
    pasta = tmp_path / "argus"
    pasta.mkdir()
    monkeypatch.setattr(settings, "argus_download_dir", str(pasta))
    falso = ArgusFalso(pasta)
    monkeypatch.setattr(argus_client, "download_gravacao", falso)
    return falso


def _no_argus(tmp_path, **kw) -> int:
    """Ligação com a gravação só no Argus (ainda não baixada)."""
    return _call(tmp_path, audio=False, id_campanha=7, origem="argus", audio_status="nao_baixado", **kw)


def _carregar(ids) -> list[Call]:
    with SessionLocal() as db:
        return db.scalars(select(Call).where(Call.id.in_(ids))).all()


def test_zip_baixa_do_argus_as_que_faltam_e_lista_o_motivo(client, tmp_path, argus):
    ids = [_call(tmp_path), _no_argus(tmp_path), _no_argus(tmp_path), _no_argus(tmp_path), _call(tmp_path, audio=False)]
    no_disco, baixar, nao_tem, falha, sem = (c.id_ligacao for c in sorted(_carregar(ids), key=lambda c: c.id))
    argus.erros = {nao_tem: argus_client.GravacaoInexistente("Gravação não encontrada"),
                   falha: argus_client.ArgusError("timeout no Argus")}
    z = _zip(client.get("/api/v1/calls/gravacoes.zip", params={"ids": ",".join(map(str, ids))}))
    mp3 = [n for n in z.namelist() if n.endswith(".mp3")]
    assert len(mp3) == 2 and any(f"lig{baixar}" in n for n in mp3) and any(f"lig{no_disco}" in n for n in mp3)
    ws = openpyxl.load_workbook(io.BytesIO(z.read("lista_gravacoes.xlsx")))["Gravações"]
    motivo = {r[2]: r[11] for r in ws.iter_rows(min_row=2, values_only=True) if r[2]}
    assert motivo[nao_tem] == "o Argus não tem esta gravação"
    assert motivo[falha].startswith("falha no download do Argus") and "timeout no Argus" in motivo[falha]
    assert motivo[sem] == "sem gravação no servidor"
    assert sorted(argus.chamadas) == sorted([baixar, nao_tem, falha]), "só busca no Argus o que falta"
    with SessionLocal() as db:
        regs = db.scalars(select(AudioDownload).where(AudioDownload.call_id.in_(ids))).all()
    assert len(regs) == 3 and {r.motivo for r in regs} == {"zip"}


def test_zip_baixa_no_maximo_4_ao_mesmo_tempo(tmp_path, argus, monkeypatch):
    monkeypatch.setattr(settings, "zip_download_concorrencia", 4)
    argus.atraso = 0.15
    calls = _carregar([_no_argus(tmp_path) for _ in range(10)])
    passos = []
    faltas = exportar_zip.baixar_faltantes(calls, progresso=lambda feitas, total: passos.append((feitas, total)))
    assert faltas == {} and len(argus.chamadas) == 10
    assert 1 < argus.max_ativos <= 4
    assert passos[0] == (0, 10) and passos[-1] == (10, 10)


def test_disjuntor_para_quando_o_argus_cai(tmp_path, argus, monkeypatch):
    monkeypatch.setattr(settings, "zip_download_concorrencia", 1)
    argus.erro = argus_client.ArgusError("503 Argus fora do ar")
    faltas = exportar_zip.baixar_faltantes(_carregar([_no_argus(tmp_path) for _ in range(14)]))
    assert len(argus.chamadas) == exportar_zip.DISJUNTOR == 10, "não insiste com o Argus fora"
    assert len(faltas) == 14 and sum("interrompido" in m for m in faltas.values()) == 4


def test_prazo_esgotado_sai_com_o_que_deu_tempo(tmp_path, argus):
    faltas = exportar_zip.baixar_faltantes(_carregar([_no_argus(tmp_path) for _ in range(3)]), prazo_s=-1)
    assert argus.chamadas == [] and len(faltas) == 3 and all("prazo" in m for m in faltas.values())


def _esperar_job(c, job_id, segundos=15) -> dict:
    fim = time.time() + segundos
    while True:
        j = c.get(f"/api/v1/calls/gravacoes-zip/{job_id}").json()
        if j["status"] in ("pronto", "erro") or time.time() > fim:
            return j
        time.sleep(0.05)


def test_job_do_zip_tem_dono_e_limite(com_login, tmp_path, argus):
    argus.atraso = 1.5  # os jobs ficam montando enquanto o teste pede outros
    ids = ",".join(str(_no_argus(tmp_path, grupo_origem="EQUIPE JOB")) for _ in range(2))
    url = "/api/v1/calls/gravacoes-zip"
    _entrar(com_login, "leitura.job@x.com", "leitura")
    assert com_login.post(url, params={"ids": ids}).status_code == 403
    _entrar(com_login, "ana.job@x.com", "monitora")
    r = com_login.post(url, params={"ids": ids})
    assert r.status_code == 202, r.text
    ana = r.json()
    assert ana["total"] == 2 and ana["status"] in ("na_fila", "baixando") and ana["dono"] == "Pessoa Zip"
    assert com_login.post(url, params={"ids": ids}).status_code == 429, "um por pessoa"
    assert com_login.get(f"{url}/{ana['id']}/arquivo").status_code == 409, "ainda montando"
    _entrar(com_login, "bia.job@x.com", "monitora")
    assert com_login.get(f"{url}/{ana['id']}").status_code == 404, "o .zip é de quem pediu"
    assert com_login.get(f"{url}/{ana['id']}/arquivo").status_code == 404
    bia = com_login.post(url, params={"ids": ids})
    assert bia.status_code == 202
    _entrar(com_login, "sup.job@x.com", "supervisor", ["EQUIPE JOB"])
    r = com_login.post(url, params={"ids": ids})
    assert r.status_code == 429 and "2 arquivos" in r.json()["detail"], "dois no servidor ao mesmo tempo"

    _entrar(com_login, "admin.job@x.com", "admin")  # o administrador acompanha qualquer um
    j = _esperar_job(com_login, ana["id"])
    assert (j["status"], j["incluidas"], j["sem_audio"], j["a_baixar"], j["baixadas"]) == ("pronto", 2, 0, 2, 2)
    z = _zip(com_login.get(f"{url}/{ana['id']}/arquivo"))
    assert len([n for n in z.namelist() if n.endswith(".mp3")]) == 2
    assert _esperar_job(com_login, bia.json()["id"])["status"] == "pronto"
    assert len(argus.chamadas) == 2, "os dois jobs pediram as mesmas: uma vez cada no Argus"
