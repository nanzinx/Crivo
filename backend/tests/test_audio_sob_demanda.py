"""Gravação sob demanda: baixa do Argus quando alguém ouve, avalia ou exporta; apaga 48 h depois do último acesso."""
import base64
import itertools
import json
import threading
import time
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import worker
from app.api import calls as calls_api
from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import AudioDownload, Call, agora
from app.services import argus_client, audio
from helpers import criar, login

_ids = itertools.count(1_200_000)


class ArgusFalso:
    """Faz o papel de argus_client.download_gravacao: escreve o arquivo na pasta do Argus e conta as chamadas."""

    def __init__(self, pasta):
        self.pasta, self.chamadas, self.atraso, self.erro = pasta, [], 0.0, None

    def __call__(self, camp, lig, pre_atendimento=False):
        self.chamadas.append(lig)
        time.sleep(self.atraso)
        if self.erro:
            raise self.erro
        out = self.pasta / f"c{camp}_id{lig}.mp3"
        out.write_bytes(b"ID3" + bytes(997))
        return out


@pytest.fixture
def argus(monkeypatch, tmp_path):
    pasta = tmp_path / "argus"
    pasta.mkdir()
    monkeypatch.setattr(settings, "argus_download_dir", str(pasta))
    monkeypatch.setattr(settings, "recordings_dir", str(tmp_path / "acervo"))
    falso = ArgusFalso(pasta)
    monkeypatch.setattr(argus_client, "download_gravacao", falso)
    return falso


def _call(**kw) -> int:
    base = dict(id_ligacao=next(_ids), id_campanha=7, origem="argus", status="pendente_avaliacao",
                audio_status="nao_baixado", grupo_origem="EQUIPE AUDIO")
    with SessionLocal() as db:
        c = Call(**{**base, **kw})
        db.add(c)
        db.commit()
        return c.id


def _ler(cid: int) -> Call:
    with SessionLocal() as db:
        return db.get(Call, cid)


def _esperar(client, cid: int, segundos: float = 5) -> dict:
    """Consulta o estado como o player faz, até sair de "baixando"."""
    fim = time.time() + segundos
    while True:
        d = client.get(f"/api/v1/calls/{cid}/audio/estado").json()
        if d["estado"] != "baixando" or time.time() > fim:
            return d
        time.sleep(0.05)


def _downloads(cid: int) -> list[AudioDownload]:
    with SessionLocal() as db:
        return db.scalars(select(AudioDownload).where(AudioDownload.call_id == cid).order_by(AudioDownload.id)).all()


# --------------------------------------------------------------------------- download sob demanda
def test_um_download_para_duas_requisicoes(client, argus):
    argus.atraso = 0.4
    cid = _call()
    a = client.get(f"/api/v1/calls/{cid}/audio/estado", params={"preparar": "true"}).json()
    b = client.get(f"/api/v1/calls/{cid}/audio/estado", params={"preparar": "true"}).json()
    assert a["estado"] == b["estado"] == "baixando" and a["pronto"] is False
    assert "Buscando a gravação no Argus" in a["mensagem"]
    d = _esperar(client, cid)
    assert d["estado"] == "disponivel" and d["pronto"] and d["expira_em"]
    assert len(argus.chamadas) == 1 and len(_downloads(cid)) == 1
    c = _ler(cid)
    assert c.caminho_audio.endswith(f"c7_id{c.id_ligacao}.mp3") and c.audio_baixado_em and c.audio_ultimo_acesso_em


def test_threads_ao_mesmo_tempo_baixam_uma_vez(argus):
    """A trava no banco segura a fila e o .zip baixando a mesma ligação ao mesmo tempo."""
    argus.atraso = 0.3
    cid = _call()
    res = []
    ts = [threading.Thread(target=lambda: res.append(audio.baixar(cid, "zip"))) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(res) == ["baixando", "baixando", "disponivel"] and len(argus.chamadas) == 1
    assert audio.baixar(cid, "zip") == "disponivel" and len(argus.chamadas) == 1, "já no disco: não baixa de novo"


def test_trava_vencida_libera_outro_download(argus):
    cid = _call(audio_status="baixando", audio_baixando_ate=agora() + timedelta(seconds=60))
    with SessionLocal() as db:
        c = db.get(Call, cid)
        assert audio.estado(c) == "baixando" and audio.reservar(db, c) is False
    assert audio.baixar(cid) == "baixando" and argus.chamadas == [], "alguém está baixando: não duplica"
    with SessionLocal() as db:  # o processo morreu no meio: a trava vence sozinha (timeout do Argus + 30 s)
        db.get(Call, cid).audio_baixando_ate = agora() - timedelta(seconds=1)
        db.commit()
        assert audio.estado(db.get(Call, cid)) == "nao_baixado"
    assert audio.baixar(cid) == "disponivel" and len(argus.chamadas) == 1
    assert audio.TRAVA == timedelta(seconds=argus_client.TIMEOUT + 30)


def test_get_do_arquivo_responde_202_e_depois_200(client, argus, monkeypatch):
    monkeypatch.setattr(calls_api, "ESPERA_AUDIO_S", 0.1)
    argus.atraso = 0.5
    cid = _call()
    r = client.get(f"/api/v1/calls/{cid}/audio")
    assert r.status_code == 202 and r.headers["retry-after"] == "2" and r.json()["estado"] == "baixando"
    assert _esperar(client, cid)["pronto"]
    r = client.get(f"/api/v1/calls/{cid}/audio")
    assert r.status_code == 200 and r.content.startswith(b"ID3") and r.headers["content-type"] == "audio/mpeg"
    assert len(argus.chamadas) == 1


def test_download_rapido_ja_sai_no_primeiro_get(client, argus):
    cid = _call()
    r = client.get(f"/api/v1/calls/{cid}/audio")
    assert r.status_code == 200 and r.content.startswith(b"ID3")


def test_410_quando_o_argus_nao_tem_a_gravacao(client, argus):
    argus.erro = argus_client.GravacaoInexistente("Gravação não encontrada")
    cid = _call()
    r = client.get(f"/api/v1/calls/{cid}/audio")
    assert r.status_code == 410 and "não tem esta gravação" in r.json()["detail"]
    d = client.get(f"/api/v1/calls/{cid}/audio/estado", params={"preparar": "true"}).json()
    assert d["estado"] == "indisponivel" and d["pode_tentar_de_novo"] and len(argus.chamadas) == 1, "não insiste sozinho"
    assert _ler(cid).status == "pendente_avaliacao", "segue na fila: a monitora pode marcar como não avaliável"


def test_502_quando_falha_e_tentar_de_novo(client, argus):
    argus.erro = argus_client.ArgusError("401 em /cmd/downloadgravacao: Token inválido")
    cid = _call()
    r = client.get(f"/api/v1/calls/{cid}/audio")
    assert r.status_code == 502 and "Token inválido" in r.json()["detail"]
    d = client.get(f"/api/v1/calls/{cid}/audio/estado", params={"preparar": "true"}).json()
    assert d["estado"] == "falhou" and d["pode_tentar_de_novo"] and "Token inválido" in d["erro"]
    assert len(argus.chamadas) == 1, "falha recente: só tenta de novo quando pedirem"
    argus.erro = None
    d = client.get(f"/api/v1/calls/{cid}/audio/estado", params={"tentar_de_novo": "true"}).json()
    assert d["estado"] in ("baixando", "disponivel")
    assert _esperar(client, cid)["pronto"] and len(argus.chamadas) == 2
    assert [d.resultado for d in _downloads(cid)] == ["falhou", "disponivel"]
    c = _ler(cid)
    assert c.audio_erro is None and c.audio_erro_em is None


def test_falha_antiga_tenta_de_novo_sozinha(client, argus):
    cid = _call(audio_status="falhou", audio_erro="timeout", audio_erro_em=agora() - timedelta(minutes=10))
    client.get(f"/api/v1/calls/{cid}/audio/estado", params={"preparar": "true"})
    assert _esperar(client, cid)["pronto"] and len(argus.chamadas) == 1


def test_sem_gravacao_404(client, argus):
    cid = _call(id_campanha=None, origem="csv", audio_status=None, status="pendente")
    assert client.get(f"/api/v1/calls/{cid}/audio").status_code == 404
    d = client.get(f"/api/v1/calls/{cid}/audio/estado", params={"preparar": "true"}).json()
    assert d["estado"] == "indisponivel" and d["tem_gravacao"] is False and not d["pode_tentar_de_novo"]
    assert "não tem gravação" in d["mensagem"] and argus.chamadas == []
    assert client.post(f"/api/v1/calls/{cid}/resultado", json={"categoria": "SEM_INTERESSE"}).status_code == 409


def test_acervo_local_toca_sem_argus(client, argus, tmp_path):
    arq = tmp_path / "local.wav"
    arq.write_bytes(b"RIFF" + bytes(60))
    cid = _call(id_campanha=None, origem="local", caminho_audio=str(arq), audio_status="disponivel")
    r = client.get(f"/api/v1/calls/{cid}/audio")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    d = client.get(f"/api/v1/calls/{cid}/audio/estado").json()
    assert d["estado"] == "disponivel" and d["expira_em"] is None, "o acervo local nunca é apagado"


def test_acesso_renova_no_maximo_a_cada_10_min(client, argus):
    cid = _call()
    assert client.get(f"/api/v1/calls/{cid}/audio").status_code == 200
    with SessionLocal() as db:
        db.get(Call, cid).audio_ultimo_acesso_em = antes = agora() - timedelta(minutes=30)
        db.commit()
    assert client.get(f"/api/v1/calls/{cid}/audio").status_code == 200
    renovado = _ler(cid).audio_ultimo_acesso_em
    assert renovado > antes + timedelta(minutes=29)
    client.get(f"/api/v1/calls/{cid}/audio", headers={"Range": "bytes=0-10"})
    assert _ler(cid).audio_ultimo_acesso_em == renovado, "o player pede pedaços: não grava a cada um"
    d = client.get(f"/api/v1/calls/{cid}/audio/estado").json()
    assert d["expira_em"] == (renovado + timedelta(hours=settings.audio_retencao_horas)).isoformat()


def test_analisar_sem_arquivo_pede_para_ouvir_antes(client, argus):
    argus.atraso = 0.3
    cid = _call()
    r = client.post(f"/api/v1/calls/{cid}/analise-audio")
    assert r.status_code == 409 and "aguarde" in r.json()["detail"]
    assert _esperar(client, cid)["pronto"], "o pedido de análise já buscou a gravação"
    assert [d.motivo for d in _downloads(cid)] == ["analisar"]


def test_fila_e_avaliacao_sem_audio_baixado(client, argus):
    cid = _call(data_ligacao=agora() - timedelta(days=4000))
    item = next(i for i in client.get("/api/v1/avaliacoes/fila", params={"page_size": 100}).json()["itens"]
                if i["id"] == cid)
    assert item["audio_estado"] == "nao_baixado" and item["tem_audio"] is True
    assert client.post(f"/api/v1/calls/{cid}/avaliacao").status_code == 200, "avalia: o áudio vem quando abrir"
    assert argus.chamadas == []
    detalhe = client.get(f"/api/v1/calls/{cid}").json()
    assert detalhe["audio"]["estado"] == "nao_baixado" and detalhe["audio_estado"] == "nao_baixado"


def test_reprocessar_baixa_de_novo_mesmo_no_disco(client, argus):
    cid = _call()
    assert client.get(f"/api/v1/calls/{cid}/audio").status_code == 200
    assert client.post(f"/api/v1/sync/reprocess/{cid}").json()["enfileirada"] is True
    fim = time.time() + 5
    while len(_downloads(cid)) < 2 and time.time() < fim:
        time.sleep(0.05)
    assert [d.motivo for d in _downloads(cid)] == ["ouvir", "reprocessar"] and len(argus.chamadas) == 2
    sem = _call(id_campanha=None, origem="local", audio_status=None)
    assert client.post(f"/api/v1/sync/reprocess/{sem}").status_code == 409


# --------------------------------------------------------------------------- perfis e LGPD
@pytest.fixture
def com_login(monkeypatch):
    monkeypatch.setattr(settings, "auth_ativo", True)
    with TestClient(app) as c:
        yield c


def test_leitura_ouve_mas_nao_reprocessa_e_fica_no_log(com_login, argus):
    uid = criar("leitura.audio@x.com", "leitura", nome="Lia Leitura")
    cid = _call()
    assert login(com_login, "leitura.audio@x.com").status_code == 200
    r = com_login.get(f"/api/v1/calls/{cid}/audio")
    assert r.status_code == 200 and r.content.startswith(b"ID3"), "ouvir é GET: o perfil leitura também ouve"
    assert com_login.post(f"/api/v1/sync/reprocess/{cid}").status_code == 403
    assert com_login.post(f"/api/v1/calls/{cid}/analise-audio").status_code == 403
    (d,) = _downloads(cid)
    assert (d.usuario_id, d.usuario_nome, d.motivo, d.ok, d.resultado) == (uid, "Lia Leitura", "ouvir", True, "disponivel")
    assert d.bytes == 1000 and d.segundos is not None and d.concluido_em >= d.iniciado_em


def test_supervisor_so_ouve_a_propria_equipe(com_login, argus):
    criar("sup.audio@x.com", "supervisor", grupos=["EQUIPE AUDIO SUP"])
    minha, outra = _call(grupo_origem="EQUIPE AUDIO SUP"), _call(grupo_origem="EQUIPE AUDIO OUTRA")
    login(com_login, "sup.audio@x.com")
    assert com_login.get(f"/api/v1/calls/{outra}/audio/estado", params={"preparar": "true"}).status_code == 404
    assert com_login.get(f"/api/v1/calls/{outra}/audio").status_code == 404
    assert com_login.get(f"/api/v1/calls/{minha}/audio").status_code == 200
    assert argus.chamadas == [_ler(minha).id_ligacao]


# --------------------------------------------------------------------------- cliente do Argus
def _argus_http(monkeypatch, tmp_path, resposta):
    monkeypatch.setattr(settings, "argus_download_dir", str(tmp_path / "dl"))

    def handler(req: httpx.Request):
        assert json.loads(req.content)["idLigacao"] == 55
        return resposta

    monkeypatch.setattr(argus_client, "_client",
                        lambda: httpx.Client(base_url="https://argus.teste/apiargus", transport=httpx.MockTransport(handler)))


def test_download_grava_parcial_e_troca(monkeypatch, tmp_path):
    _argus_http(monkeypatch, tmp_path, httpx.Response(200, json={"codStatus": 1, "arquivoBase64": base64.b64encode(b"ID3ok").decode()}))
    out = argus_client.download_gravacao(7, 55)
    assert out.name == "c7_id55.mp3" and out.read_bytes() == b"ID3ok"
    assert [p.name for p in out.parent.iterdir()] == ["c7_id55.mp3"], "o .part some depois da troca"


@pytest.mark.parametrize("resposta,erro", [
    (httpx.Response(200, json={"codStatus": 0, "descStatus": "Gravação não encontrada"}), argus_client.GravacaoInexistente),
    (httpx.Response(200, json={"codStatus": 1}), argus_client.GravacaoInexistente),
    (httpx.Response(200, json={"codStatus": 0, "descStatus": "Token expirado"}), argus_client.ArgusError),
    (httpx.Response(500, text="erro interno"), argus_client.ArgusError),
])
def test_download_classifica_o_erro(monkeypatch, tmp_path, resposta, erro):
    _argus_http(monkeypatch, tmp_path, resposta)
    with pytest.raises(erro) as e:
        argus_client.download_gravacao(7, 55)
    esperado = "indisponivel" if erro is argus_client.GravacaoInexistente else "falhou"
    assert audio.classificar_erro(e.value)[0] == esperado
    assert not (tmp_path / "dl").exists() or not any((tmp_path / "dl").iterdir()), "nada pela metade no disco"
