"""Migração 002: gravações passam a ser baixadas sob demanda (idempotente, sem perder dados)."""
import os
import tempfile
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from app.database import init_db, migrar_dados
from app.models import Call

ESQUEMA = "migracao_002_teste"


@pytest.fixture
def banco_001(tmp_path):
    """Banco no estado da migração 001: colunas de áudio vazias, sem o índice novo e sem a 002 registrada."""
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        with create_engine(url).begin() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {ESQUEMA} CASCADE"))
            conn.execute(text(f"CREATE SCHEMA {ESQUEMA}"))
        eng = create_engine(url, connect_args={"options": f"-csearch_path={ESQUEMA}"})
    else:
        eng = create_engine(f"sqlite:///{os.path.join(tempfile.mkdtemp(), 'v001.db')}")
    init_db(eng)
    with eng.begin() as conn:
        conn.execute(text("DROP INDEX IF EXISTS ix_calls_audio_status"))
        conn.execute(text("DELETE FROM schema_migracoes WHERE nome = '002_audio_sob_demanda'"))
    yield eng
    eng.dispose()
    if url:
        with create_engine(url).begin() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {ESQUEMA} CASCADE"))


def test_migracao_002(banco_001, tmp_path):
    no_disco = tmp_path / "c7_id1.mp3"
    no_disco.write_bytes(b"ID3")
    falhou_com_arquivo = tmp_path / "c7_id7.mp3"
    falhou_com_arquivo.write_bytes(b"ID3")
    sumido = str(tmp_path / "sumiu.mp3")
    argus = dict(origem="argus", id_campanha=7)
    linhas = {
        1: dict(argus, status="avaliada", caminho_audio=str(no_disco)),
        2: dict(argus, status="pendente_avaliacao", caminho_audio=sumido),
        3: dict(origem="local", status="pendente_avaliacao", caminho_audio="/acervo/fora/do/ar.mp3"),
        4: dict(argus, status="erro", erro="download: timeout"),
        5: dict(argus, status="pendente"),
        6: dict(origem="csv", status="pendente"),
        7: dict(argus, status="erro", erro="download: 500", caminho_audio=str(falhou_com_arquivo)),
        8: dict(argus, status="avaliada"),
        9: dict(argus, status="erro", erro="algo que não é download"),
    }
    with Session(banco_001) as db:
        for i, kw in linhas.items():
            db.add(Call(id=i, id_ligacao=800000 + i, data_ligacao=datetime(2026, 11, 1, 10), **kw))
        db.commit()

    antes = datetime.now()
    assert migrar_dados(banco_001) == ["002_audio_sob_demanda"]
    with Session(banco_001) as db:
        c = {i: db.get(Call, i) for i in linhas}
        assert (c[1].status, c[1].audio_status, c[1].caminho_audio) == ("avaliada", "disponivel", str(no_disco))
        assert c[1].audio_ultimo_acesso_em >= antes - timedelta(seconds=1), "48 h de carência a partir de agora"
        assert (c[2].audio_status, c[2].caminho_audio) == ("nao_baixado", None), "sumiu, mas o Argus tem"
        assert (c[3].audio_status, c[3].caminho_audio) == ("indisponivel", "/acervo/fora/do/ar.mp3"), "o caminho fica"
        assert (c[4].status, c[4].audio_status, c[4].erro) == ("pendente_avaliacao", "falhou", None)
        assert c[4].audio_erro == "download: timeout" and c[4].audio_erro_em is not None
        assert (c[5].status, c[5].audio_status) == ("pendente_avaliacao", "nao_baixado"), "a fila recebe sem áudio"
        assert (c[6].status, c[6].audio_status) == ("pendente", None), "sem gravação conhecida"
        assert (c[7].status, c[7].audio_status) == ("pendente_avaliacao", "disponivel"), "o arquivo antigo continua"
        assert (c[8].status, c[8].audio_status) == ("avaliada", "nao_baixado")
        assert c[9].status == "erro" and c[9].audio_status == "nao_baixado", "só o erro de download muda"
    assert "ix_calls_audio_status" in {i["name"] for i in inspect(banco_001).get_indexes("calls")}

    # idempotente: rodar de novo não faz nada
    assert migrar_dados(banco_001) == []
    init_db(banco_001)
    with banco_001.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM schema_migracoes WHERE nome = '002_audio_sob_demanda'")).scalar() == 1
