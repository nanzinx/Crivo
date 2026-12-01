"""Análise local do áudio (sem IA): fala por lado, linha aberta, bip de caixa postal e a sugestão para a monitora."""
import wave
from datetime import datetime

import numpy as np
import pytest

from app.config import settings
from app.database import SessionLocal
from app.models import Call
from app.services import analise_audio, argus_client, audio, pipeline

TAXA = 8000
rng = np.random.default_rng(7)


def fala(seg: float, db: float = -18) -> np.ndarray:
    """"Voz": ruído com envelope de sílabas (energia irregular, nada de tom puro)."""
    n = int(seg * TAXA)
    env = (np.sin(np.linspace(0, seg * 2 * np.pi * 3, n)) > -0.2).astype(float)
    return rng.normal(0, 1, n) * env * 32768 * 10 ** (db / 20)


def ruido_linha(seg: float, db: float = -55) -> np.ndarray:
    return rng.normal(0, 1, int(seg * TAXA)) * 32768 * 10 ** (db / 20)


def silencio(seg: float) -> np.ndarray:
    return np.zeros(int(seg * TAXA))


def tom(seg: float, hz: float, db: float = -12) -> np.ndarray:
    t = np.arange(int(seg * TAXA)) / TAXA
    return np.sin(2 * np.pi * hz * t) * 32768 * 10 ** (db / 20) * np.sqrt(2)


def wav(path, esq: np.ndarray, dir: np.ndarray | None = None) -> str:
    canais = [esq] if dir is None else [esq, dir]
    n = max(len(c) for c in canais)
    canais = [np.pad(c, (0, n - len(c))) for c in canais]
    dados = np.clip(np.stack(canais, axis=1), -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(len(canais))
        w.setsampwidth(2)
        w.setframerate(TAXA)
        w.writeframes(dados.tobytes())
    return str(path)


def cat(*partes):
    return np.concatenate(partes)


@pytest.fixture(autouse=True)
def operador_na_esquerda(monkeypatch):
    monkeypatch.setattr(settings, "argus_canal_operador", 0)


def test_conversa(tmp_path):
    op = cat(fala(3), silencio(3), fala(3), silencio(3))
    cli = cat(ruido_linha(3), fala(3), ruido_linha(3), fala(3))
    r = analise_audio.analisar(wav(tmp_path / "c.wav", op, cli))
    assert r["separado"] and r["sugestao"]["codigo"] == "conversa"
    assert 3 <= r["cliente"]["fala_s"] <= 7 and 3 <= r["operador"]["fala_s"] <= 7
    assert len(r["operador"]["onda"]) == analise_audio.PICOS and max(r["cliente"]["onda"]) == 100


def test_cliente_na_linha_mas_calado(tmp_path):
    r = analise_audio.analisar(wav(tmp_path / "c.wav", cat(fala(4), silencio(2), fala(4)), ruido_linha(10)))
    assert r["sugestao"]["codigo"] == "cliente_calado" and r["sugestao"]["categoria"] == "LIGACAO_MUDA"
    assert r["cliente"]["linha_aberta"] is True and r["cliente"]["fala_s"] < 1


def test_aviso_quando_a_tabulacao_contradiz_o_audio(tmp_path):
    calado = analise_audio.analisar(wav(tmp_path / "a.wav", cat(fala(4), silencio(2), fala(4)), ruido_linha(10)))
    assert "cliente não falou" in analise_audio.alerta_tabulacao(calado, "EM_NEGOCIACAO")
    assert analise_audio.alerta_tabulacao(calado, "MUDA_OU_CAIXA") is None, "tabulou muda e o cliente não falou: coerente"
    assert analise_audio.alerta_tabulacao(calado, "NAO_TABULADO") is None


def test_sem_som_do_lado_do_cliente(tmp_path):
    r = analise_audio.analisar(wav(tmp_path / "c.wav", cat(fala(4), silencio(2), fala(4)), silencio(10)))
    assert r["sugestao"]["codigo"] == "cliente_sem_som" and r["cliente"]["linha_aberta"] is False


def test_caixa_postal_com_bip(tmp_path):
    cli = cat(ruido_linha(1), fala(5, -22), silencio(0.3), tom(0.6, 1000), ruido_linha(3))
    r = analise_audio.analisar(wav(tmp_path / "c.wav", silencio(len(cli) / TAXA), cli))
    assert r["sugestao"]["codigo"] == "caixa_postal" and r["sugestao"]["categoria"] == "CAIXA_POSTAL"
    assert r["cliente"]["bips_s"] and 6.0 <= r["cliente"]["bips_s"][0] <= 6.5


def test_tom_de_chamada_nao_e_bip(tmp_path):
    cli = cat(tom(1.0, 425), silencio(4), tom(1.0, 425), silencio(4))  # tom de chamada brasileiro
    r = analise_audio.analisar(wav(tmp_path / "c.wav", silencio(10), cli))
    assert r["cliente"]["bips_s"] == []


def test_muda_total(tmp_path):
    r = analise_audio.analisar(wav(tmp_path / "c.wav", silencio(8), silencio(8)))
    assert r["sugestao"]["codigo"] == "muda_total"


def test_mono_nao_separa_os_lados(tmp_path):
    r = analise_audio.analisar(wav(tmp_path / "m.wav", cat(fala(3), silencio(2), fala(3))))
    assert r["separado"] is False and r["sugestao"]["codigo"] == "mono" and r["ambos"]["fala_s"] > 3
    vazio = analise_audio.analisar(wav(tmp_path / "v.wav", silencio(6)))
    assert vazio["sugestao"]["codigo"] == "sem_fala"


def test_canal_do_operador_configuravel(tmp_path, monkeypatch):
    path = wav(tmp_path / "c.wav", ruido_linha(10), cat(fala(4), silencio(2), fala(4)))
    assert analise_audio.analisar(path)["sugestao"]["codigo"] == "so_cliente"
    monkeypatch.setattr(settings, "argus_canal_operador", 1)  # operador está à direita
    assert analise_audio.analisar(path)["sugestao"]["codigo"] == "cliente_calado"


def test_gravacao_baixada_ja_vem_analisada_e_avisa_a_tabulacao(client, tmp_path, monkeypatch):
    path = wav(tmp_path / "c.wav", cat(fala(3), silencio(3), fala(3)), cat(ruido_linha(3), fala(4), ruido_linha(2)))
    monkeypatch.setattr(argus_client, "download_gravacao", lambda camp, lig: path)
    with SessionLocal() as db:
        c = Call(id_ligacao=999501, id_campanha=7, status="pendente_avaliacao", origem="argus",
                 tabulacao_operador="LIGAÇÃO MUDA / CAIXA POSTAL", data_ligacao=datetime(2026, 10, 1, 10))
        db.add(c)
        db.flush()
        pipeline.atualizar_divergencia(db, c)
        db.commit()
        cid = c.id
    assert audio.baixar(cid, "ouvir") == "disponivel"
    with SessionLocal() as db:
        assert db.get(Call, cid).analise_audio["sugestao"]["codigo"] == "conversa", "analisa no primeiro download"
    d = client.get(f"/api/v1/calls/{cid}").json()
    assert d["analise_audio"]["separado"] is True
    assert "tabulou muda/caixa postal, mas o cliente falou" in (d["alerta_audio"] or "")
    r = client.post(f"/api/v1/calls/{cid}/analise-audio", params={"refazer": "true"})
    assert r.status_code == 200 and r.json()["analise_audio"]["versao"] == analise_audio.VERSAO


def test_audio_corrompido_nao_quebra(client, tmp_path):
    ruim = tmp_path / "ruim.mp3"
    ruim.write_bytes(b"isto nao e audio")
    with SessionLocal() as db:
        c = Call(id_ligacao=999502, status="pendente", origem="local", caminho_audio=str(ruim))
        db.add(c)
        db.flush()
        r = analise_audio.analisar_ligacao(db, c)
        assert "erro" in r


def test_inicio_da_fala_ignora_o_ruido_de_linha(tmp_path):
    cli = cat(ruido_linha(4), fala(4, -24), ruido_linha(4))  # a "voz" sintética tem zeros digitais entre sílabas
    r = analise_audio.analisar(wav(tmp_path / "c.wav", cat(fala(3), silencio(9)), cli))
    assert 3.8 <= r["cliente"]["primeira_fala_s"] <= 4.3 and r["cliente"]["ruido_db"] > -60
