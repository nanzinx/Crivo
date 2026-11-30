"""Pasta vigiada do relatório da discadora."""
import os
import time

from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models import Call
from app.services import local_ingestor

CSV = ("Arquivo;Cód. Ligação;Tronco;Grupo Origem;Usuário;Tabulação;Tempo de Reação;Telefone;Sinalização SIP;"
       "Tipo Ligação;Cliente\n"
       "pasta430001.mp3;430001;TRONCO X;;Operador Teste;CLIENTE NÃO TEM INTERESSE;Reagiu em 3 segundos;"
       "(11) 90000-0000;Atendimento: BYE recebido.;ATIVO;CLIENTE TESTE\n")


def _antigo(p, segundos=120):
    t = time.time() - segundos
    os.utime(p, (t, t))


def test_pasta_importa_ignora_recente_e_nao_reprocessa(tmp_path, monkeypatch):
    pasta = tmp_path / "discadora"
    monkeypatch.setattr(settings, "discadora_csv_dir", str(pasta))
    pasta.mkdir()
    ok, recente, ruim = pasta / "ok.CSV", pasta / "recente.csv", pasta / "ruim.csv"
    ok.write_text(CSV, encoding="utf-8")
    recente.write_text(CSV, encoding="utf-8")
    ruim.write_text("a;b;c\n1;2;3\n", encoding="utf-8")
    _antigo(ok)
    _antigo(ruim)

    with SessionLocal() as db:
        db.add(Call(id_ligacao=430001, nome_arquivo="pasta430001.mp3", status="pendente"))
        db.commit()
        r = local_ingestor.importar_pasta_discadora(db)
        assert (r["arquivos"], r["importados"], r["erros"]) == (2, 1, 1)
        c = db.scalars(select(Call).where(Call.id_ligacao == 430001)).one()
        assert c.desligado_por == "CLIENTE"

    assert not ok.exists() and recente.exists() and not ruim.exists()
    assert len(list((pasta / "importados").glob("*_ok.CSV"))) == 1
    assert len(list((pasta / "com_erro").glob("*_ruim.csv"))) == 1

    with SessionLocal() as db:
        r2 = local_ingestor.importar_pasta_discadora(db)
    assert r2["arquivos"] == 0 and r2["importados"] == 0 and r2["erros"] == 0
