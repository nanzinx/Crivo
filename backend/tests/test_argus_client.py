"""Cliente do Argus: mensagem de erro com o motivo do Argus e variações dos relatórios de ponto."""
import json
from datetime import datetime

import httpx
import pytest

from app.services import argus_client, argus_operacao

INI, FIM = datetime(2026, 11, 29), datetime(2026, 11, 29, 23, 59, 59)


def _argus(monkeypatch, responder):
    pedidos = []

    def handler(req: httpx.Request):
        body = json.loads(req.content) if req.content else dict(req.url.params)
        pedidos.append((req.method, req.url.path, body))
        return responder(req.method, req.url.path, body)

    monkeypatch.setattr(argus_client, "_client",
                        lambda: httpx.Client(base_url="https://argus.teste/apiargus", transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(argus_client, "campaign_ids", lambda: [12, 15])
    return pedidos


def test_sem_campanha_recusado_tenta_por_campanha(monkeypatch):
    def responder(metodo, caminho, body):
        if "idCampanha" not in body:
            return httpx.Response(400, json={"codStatus": 0, "descStatus": "Campanha obrigatória"})
        return httpx.Response(200, json={"codStatus": 1, "endOfTable": True, "pausasDetalhadas": [
            {"operador": "ANA", "descricaoPausa": "Banheiro", "inicio": "2026-11-29 10:00:00",
             "fim": "2026-11-29 10:05:00", "tempo": "00:05:00", "campanha": body["idCampanha"]}]})

    pedidos = _argus(monkeypatch, responder)
    itens = list(argus_client.pausas_detalhadas(INI, FIM))
    assert [p[2].get("idCampanha") for p in pedidos] == [None, 12, 15]
    assert len(itens) == 2, "uma por campanha"
    tabela = argus_operacao.tabela_pausas(itens)
    assert len(tabela) == 2, "a mesma pausa vinda das duas campanhas conta uma vez"


def test_post_recusado_tenta_get(monkeypatch):
    def responder(metodo, caminho, body):
        if metodo == "POST":
            return httpx.Response(405, text="Method Not Allowed")
        return httpx.Response(200, json={"codStatus": 1, "endOfTable": True, "entradasSaidas": [{"operador": "BIA"}]})

    pedidos = _argus(monkeypatch, responder)
    assert list(argus_client.entradas_saidas(INI, FIM)) == [{"operador": "BIA"}] * 2
    assert pedidos[-1][0] == "GET" and pedidos[-1][2]["periodoInicial"] == "2026-11-29 00:00:00"


def test_tudo_recusado_mostra_o_motivo_do_argus(monkeypatch):
    _argus(monkeypatch, lambda m, c, b: httpx.Response(400, json={"codStatus": 0, "descStatus": "Período inválido"}))
    with pytest.raises(argus_client.ArgusError, match="Período inválido"):
        list(argus_client.entradas_saidas(INI, FIM))


def test_token_invalido_nao_fica_tentando(monkeypatch):
    pedidos = _argus(monkeypatch, lambda m, c, b: httpx.Response(403, json={"descStatus": "Token inválido"}))
    with pytest.raises(argus_client.ArgusError, match="403.*Token inválido"):
        list(argus_client.entradas_saidas(INI, FIM))
    assert len(pedidos) == 1


def test_formato_da_data_que_o_argus_aceita(monkeypatch):
    argus_client._formato_ok.clear()

    def responder(metodo, caminho, body):
        if "idCampanha" not in body:
            return httpx.Response(400, json={"codStatus": 0, "descStatus": "Parametro(s) inválido(s)."})
        if "/" not in str(body.get("periodoInicial")):  # como no Argus real: só aceita dd/mm/aaaa
            return httpx.Response(400, json={"codStatus": 0, "descStatus": 'Formato do parâmetro "PeriodoInicial" inválido.'})
        return httpx.Response(200, json={"codStatus": 1, "endOfTable": True, "entradasSaidas": [{"operador": "CAIO"}]})

    pedidos = _argus(monkeypatch, responder)
    assert list(argus_client.entradas_saidas(INI, FIM)) == [{"operador": "CAIO"}] * 2
    aceito = [b for _, _, b in pedidos if "/" in str(b.get("periodoInicial"))][0]
    assert aceito["periodoInicial"] == "29/11/2026 00:00:00" and aceito["periodoFinal"] == "29/11/2026 23:59:59"
    assert argus_client._formato_ok["/report/entradasaida"] == "%d/%m/%Y %H:%M:%S", "lembra o formato aceito"
    n = len(pedidos)
    list(argus_client.entradas_saidas(INI, FIM))
    assert all("/" in str(b.get("periodoInicial")) for _, _, b in pedidos[n + 1:]), "na próxima vez já usa o certo"


def test_ligacoes_tambem_acham_o_formato(monkeypatch):
    argus_client._formato_ok.clear()

    def responder(metodo, caminho, body):
        if "T" not in str(body.get("periodoInicial")):
            return httpx.Response(400, json={"descStatus": 'Formato do parâmetro "PeriodoInicial" inválido.'})
        return httpx.Response(200, json={"codStatus": 1, "endOfTable": True, "ligacoesDetalhadas": [{"idLigacao": 1}]})

    _argus(monkeypatch, responder)
    assert list(argus_client.ligacoes_detalhadas(12, INI, FIM)) == [{"idLigacao": 1}]
    assert argus_client._formato_ok["/report/ligacoesdetalhadas"] == "%Y-%m-%dT%H:%M:%S"


def test_sem_campaign_ids_usa_as_campanhas_ativas_da_conta(monkeypatch):
    """Sem ARGUS_CAMPAIGN_IDS o polling não pode ficar desligado: usa as campanhas ativas listadas pela API."""
    monkeypatch.setattr(argus_client.settings, "argus_campaign_ids", "")
    monkeypatch.setattr(argus_client.settings, "argus_token", "x")
    monkeypatch.setattr(argus_client, "_campanhas_api", (0.0, []))
    monkeypatch.setattr(argus_client, "listar_campanhas", lambda: [{"idCampanha": 3, "ativo": True}, {"idCampanha": 9, "ativo": False}])
    assert argus_client.campanhas_para_sincronizar() == [3]
    monkeypatch.setattr(argus_client.settings, "argus_campaign_ids", "12,15")
    assert argus_client.campanhas_para_sincronizar() == [12, 15], "as configuradas valem primeiro"
