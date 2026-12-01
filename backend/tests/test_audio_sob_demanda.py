"""Gravação sob demanda: baixa do Argus quando alguém ouve, avalia ou exporta; apaga 48 h depois do último acesso."""
import base64
import itertools
import json
import os
import threading
import time
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import worker
from app.api import calls as calls_api
from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import Avaliacao, AudioDownload, Call, agora
from app.services import analise_audio, argus_client, audio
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


# --------------------------------------------------------------------------- limpeza (48 h desde o último acesso)
def _envelhecer(cid: int, horas: float, arquivo_horas: float = 72) -> Path:
    """Último acesso há `horas` e arquivo escrito há `arquivo_horas` (a limpeza não mexe no que acabou de chegar)."""
    with SessionLocal() as db:
        c = db.get(Call, cid)
        c.audio_ultimo_acesso_em = agora() - timedelta(hours=horas)
        db.commit()
        p = Path(c.caminho_audio)
    t = time.time() - arquivo_horas * 3600
    os.utime(p, (t, t))
    return p


def _baixada(**kw) -> int:
    cid = _call(**kw)
    assert audio.baixar(cid, "ouvir") == "disponivel"
    return cid


def test_limpeza_conta_do_ultimo_acesso_e_a_analise_sobrevive(client, argus):
    velha, nova = _baixada(), _baixada()
    with SessionLocal() as db:
        db.get(Call, velha).analise_audio = {"versao": analise_audio.VERSAO, "sugestao": {"codigo": "conversa"}}
        db.commit()
    p_velha, p_nova = _envelhecer(velha, 49), _envelhecer(nova, 47)
    r = audio.limpar()
    assert r["apagadas"] == 1 and r["bytes"] == 1000
    assert not p_velha.exists() and p_nova.exists()
    c = _ler(velha)
    assert (c.audio_status, c.caminho_audio) == ("expirado", None) and c.audio_expirado_em
    d = client.get(f"/api/v1/calls/{velha}/audio/estado").json()
    assert d["estado"] == "expirado" and "48 h" in d["mensagem"] and d["expirado_em"]
    assert _ler(nova).audio_status == "disponivel"

    # expirada: ouvir baixa de novo do Argus, e a análise feita no primeiro download continua
    client.get(f"/api/v1/calls/{velha}/audio/estado", params={"preparar": "true"})
    assert _esperar(client, velha)["pronto"] and p_velha.exists()
    c = _ler(velha)
    assert c.analise_audio["sugestao"]["codigo"] == "conversa" and c.audio_expirado_em is None
    ev = client.get("/api/v1/saude").json()["eventos"]["limpeza_audio"]
    assert ev["ok"] and "sem uso" in ev["detalhe"]


def test_limpeza_nunca_apaga_o_acervo_local(argus, tmp_path, monkeypatch):
    acervo = tmp_path / "acervo"
    acervo.mkdir()
    local = acervo / "2025-01-01_100000_nr1_id1_11999990000_ANA.mp3"
    local.write_bytes(b"ID3")
    com_campanha = _call(caminho_audio=str(local), audio_status="disponivel")
    _envelhecer(com_campanha, 500)
    sem_campanha = _baixada()
    with SessionLocal() as db:
        db.get(Call, sem_campanha).id_campanha = None  # não haveria como baixar de novo
        db.commit()
    p_sem = _envelhecer(sem_campanha, 500)
    assert audio.limpar()["apagadas"] == 0 and local.exists() and p_sem.exists()

    # pastas sobrepostas: só sai o que tem nome de download do Argus
    monkeypatch.setattr(settings, "recordings_dir", settings.argus_download_dir)
    no_meio = Path(settings.argus_download_dir) / local.name
    no_meio.write_bytes(b"ID3")
    misturada = _call(caminho_audio=str(no_meio), audio_status="disponivel")
    _envelhecer(misturada, 500)
    baixada = _baixada()
    p_baixada = _envelhecer(baixada, 500)
    assert audio.limpar()["apagadas"] == 1 and no_meio.exists() and not p_baixada.exists()


def test_limpeza_pula_quem_esta_usando(argus, monkeypatch):
    avaliando, na_fila, recente, ouviu_agora = _baixada(), _baixada(), _baixada(), _baixada()
    for cid in (avaliando, na_fila, ouviu_agora):
        _envelhecer(cid, 60)
    p_recente = _envelhecer(recente, 60, arquivo_horas=0.05)  # escrito há 3 min
    with SessionLocal() as db:
        db.add(Avaliacao(call_id=avaliando, status="rascunho", trava_nome="Ana", trava_ate=agora() + timedelta(minutes=5)))
        db.commit()
    original = worker.na_fila

    def fila_falsa(cid):
        if cid == ouviu_agora:  # alguém dá play bem na hora: o UPDATE condicional da limpeza perde
            with SessionLocal() as db:
                db.get(Call, cid).audio_ultimo_acesso_em = agora()
                db.commit()
        return agora() if cid == na_fila else original(cid)

    monkeypatch.setattr(worker, "na_fila", fila_falsa)
    r = audio.limpar()
    assert r["apagadas"] == 0 and r["puladas"] == 4
    assert all(_ler(c).audio_status == "disponivel" for c in (avaliando, na_fila, recente, ouviu_agora))
    assert p_recente.exists()


def test_limpeza_de_orfaos_e_downloads_incompletos(argus, monkeypatch):
    pasta = Path(settings.argus_download_dir)

    def arquivo(nome, idade_s):
        p = pasta / nome
        p.write_bytes(b"x" * 10)
        os.utime(p, (time.time() - idade_s,) * 2)
        return p

    orfao, orfao_novo, outro = arquivo("c7_id1.mp3", 72 * 3600), arquivo("c7_id2.mp3", 60), arquivo("notas.txt", 72 * 3600)
    parcial, parcial_novo = arquivo("c7_id3.mp3.1-2.part", 7200), arquivo("c7_id4.mp3.1-2.part", 60)
    referenciado = _baixada()
    _envelhecer(referenciado, 1)  # arquivo velho, mas com acesso recente: não é órfão
    monkeypatch.setattr(settings, "recordings_dir", str(pasta))  # sobrepostas: órfãos ficam
    r = audio.limpar()
    assert r["orfaos"] == 0 and r["parciais"] == 1 and orfao.exists() and not parcial.exists()
    monkeypatch.setattr(settings, "recordings_dir", str(pasta.parent / "acervo"))
    r = audio.limpar()
    assert r["orfaos"] == 1 and not orfao.exists()
    assert orfao_novo.exists() and outro.exists() and parcial_novo.exists() and Path(_ler(referenciado).caminho_audio).exists()


def test_arquivo_preso_no_windows_sai_no_proximo_ciclo(argus, monkeypatch):
    cid = _baixada()
    p = _envelhecer(cid, 49)
    unlink = Path.unlink

    def preso(self, missing_ok=False):
        if self == p:
            raise PermissionError("arquivo aberto em outro processo")
        return unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", preso)
    r = audio.limpar()
    assert r["erros"] >= 1 and r["apagadas"] == 0 and p.exists() and _ler(cid).audio_status == "expirado"
    monkeypatch.setattr(Path, "unlink", unlink)
    assert audio.limpar()["orfaos"] == 1 and not p.exists()


# --------------------------------------------------------------------------- saúde
def test_saude_mostra_estados_tempos_e_quem_pediu(client, argus):
    futuro = agora() + timedelta(days=400)  # janela só com os downloads deste teste
    cid = _call()
    with SessionLocal() as db:
        for i in range(1, 21):
            db.add(AudioDownload(call_id=cid, iniciado_em=futuro - timedelta(hours=i), segundos=float(i), ok=True,
                                 resultado="disponivel", motivo="ouvir", usuario_nome="Ana Monitora", bytes=100))
        db.add(AudioDownload(call_id=cid, iniciado_em=futuro - timedelta(minutes=5), segundos=3.0, ok=False,
                             resultado="falhou", motivo="zip", usuario_nome="Bia Supervisora", erro="timeout"))
        db.commit()
        d = audio.resumo(db, futuro)["downloads"]
    assert (d["n_7d"], d["p50_s"], d["p95_s"], d["max_s"]) == (20, 10, 19, 20)
    assert d["falhas_24h"] == 1 and d["tentativas_2h"] == 3 and d["falhas_2h"] == 1 and d["ultimo_erro"] == "timeout"
    u = d["ultimos"][0]
    assert (u["usuario"], u["motivo"], u["resultado"], u["call_id"]) == ("Bia Supervisora", "zip", "falhou", cid)

    _baixada()
    s = client.get("/api/v1/saude").json()
    assert set(s["audio"]["por_estado"]) == set(audio.ESTADOS) and s["audio"]["por_estado"]["disponivel"] >= 1
    assert s["audio"]["no_disco"]["arquivos"] >= 1 and s["audio"]["retencao_horas"] == settings.audio_retencao_horas
    assert s["eventos"]["argus_download"]["ok"]


def test_alertas_de_download(monkeypatch):
    from app.api import saude

    monkeypatch.setattr(settings, "alerta_download_p95_s", 60)
    agora_ = agora()
    falhando = saude._alertas({}, {}, 0, agora_, 0, {"tentativas_2h": 4, "falhas_2h": 3, "ultimo_erro": "Token inválido"})
    (a,) = [x for x in falhando if x["titulo"] == "Downloads do Argus falhando"]
    assert a["nivel"] == "critico" and "Token inválido" in a["mensagem"]
    assert not saude._alertas({}, {}, 0, agora_, 0, {"tentativas_2h": 4, "falhas_2h": 1}), "uma falha isolada não alerta"
    lento = saude._alertas({}, {}, 0, agora_, 0, {"p95_24h_s": 95.0, "n_ok_24h": 12})
    assert [(x["titulo"], x["nivel"]) for x in lento] == [("Download lento", "atencao")]
    assert not saude._alertas({}, {}, 0, agora_, 0, {"p95_24h_s": 95.0, "n_ok_24h": 2}), "amostra pequena"
    # download que falha não vira "integração crítica"; nem a ligação antiga com erro
    ev = {"argus_download": {"ok": False, "detalhe": "Ligação #1: timeout"}}
    assert not saude._alertas(ev, {"erro": 5}, 0, agora_, 0, {})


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
