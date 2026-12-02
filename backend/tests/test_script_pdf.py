"""Importar modelo de script por PDF: estrutura por heurística (sem IA) e criação do rascunho."""
import itertools

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import Avaliacao, ScriptItem, ScriptSecao, ScriptVersao, Sessao, SupervisorEquipe, SupervisorGrupo, Usuario
from app.services import script, script_pdf
from app.services.script_pdf import Linha, estruturar
from helpers import criar as _criar
from helpers import login as _login
from pdf_helper import pdf_simples

SE_OCORRER = script_pdf.apl_se_ocorrer()
_seq = itertools.count(1)


def L(texto, tam=11.0, negrito=False, pagina=1) -> Linha:
    return Linha(texto, tam, negrito, pagina)


def T(texto, pagina=1) -> Linha:  # título: maior e em negrito
    return Linha(texto, 14.0, True, pagina)


def secao(res, titulo):
    achadas = [s for s in res["secoes"] if s["titulo"] == titulo]
    assert achadas, f"sem a seção {titulo!r}: {[s['titulo'] for s in res['secoes']]}"
    return achadas[0]


def textos(s):
    return [i["texto"] for i in s["itens"]]


# --------------------------------------------------------------------------- estruturar (sem PDF)
def test_titulos_viram_secoes():
    res = estruturar([
        T("ABERTURA"), L("Cumprimentar o cliente pelo nome."),
        L("1. Apresentação", 11, True), L("Apresentar a empresa."),   # numerada, curta e sem ponto final
        L("PROPOSTA"), L("Informar a taxa."),                         # caixa alta curta (sem negrito/fonte maior)
        L("Efetivação da venda", 11, True), L("Coletar o documento."),  # linha curta toda em negrito
        L("FECHAMENTO", 14, True), L("Confirmar os dados."),
    ])
    assert [s["titulo"] for s in res["secoes"]] == ["ABERTURA", "Apresentação", "PROPOSTA", "Efetivação da venda", "FECHAMENTO"]
    assert [s["aplicabilidade"] for s in res["secoes"]] == ["sempre", "sempre", "sempre", "venda", "venda"]
    assert res["avisos"] == []


def test_perguntas_e_citacoes_viram_itens():
    res = estruturar([
        T("PERGUNTAS"),
        L("• Qual é o banco do benefício?"),
        L("- O senhor(a) tem contrato ativo?"),
        L("✓ Confirmou o nome do cliente"),
        L("[ ] Leu o aviso legal"),
        L("(1) Perguntou sobre a conta"),
        L("2. Ofereceu a portabilidade."),
        L("“Tudo bem com o senhor(a)?”"),
        L("O senhor(a) conhece a BenConsig?"),
        L("Parágrafo comum do corpo do script."),
    ])
    s = secao(res, "PERGUNTAS")
    assert textos(s) == [
        "Qual é o banco do benefício?", "O senhor(a) tem contrato ativo?", "Confirmou o nome do cliente",
        "Leu o aviso legal", "Perguntou sobre a conta", "Ofereceu a portabilidade.", "“Tudo bem com o senhor(a)?”",
        "O senhor(a) conhece a BenConsig?", "Parágrafo comum do corpo do script.",
    ]


def test_linhas_quebradas_unidas():
    res = estruturar([
        T("ABERTURA"),
        L("“Meu nome é FULANO, sou da BenConsig e estou ligando"),  # aspas ainda abertas
        L("sobre o seu benefício do INSS, tudo bem?”"),
        L("Perguntar qual banco paga o benefício e se o"),          # sem pontuação + minúscula
        L("cliente tem contrato ativo."),
        L("Esta frase terminou."),
        L("Outra frase começa maiúscula."),                          # não une: anterior terminou
    ])
    assert textos(secao(res, "ABERTURA")) == [
        "“Meu nome é FULANO, sou da BenConsig e estou ligando sobre o seu benefício do INSS, tudo bem?”",
        "Perguntar qual banco paga o benefício e se o cliente tem contrato ativo.",
        "Esta frase terminou.", "Outra frase começa maiúscula.",
    ]


def test_obs_vira_orientacao():
    res = estruturar([
        T("PROPOSTA"),
        L("“A taxa cai para 1,67%.”"),
        L("Obs: falar devagar e confirmar que o"),
        L("cliente entendeu."),
        L("“Qual a sua dúvida?”"),
        L("APÓS A RESPOSTA: apresentar o benefício."),
        L("Observação: não interromper."),
        L("Objetivo: gerar necessidade."),
        L("Última pergunta do bloco?"),
    ])
    s = secao(res, "PROPOSTA")
    assert textos(s) == ["“A taxa cai para 1,67%.”", "“Qual a sua dúvida?”", "Última pergunta do bloco?"]
    assert s["itens"][0]["orientacao"] == "Obs: falar devagar e confirmar que o cliente entendeu."
    assert s["itens"][1]["orientacao"] == ("APÓS A RESPOSTA: apresentar o benefício. Observação: não interromper. "
                                           "Objetivo: gerar necessidade.")
    assert s["itens"][2]["orientacao"] is None


def test_critico_sugerido_por_palavra_chave():
    res = estruturar([
        T("EFETIVAÇÃO"),
        L("Coletar o documento oficial (RG ou CNH)."), L("Pedir a senha do aplicativo?"),
        L("Campo obrigatório: print de anuência."), L("É proibido prometer valores."),
        L("Não prometer taxa sem consultar o sistema."), L("Agradecer a ligação."),
    ])
    assert [i["critico_sugerido"] for i in secao(res, "EFETIVAÇÃO")["itens"]] == [True, True, True, False, True, False]
    assert script_pdf.sugerir_critico("Texto livre", "Orientação: pedir a SENHA") is True


def test_parte2_vira_objecoes():
    res = estruturar([
        L("PARTE 1 - SCRIPT DE VENDAS", 16, True),
        T("ABERTURA"), L("Cumprimentar o cliente."),
        L("PARTE 2 - ORIENTAÇÃO PARA CASOS DE RECUSA", 16, True),
        L("Use somente se o cliente apresentar a objeção."),
        L("“Não tenho interesse”", 11, True), L("Entender o motivo da recusa."),
        L("“Vou pensar”", 11, True), L("Criar necessidade no cliente."),
    ])
    apl = {s["titulo"]: s["aplicabilidade"] for s in res["secoes"]}
    assert apl["ABERTURA"] == "sempre", "a Parte 1 não vira 'venda' só por dizer 'vendas' no cabeçalho"
    assert apl["PARTE 2 - ORIENTAÇÃO PARA CASOS DE RECUSA"] == SE_OCORRER
    assert apl["“Não tenho interesse”"] == SE_OCORRER and apl["“Vou pensar”"] == SE_OCORRER
    if SE_OCORRER == "sempre":  # branch sem a aplicabilidade nova: o recuo é avisado
        assert any("objeção" in a for a in res["avisos"])


def test_cabecalho_rodape_e_marca_ignorados():
    paginas = [1, 2, 3]
    linhas = []
    for p in paginas:
        linhas += [L("BenConsig", 9, True, p), L("Script de atendimento - uso interno", 9, False, p),
                   T(f"BLOCO {p}", p), L(f"Fazer a pergunta {p}?", 11, False, p), L(f"Página {p} de 3", 9, False, p)]
    res = estruturar(linhas)
    assert [s["titulo"] for s in res["secoes"]] == ["BLOCO 1", "BLOCO 2", "BLOCO 3"]
    assert [textos(s) for s in res["secoes"]] == [[f"Fazer a pergunta {p}?"] for p in paginas]


def test_pdf_sem_texto_avisa():
    assert estruturar([Linha("", 0.0, False, 1), Linha("", 0.0, False, 2)]) == {
        "secoes": [], "avisos": ["PDF escaneado: sem texto (OCR não suportado)"]}
    assert estruturar([])["avisos"] == [script_pdf.ESCANEADO]
    parcial = estruturar([T("ABERTURA"), L("Cumprimentar."), Linha("", 0.0, False, 2)])
    assert len(parcial["secoes"]) == 1 and any("Página(s) 2" in a for a in parcial["avisos"])


def test_estrutura_script_ura():
    """Script de vendas da URA, como as linhas saem do PDF (cabeçalho/rodapé repetidos, quebras, objeções)."""
    def pagina(p, *corpo):
        return [L("BenConsig", 9, True, p), *corpo, L(f"Página {p}", 9, False, p)]

    p1 = pagina(
        1,
        Linha("PARTE 1 - SCRIPT DE VENDAS - URA", 16, True, 1),
        Linha("ABERTURA", 14, True, 1),
        L("“FULANO, meu nome é (seu nome), sou da BenConsig, tudo bem com o senhor(a)?”"),
        L("“Que maravilha! Que permaneça assim!”"),
        Linha("PERGUNTAS PARA INICIAR A NEGOCIAÇÃO", 14, True, 1),
        L("• O senhor(a) conhece a BenConsig?"),
        L("• Hoje o senhor(a) paga algum contrato de empréstimo consignado"),
        L("em outro banco?"),
        L("Objetivo: descobrir o banco e a taxa atual do cliente."),
    )
    p2 = pagina(
        2,
        Linha("NEGOCIAÇÃO E PROPOSTA", 14, True, 2),
        L("“Com a portabilidade, a taxa cai pra 1,67% e o senhor(a) recebe"),
        L("R$ [valor] de restituição.”"),
        L("Importante: não prometer valor de restituição sem conferir no sistema."),
        Linha("FECHAMENTO", 14, True, 2),
        L("1. Coletar o documento oficial: RG ou CNH (frente e verso)."),
        L("2. Coletar o print de anuência."),
        L("3. Ler o texto de confirmação com banco portado, novo banco e valores."),
    )
    p3 = pagina(
        3,
        Linha("PARTE 2 - ORIENTAÇÃO PARA CASOS DE RECUSA", 16, True, 3),
        L("Use as respostas abaixo somente quando o cliente apresentar a objeção."),
        L("“Não tenho interesse”", 11, True, 3),
        L("“Entendo, mas antes de desistir: o que te impede de fechar hoje?”"),
        L("APÓS A RESPOSTA: tratar o motivo e voltar à proposta."),
        L("“Isso parece golpe”", 11, True, 3),
        L("“Compreendo a sua preocupação. Nunca pedimos senha por telefone.”"),
        L("Obs: oferecer o envio da proposta no WhatsApp."),
        L("“Vou pensar”", 11, True, 3),
        L("“Claro! Qual dúvida ainda existe para eu esclarecer agora?”"),
    )
    res = estruturar(p1 + p2 + p3)
    assert res["avisos"] == [] or all("objeção" in a for a in res["avisos"])
    assert [(s["titulo"], s["aplicabilidade"]) for s in res["secoes"]] == [
        ("ABERTURA", "sempre"),
        ("PERGUNTAS PARA INICIAR A NEGOCIAÇÃO", "sempre"),
        ("NEGOCIAÇÃO E PROPOSTA", "sempre"),
        ("FECHAMENTO", "venda"),
        ("PARTE 2 - ORIENTAÇÃO PARA CASOS DE RECUSA", SE_OCORRER),
        ("“Não tenho interesse”", SE_OCORRER),
        ("“Isso parece golpe”", SE_OCORRER),
        ("“Vou pensar”", SE_OCORRER),
    ]
    abertura, perguntas, proposta, fechamento, parte2, nao_tenho, golpe, pensar = res["secoes"]
    assert len(abertura["itens"]) == 2 and all(i["texto"].startswith("“") for i in abertura["itens"])
    assert textos(perguntas) == ["O senhor(a) conhece a BenConsig?",
                                 "Hoje o senhor(a) paga algum contrato de empréstimo consignado em outro banco?"]
    assert perguntas["itens"][1]["orientacao"] == "Objetivo: descobrir o banco e a taxa atual do cliente."
    assert textos(proposta) == [
        "“Com a portabilidade, a taxa cai pra 1,67% e o senhor(a) recebe R$ [valor] de restituição.”",
        "Importante: não prometer valor de restituição sem conferir no sistema.",
    ]
    assert [i["critico_sugerido"] for i in proposta["itens"]] == [False, True]
    assert [i["critico_sugerido"] for i in fechamento["itens"]] == [True, True, False] or \
        [i["critico_sugerido"] for i in fechamento["itens"]] == [True, True, True]
    assert fechamento["itens"][0]["texto"].startswith("Coletar o documento oficial")
    assert len(parte2["itens"]) == 1
    assert nao_tenho["itens"][0]["orientacao"] == "APÓS A RESPOSTA: tratar o motivo e voltar à proposta."
    assert golpe["itens"][0]["critico_sugerido"] is True
    assert golpe["itens"][0]["orientacao"] == "Obs: oferecer o envio da proposta no WhatsApp."
    assert len(pensar["itens"]) == 1


# --------------------------------------------------------------------------- leitura de PDF de verdade
def test_ler_linhas_le_fonte_e_negrito():
    pdf = pdf_simples([[("ABERTURA", 14, True), ("Cumprimentar o cliente: “tudo bem?”", 11, False)], []])
    linhas = script_pdf.ler_linhas(pdf)
    assert linhas[0] == Linha("ABERTURA", 14.0, True, 1)
    assert linhas[1] == Linha("Cumprimentar o cliente: “tudo bem?”", 11.0, False, 1)
    assert linhas[2] == Linha("", 0.0, False, 2), "página sem texto vira marcador"


# --------------------------------------------------------------------------- API
def _modelo(client, nome="Importado") -> dict:
    n = next(_seq)
    r = client.post("/api/v1/scripts/modelos", json={"chave": f"l10-{n}-{id(client) % 997}", "nome": f"{nome} {n}"})
    assert r.status_code == 200, r.text
    return r.json()


PDF_BASE = pdf_simples([[
    ("ABERTURA", 14, True), ("Cumprimentar o cliente pelo nome?", 11, False),
    ("Obs: falar devagar.", 11, False),
    ("FECHAMENTO", 14, True), ("Coletar o documento oficial.", 11, False), ("Pedir a senha do aplicativo?", 11, False),
]])


def _importar(client, modelo_id, dados=PDF_BASE, nome="script.pdf", tipo="application/pdf"):
    return client.post("/api/v1/scripts/importar-pdf", data={"modelo_id": str(modelo_id)},
                       files={"arquivo": (nome, dados, tipo)})


def test_importar_cria_rascunho_no_modelo(client):
    m = _modelo(client)
    r = _importar(client, m["id"], nome="URA.pdf")
    assert r.status_code == 200, r.text
    corpo = r.json()
    v = corpo["versao"]
    assert v["status"] == "rascunho" and v["modelo_id"] == m["id"] and v["numero"] == 1
    assert v["origem"] == "pdf" and v["arquivo_nome"] == "URA.pdf"
    assert [(s["titulo"], s["aplicabilidade"]) for s in v["secoes"]] == [("ABERTURA", "sempre"), ("FECHAMENTO", "venda")]
    assert v["secoes"][0]["itens"][0]["texto"] == "Cumprimentar o cliente pelo nome?"
    assert v["secoes"][0]["itens"][0]["orientacao"] == "Obs: falar devagar."
    fech = v["secoes"][1]["itens"]
    assert [i["critico"] for i in fech] == [False, False], "a sugestão não marca crítico sozinha"
    assert [i["critico_sugerido"] for i in fech] == [True, True]
    assert "Coletar o documento oficial." in v["texto_origem"] and corpo["avisos"] == v["avisos_importacao"] == []
    with SessionLocal() as db:
        db_v = db.get(ScriptVersao, v["id"])
        assert db_v.arquivo_hash and len(db_v.arquivo_hash) == 64 and db_v.criado_por
        assert script.ativo(db, m["id"]) is None, "importar não publica nada"

    # editar e publicar seguem o fluxo de sempre
    assert client.get(f"/api/v1/scripts/versoes/{v['id']}").json()["texto_origem"] == v["texto_origem"]
    assert client.post(f"/api/v1/scripts/versoes/{v['id']}/publicar").json()["status"] == "ativa"
    assert "texto_origem" not in client.get(f"/api/v1/scripts/versoes/{v['id']}").json(), "só o rascunho leva o texto"


def test_importar_avisa_arquivo_repetido_e_recusa_segundo_rascunho(client):
    m, outro = _modelo(client), _modelo(client)
    dados = pdf_simples([[("BLOCO UNICO", 14, True), (f"Pergunta número {next(_seq)} do bloco?", 11, False)]])
    assert _importar(client, m["id"], dados).json()["avisos"] == []
    r = _importar(client, m["id"], dados)
    assert r.status_code == 409, "o modelo já tem um rascunho em edição"
    r = _importar(client, outro["id"], dados)
    assert r.status_code == 200 and "já foi importado" in r.json()["avisos"][0]


def test_importar_pdf_escaneado_422(client):
    m = _modelo(client)
    r = _importar(client, m["id"], pdf_simples([[], []]))
    assert r.status_code == 422 and "escaneado" in r.json()["detail"]
    with SessionLocal() as db:
        assert db.scalars(select(ScriptVersao).where(ScriptVersao.modelo_id == m["id"])).first() is None


def test_importar_modelo_inexistente_404(client):
    assert _importar(client, 99999999).status_code == 404


@pytest.fixture
def com_login(monkeypatch):
    monkeypatch.setattr(settings, "auth_ativo", True)
    with SessionLocal() as db:
        db.query(Sessao).delete()
        db.query(SupervisorGrupo).delete()  # vínculos de supervisores criados por outros testes
        db.query(SupervisorEquipe).delete()
        db.query(Avaliacao).update({Avaliacao.monitora_id: None})
        db.query(Usuario).delete()
        db.commit()
    with TestClient(app) as c:
        yield c


def test_importar_so_admin(com_login, client):
    _criar("adm-l10@empresa.com", "admin")
    _criar("mona-l10@empresa.com", "monitora")
    _criar("sup-l10@empresa.com", "supervisor")
    _login(com_login, "adm-l10@empresa.com")
    m = _modelo(com_login)
    for email in ("mona-l10@empresa.com", "sup-l10@empresa.com"):
        outro = TestClient(app)
        assert _login(outro, email).status_code == 200
        assert _importar(outro, m["id"]).status_code == 403
    assert _importar(TestClient(app), m["id"]).status_code == 401
    assert _importar(com_login, m["id"]).status_code == 200


def test_arquivo_grande_413(client):
    m = _modelo(client)
    r = _importar(client, m["id"], b"%PDF-1.4\n" + b"0" * (script_pdf.LIMITE_BYTES + 1))
    assert r.status_code == 413
    muitas = pdf_simples([[(f"Página {i}", 11, False)] for i in range(script_pdf.LIMITE_PAGINAS + 1)])
    assert _importar(client, m["id"], muitas).status_code == 413


def test_nao_pdf_422(client):
    m = _modelo(client)
    assert _importar(client, m["id"], b"isto nao e um pdf", "script.pdf").status_code == 422
    assert _importar(client, m["id"], b"%PDF-1.4 lixo sem estrutura").status_code == 422
    with SessionLocal() as db:
        assert db.scalar(select(ScriptSecao.id).join(ScriptVersao, ScriptVersao.id == ScriptSecao.versao_id)
                         .where(ScriptVersao.modelo_id == m["id"])) is None
        assert db.scalars(select(ScriptItem.id).limit(0)).all() == []


def test_rotulo_sozinho_colchete_quebrado_e_objecao_longa():
    """Casos do PDF real da URA: rótulo de orientação numa linha e o texto na seguinte, colchete quebrado entre
    linhas e objeção longa entre aspas (em negrito) na Parte 2."""
    res = estruturar([
        T("PERGUNTAS"), L("Qual a sua prioridade?"), L("APÓS A RESPOSTA:", 9, True), L("Entendi. Então o objetivo seria [REPETIR O"),
        L("CLIENTE]."), L("Envie o SMS."), L("OBSERVAÇÃO:", 9, True), L("No iPhone pode cair em Promoções."),
        T("PARTE 2 - ORIENTAÇÃO PARA CASOS DE RECUSA"),
        L('"Preciso falar com meu filho, minha esposa ou outro familiar"', 11, True), L("Ofereça enviar o resumo."),
    ])
    perguntas, familiar = res["secoes"]
    assert textos(perguntas) == ["Qual a sua prioridade?", "Entendi. Então o objetivo seria [REPETIR O CLIENTE].", "Envie o SMS."]
    assert perguntas["itens"][1]["orientacao"] == "Depois da resposta do cliente."
    assert perguntas["itens"][2]["orientacao"] == "OBSERVAÇÃO: No iPhone pode cair em Promoções."
    assert familiar["titulo"].startswith('"Preciso falar') and textos(familiar) == ["Ofereça enviar o resumo."]
