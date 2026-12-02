"""Tabulação do operador vinda do Argus: nomes de campo diferentes e o relatório de tabulações como complemento."""
from sqlalchemy import select

from app.database import SessionLocal
from app.models import Call
from app.api.webhooks import achar_tabulacao
from app.services import argus_client, sincronizador


def test_reconhece_a_tabulacao_por_varios_nomes():
    assert achar_tabulacao({"tabulacaoDesc": "SEM INTERESSE"}) == "SEM INTERESSE"
    assert achar_tabulacao({"tabulado": "MUDA"}) == "MUDA"
    assert achar_tabulacao({"Tabulacao": "NÃO É O CLIENTE"}) == "NÃO É O CLIENTE"
    assert achar_tabulacao({"descricaoTabulacaoOperador": "RETORNO"}) == "RETORNO", "nome desconhecido com 'tabula'"
    assert achar_tabulacao({"idTabulacao": "123", "dataTabulacao": "2026-11-30 10:00"}) is None, "id e data não são a descrição"


def _sync(monkeypatch, ligacoes, tabulacoes):
    monkeypatch.setattr(argus_client, "campaign_ids", lambda: [12])
    monkeypatch.setattr(argus_client, "ligacoes_detalhadas", lambda camp, a, b, m=None: iter(ligacoes))
    monkeypatch.setattr(argus_client, "tabulacoes_detalhadas", lambda camp, a, b, m=None: iter(tabulacoes))
    return sincronizador.sincronizar(ultimos_minutos=15)  # não baixa gravação: nada a simular


def test_relatorio_com_outro_nome_de_campo(monkeypatch):
    r = _sync(monkeypatch, [{"idLigacao": 996001, "nomeUsuario": "OP TAB", "tabulacao": "CLIENTE NÃO TEM INTERESSE",
                             "grupoOrigem": "EQUIPE TAB"}], [])
    assert r["ok"] and r["sem_tabulacao"] == 0
    with SessionLocal() as db:
        c = db.scalars(select(Call).where(Call.id_ligacao == 996001)).one()
        assert c.tabulacao_operador == "CLIENTE NÃO TEM INTERESSE" and c.grupo_origem == "EQUIPE TAB"


def test_sem_tabulacao_completa_pelo_relatorio_de_tabulacoes_e_avisa(client, monkeypatch):
    ligs = [{"idLigacao": 996011, "nrLead": 777, "nomeUsuario": "OP TAB 2", "campoX": 1},
            {"idLigacao": 996012, "nrLead": 778, "nomeUsuario": "OP TAB 2", "campoX": 2},
            {"idLigacao": 996013, "nrLead": 779, "nomeUsuario": "OP TAB 2", "campoX": 3}]
    tabs = [{"idLigacao": 996011, "nrLead": 777, "tabulacaoDesc": "EM NEGOCIAÇÃO", "idTabulacao": 5},
            {"nrLead": 778, "tabulacaoDesc": "PRIMEIRA"}, {"nrLead": 778, "tabulacaoDesc": "LIGAÇÃO MUDA / CAIXA POSTAL"}]
    r = _sync(monkeypatch, ligs, tabs)
    assert r["sem_tabulacao"] == 3 and r["tabulacoes_completadas"] == 2
    with SessionLocal() as db:
        t = {c.id_ligacao: c for c in db.scalars(select(Call).where(Call.id_ligacao.in_([996011, 996012, 996013])))}
        assert t[996011].tabulacao_operador == "EM NEGOCIAÇÃO" and t[996011].id_tabulacao_argus == 5, "pela ligação"
        assert t[996012].tabulacao_operador == "LIGAÇÃO MUDA / CAIXA POSTAL", "pelo lead: a mais recente"
        assert t[996013].tabulacao_operador is None
        assert t[996011].tabulacao_normalizada is not None, "entrou no modelo de tabulação"
    ev = client.get("/api/v1/saude").json()["eventos"]["argus_sync"]
    assert "sem tabulação" in ev["detalhe"] and "campoX" in ev["detalhe"], "a Saúde mostra os campos recebidos"


def test_quem_desligou_vem_do_argus(monkeypatch):
    from app.api.webhooks import achar_desligamento

    assert achar_desligamento({"sinalizacaoSip": "Atendimento: BYE recebido."})[0] == "CLIENTE"
    assert achar_desligamento({"desligadoPor": "OPERADOR"})[0] == "OPERADOR"
    assert achar_desligamento({"motivoFinalizacao": "CANCEL / timeout"}) == ("OUTRO", "CANCEL / timeout")
    assert achar_desligamento({"tabulacaoDesc": "X"}) == (None, None)
    _sync(monkeypatch, [{"idLigacao": 996021, "nomeUsuario": "OP DESL", "tabulacao": "SEM INTERESSE",
                         "descDesligamento": "BYE enviado"}], [])
    with SessionLocal() as db:
        c = db.scalars(select(Call).where(Call.id_ligacao == 996021)).one()
        assert c.desligado_por == "OPERADOR" and c.desligamento_detalhe == "BYE enviado"


def test_campos_do_relatorio_real_de_ligacoes(monkeypatch):
    """Nomes de campo vistos no diagnóstico do Argus da BenConsig."""
    _sync(monkeypatch, [{"idLigacao": 996031, "usuarioOperador": "OP REAL", "tabulacao": "NÃO É O CLIENTE",
                         "categoriaTabulacao": "INSUCESSO", "grupoOrigem": "ROBSON - COMERCIAL",
                         "troncoDesc": "4NET - BENCONSIG", "tempoSegundos": 54, "tempoSegundosReacaoOperador": 3,
                         "tipoLigacao": "Preditivo", "dataHoraLigacao": "2026-11-30 10:20:00"}], [])
    with SessionLocal() as db:
        c = db.scalars(select(Call).where(Call.id_ligacao == 996031)).one()
        assert (c.tabulacao_operador, c.grupo_origem, c.tronco) == ("NÃO É O CLIENTE", "ROBSON - COMERCIAL", "4NET - BENCONSIG")
        assert (c.status, c.audio_status, c.caminho_audio) == ("pendente_avaliacao", "nao_baixado", None)
        assert (c.tempo_reacao_operador, c.tipo_discagem, c.duracao_segundos) == (3, "PREDITIVO", 54)
    assert achar_tabulacao({"tabulacao": "", "categoriaTabulacao": "INSUCESSO"}) is None, "categoria não é a tabulação"
