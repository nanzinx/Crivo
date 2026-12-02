"""Scripts versionados por modelo: seed (transcrição do PDF), leitura, edição de rascunho e publicação.

Há vários modelos de script (ex.: vendas, URA); cada um tem suas versões, numeradas à parte, e só uma versão
ativa. A ligação usa o modelo da regra que casar com ela (campanha > grupo > tipo de discagem) ou o `padrao`.
A avaliação guarda a versão do script com que foi feita: editar o script cria uma versão nova e não
muda avaliações antigas. Versão já usada em avaliação não pode ser editada.
"""
import json
import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Avaliacao, Call, ScriptItem, ScriptModelo, ScriptRegra, ScriptSecao, ScriptVersao, agora
from .script_pdf import sugerir_critico

APLICABILIDADES = {"sempre": "Sempre", "venda": "Só se houve venda", "recusa": "Só se houve recusa",
                   "se_ocorrer": "Só se a objeção ocorreu"}
PADRAO = "padrao"
URA = "ura"
URA_NOME = "Script de Vendas URA"
PADRAO_NOME = "Script de vendas"
# campo da regra -> rótulo; a ordem é a precedência (campanha vence grupo, que vence tipo de discagem)
CAMPOS_REGRA = {"campanha": "Campanha", "grupo": "Grupo", "tipo_discagem": "Tipo de discagem"}
CHAVE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,39}$")


class RegraConflito(Exception):
    """A regra (campo, valor) já aponta para outro modelo (vira HTTP 409)."""

# Transcrição do PDF "2 SCRIPT PARA LEITURA DURANTE" (BenConsig). Os campos entre colchetes são variáveis.
# (texto, orientacao, critico)
SEED: list[dict] = [
    {"titulo": "Abertura", "aplicabilidade": "sempre", "itens": [
        ("“FULANO (nome do cliente), meu nome é (seu nome), sou da BenConsig, tudo bem com o senhor(a)?”", None, False),
        ("“Que maravilha! Que permaneça assim!”", None, False),
    ]},
    {"titulo": "Apresentação da empresa", "aplicabilidade": "sempre", "itens": [
        ("“O senhor(a) conhece a BenConsig?”", None, False),
        ("“Nós somos a maior financeira no ramo de crédito consignado do país, e é por isso que estou te ligando.”", None, False),
        ("“Mas pode ficar tranquilo(a), eu não vim falar sobre empréstimo hoje.”", None, False),
    ]},
    {"titulo": "Contexto do benefício", "aplicabilidade": "sempre", "itens": [
        ("“Eu fiz um levantamento referente ao seu benefício do INSS e identifiquei algumas irregularidades.”", None, False),
        ("“Com isso, surgiu uma oportunidade pra ajudar o senhor(a) com suas dívidas de empréstimo consignado.”", None, False),
    ]},
    {"titulo": "Portabilidade", "aplicabilidade": "sempre", "itens": [
        ("“Agora vamos falar um pouco sobre como eu vou conseguir te ajudar com isso. O senhor(a) já ouviu falar em portabilidade?”", None, False),
        ("“A portabilidade é como quando a gente passa o número de celular da Oi pra Tim.”", None, False),
        ("“Só que aqui a gente passa a dívida de um banco pra outro com juros muito menores.”", None, False),
        ("“E o melhor: o senhor(a) recebe em dinheiro a restituição dos juros abusivos que o banco anterior está cobrando.”", None, False),
    ]},
    {"titulo": "Proposta", "aplicabilidade": "sempre", "itens": [
        ("“Hoje, o senhor(a) está pagando um contrato no banco [X], com uma taxa de juros bem alta, de aproximadamente [X]%.”", None, False),
        ("“Com a portabilidade, essa taxa cai pra 1,67%, e o senhor(a) vai receber R$ [valor] de restituição.”", None, False),
        ("“Importante: a parcela que o senhor(a) paga hoje continua exatamente igual, nada vai mudar no valor descontado do seu benefício.”", None, False),
    ]},
    {"titulo": "Confirmação da conta", "aplicabilidade": "sempre", "itens": [
        ("“FULANO, no meu sistema consta que o senhor(a) recebe o benefício pela conta [nome do banco].”", None, False),
        ("“O senhor(a) quer receber a restituição nessa conta mesmo, ou tem preferência por alguma outra?”", None, False),
    ]},
    {"titulo": "Processo de efetivação da venda", "aplicabilidade": "venda", "itens": [
        ("Coleta do documento oficial: RG ou CNH (frente e verso).", None, True),
        ("Coleta do print de anuência.", None, True),
        ("Texto de confirmação correto.", "De acordo com: banco portado; novo banco; valores e condições da proposta.", True),
    ]},
    {"titulo": "Entenda o motivo da recusa", "aplicabilidade": "recusa", "itens": [
        ("Antes de desistir, entendeu exatamente o que está impedindo o cliente de seguir, com a pergunta: "
         "“O que te impede de fechar esse negócio hoje?”", None, False),
        ("Se o motivo for tratável (insegurança, falta de compreensão, receio com digital etc.): tratou e converteu.", None, False),
        ("Se não for tratável (bloqueio de margem, resistência absoluta ou desinteresse total): agradeceu, enviou a "
         "proposta com os dados completos no WhatsApp e foi para o próximo cliente.", None, False),
    ]},
    {"titulo": "Crie necessidade no cliente", "aplicabilidade": "recusa", "itens": [
        ("Usou a abordagem emocional, voltada para o benefício imediato: “Se hoje o senhor(a) tivesse R$ [valor da "
         "restituição] disponível na conta, qual seria a primeira coisa que faria com esse dinheiro?”",
         "Objetivo: o cliente visualiza o benefício e reconhece que está abrindo mão de algo real e útil.", False),
    ]},
]


# Script de Vendas da URA. (texto, orientacao, critico); peso 1 em todos, como no script padrão.
# Parte 2: cada objeção é uma seção `se_ocorrer` (item sem marcação = a objeção não ocorreu, não entra na nota).
SEED_URA: list[dict] = [
    {"titulo": "Abertura", "aplicabilidade": "sempre", "itens": [
        ("Cumprimentou o cliente pelo primeiro nome.", None, False),
        ("Apresentou-se pelo nome e disse que fala pela BenConsig.", None, False),
        ("Citou que o cliente selecionou a opção 1 para a simulação do consignado.", None, False),
        ("Pediu permissão para fazer 3 perguntas objetivas.",
         "Deve deixar claro: “se a análise não apresentar benefício, eu mesmo informarei”.", False),
    ]},
    {"titulo": "Qualificação", "aplicabilidade": "sempre", "itens": [
        ("P1: perguntou se prefere manter o contrato no mesmo banco ou reduzir a taxa por portabilidade e receber "
         "valor líquido.", None, False),
        ("Confirmou a prioridade do cliente após a resposta da P1.", None, False),
        ("P2: perguntou qual condição o cliente não aceita alterar (ex.: parcela, banco do benefício).", None, False),
        ("Registrou a condição como limite da análise.", None, False),
        ("P3: perguntou se prefere maior economia ou maior valor líquido mantendo a parcela.", None, False),
        ("Repetiu o objetivo do cliente.", None, False),
    ]},
    {"titulo": "Negociação e proposta", "aplicabilidade": "sempre", "itens": [
        ("Apresentou alternativa alinhada ao que o cliente escolheu nas perguntas.", None, False),
        ("Enviou o SMS com o contato e pediu que o cliente chamasse no WhatsApp com “Oi”, permanecendo na linha.",
         "No iPhone o SMS pode cair em Promoções: orientar o cliente a procurar lá.", False),
        ("Informou a proposta enviada no WhatsApp: valor liberado, redução de taxa e manutenção da parcela.", None, False),
        ("Perguntou o que o cliente achou da proposta.", None, False),
        ("Pediu a resposta “SIM” para seguir.", None, False),
    ]},
    {"titulo": "Fechamento", "aplicabilidade": "venda", "itens": [
        ("Enviou a imagem no WhatsApp e explicou as 8 etapas da portabilidade.", None, False),
        ("Explicou o retorno da ligação para a transferência ao setor digital.",
         "Orientação interna: depois das etapas, a ligação volta para ser transferida ao setor digital.", False),
        ("Agradeceu a confiança e reforçou que é o consultor financeiro do cliente.", None, False),
        ("Pediu uma nota de 0 a 10 para o atendimento.", None, False),
    ]},
    {"titulo": "Objeção: “Não tenho interesse”", "aplicabilidade": "se_ocorrer", "itens": [
        ("Perguntou o motivo (satisfeito com o contrato, não deseja crédito ou não quer tratar por telefone).", None, False),
        ("Tratou a objeção conforme o motivo informado.", None, False),
    ]},
    {"titulo": "Objeção: “Não quero outro empréstimo”", "aplicabilidade": "se_ocorrer", "itens": [
        ("Esclareceu que a primeira etapa é comparar o contrato atual.", None, False),
    ]},
    {"titulo": "Objeção: “Isso parece golpe”", "aplicabilidade": "se_ocorrer", "itens": [
        ("Validou a cautela do cliente.", None, False),
        ("Deixou claro que não pede senha, código por mensagem, token, acesso ao app nem pagamento.", None, True),
        ("Ofereceu identificação da empresa, CNPJ, instituição parceira, canais oficiais e resumo da simulação, "
         "sem exigir decisão.", None, False),
    ]},
    {"titulo": "Objeção: “Vou pensar”", "aplicabilidade": "se_ocorrer", "itens": [
        ("Perguntou qual ponto precisa ficar claro (taxa, parcela, prazo, custo total, valor líquido ou segurança).",
         None, False),
        ("Ofereceu resumo comparativo e retorno no horário autorizado.", None, False),
    ]},
    {"titulo": "Objeção: “Preciso falar com familiar”", "aplicabilidade": "se_ocorrer", "itens": [
        ("Ofereceu enviar o resumo e agendar novo contato com a pessoa presente.", None, False),
    ]},
    {"titulo": "Objeção: “Valor liberado baixo”", "aplicabilidade": "se_ocorrer", "itens": [
        ("Perguntou o valor mínimo que interessa e a parcela/prazo limite.", None, False),
        ("Não prometeu valor ainda não aprovado.", None, True),
    ]},
    {"titulo": "Objeção: “Agora não posso falar”", "aplicabilidade": "se_ocorrer", "itens": [
        ("Perguntou o melhor horário para retornar.", None, False),
        ("Só agendou o retorno com a autorização do cliente.", None, False),
    ]},
]


def garantir_padrao(db: Session) -> ScriptModelo:
    """Modelo `padrao` ("Script de vendas"): o que vale quando nenhuma regra casa com a ligação."""
    m = db.scalars(select(ScriptModelo).where(ScriptModelo.chave == PADRAO)).first()
    if m is None:
        m = ScriptModelo(chave=PADRAO, nome=PADRAO_NOME, ativo=True,
                         descricao="Usado quando nenhuma regra de campanha, grupo ou tipo de discagem se aplica.")
        db.add(m)
        db.flush()
    return m


def seed_se_vazio(db: Session) -> ScriptVersao | None:
    """Cria o modelo padrão e a versão 1 (ativa) dele a partir da transcrição do PDF, se ainda não há script."""
    m = garantir_padrao(db)
    if db.scalar(select(func.count(ScriptVersao.id)).where(_do_modelo(m.id))):
        return None
    v = ScriptVersao(nome="Script BenConsig (PDF “Script para leitura durante”)", numero=1, status="ativa",
                     modelo_id=m.id, criado_por="Sistema", publicada_em=agora())
    db.add(v)
    db.flush()
    _gravar_estrutura(db, v, [{"titulo": s["titulo"], "aplicabilidade": s["aplicabilidade"],
                               "itens": [{"texto": t, "orientacao": o, "critico": c} for t, o, c in s["itens"]]}
                              for s in SEED])
    return v


def criar_ura(db: Session) -> ScriptVersao | None:
    """Modelo `ura` ("Script de Vendas URA") com a versão 1 publicada e sem regras (o admin vincula as campanhas).

    Não faz nada se já existe um modelo com essa chave. Chamada só pela migração 004 (roda uma vez).
    """
    if db.scalars(select(ScriptModelo).where(ScriptModelo.chave == URA)).first() is not None:
        return None
    m = ScriptModelo(chave=URA, nome=URA_NOME, ativo=True,
                     descricao="Script da URA. Vincule as campanhas/grupos da URA em Configuração › Scripts por campanha.")
    db.add(m)
    db.flush()
    v = ScriptVersao(nome=URA_NOME, numero=1, status="ativa", modelo_id=m.id, criado_por="Migração 004",
                     publicada_em=agora())
    db.add(v)
    db.flush()
    _gravar_estrutura(db, v, [{"titulo": s["titulo"], "aplicabilidade": s["aplicabilidade"],
                               "itens": [{"texto": t, "orientacao": o, "critico": c} for t, o, c in s["itens"]]}
                              for s in SEED_URA])
    return v


def _do_modelo(modelo_id: int | None):
    return ScriptVersao.modelo_id == modelo_id if modelo_id is not None else ScriptVersao.modelo_id.is_(None)


def ativo(db: Session, modelo_id: int | None = None) -> ScriptVersao | None:
    """Versão ativa do modelo (None = modelo padrão)."""
    if modelo_id is None:
        modelo_id = garantir_padrao(db).id
    return db.scalars(select(ScriptVersao).where(ScriptVersao.status == "ativa", _do_modelo(modelo_id))
                      .order_by(ScriptVersao.numero.desc())).first()


def modelo(db: Session, ref: int | str | None) -> ScriptModelo | None:
    """Modelo pelo id ou pela chave (None = padrão)."""
    if ref is None or ref == "":
        return garantir_padrao(db)
    if isinstance(ref, int) or str(ref).isdigit():
        return db.get(ScriptModelo, int(ref))
    return db.scalars(select(ScriptModelo).where(ScriptModelo.chave == str(ref))).first()


def valor_da_ligacao(call: Call, campo: str) -> str | None:
    v = {"campanha": call.id_campanha, "grupo": call.grupo_origem, "tipo_discagem": call.tipo_discagem}.get(campo)
    return str(v).strip() if v not in (None, "") else None


def resolver_modelo(db: Session, call: Call) -> ScriptModelo:
    """Modelo de script da ligação: regra por campanha > grupo > tipo de discagem > padrão.

    Regra que aponta para modelo inativo é ignorada (segue para o próximo critério).
    """
    for campo in CAMPOS_REGRA:
        valor = valor_da_ligacao(call, campo)
        if valor is None:
            continue
        m = db.scalars(select(ScriptModelo).join(ScriptRegra, ScriptRegra.modelo_id == ScriptModelo.id)
                       .where(ScriptRegra.campo == campo, ScriptRegra.valor == valor, ScriptModelo.ativo.is_(True))
                       .order_by(ScriptRegra.prioridade.desc(), ScriptRegra.id)).first()
        if m is not None:
            return m
    return garantir_padrao(db)


def regras(db: Session, modelo_id: int) -> list[ScriptRegra]:
    ordem = {c: i for i, c in enumerate(CAMPOS_REGRA)}
    rs = db.scalars(select(ScriptRegra).where(ScriptRegra.modelo_id == modelo_id)).all()
    return sorted(rs, key=lambda r: (ordem.get(r.campo, 9), -r.prioridade, r.valor))


def definir_regras(db: Session, m: ScriptModelo, novas: list[dict]) -> list[ScriptRegra]:
    """Substitui as regras do modelo. Campo/valor já usado por outro modelo -> RegraConflito."""
    vistos: dict[tuple[str, str], dict] = {}
    for r in novas:
        campo, valor = r["campo"], str(r["valor"]).strip()
        if campo not in CAMPOS_REGRA:
            raise ValueError(f"Campo inválido: {campo}. Use campanha, grupo ou tipo_discagem.")
        if not valor:
            raise ValueError("Informe o valor da regra.")
        vistos[(campo, valor)] = {"campo": campo, "valor": valor[:128], "prioridade": int(r.get("prioridade") or 0)}
    for (campo, valor) in vistos:
        outra = db.scalars(select(ScriptRegra).where(ScriptRegra.campo == campo, ScriptRegra.valor == valor,
                                                     ScriptRegra.modelo_id != m.id)).first()
        if outra is not None:
            dono = db.get(ScriptModelo, outra.modelo_id)
            raise RegraConflito(f"{CAMPOS_REGRA[campo]} “{valor}” já usa o script “{dono.nome if dono else '?'}”.")
    db.query(ScriptRegra).filter(ScriptRegra.modelo_id == m.id).delete(synchronize_session=False)
    db.flush()
    for r in vistos.values():
        db.add(ScriptRegra(modelo_id=m.id, **r))
    db.flush()
    return regras(db, m.id)


def serializar_regra(r: ScriptRegra) -> dict:
    return {"id": r.id, "modelo_id": r.modelo_id, "campo": r.campo, "campo_label": CAMPOS_REGRA.get(r.campo, r.campo),
            "valor": r.valor, "prioridade": r.prioridade}


def serializar_modelo(db: Session, m: ScriptModelo) -> dict:
    v = ativo(db, m.id)
    rasc = db.scalars(select(ScriptVersao).where(ScriptVersao.status == "rascunho", _do_modelo(m.id))).first()
    n_regras = db.scalar(select(func.count(ScriptRegra.id)).where(ScriptRegra.modelo_id == m.id)) or 0
    return {"id": m.id, "chave": m.chave, "nome": m.nome, "descricao": m.descricao, "ativo": bool(m.ativo),
            "padrao": m.chave == PADRAO, "versao_ativa": {"id": v.id, "numero": v.numero} if v else None,
            "rascunho_id": rasc.id if rasc else None, "regras": n_regras}


def modelos(db: Session) -> list[ScriptModelo]:
    garantir_padrao(db)
    ms = db.scalars(select(ScriptModelo)).all()
    return sorted(ms, key=lambda m: (m.chave != PADRAO, m.nome.lower()))


def secoes_e_itens(db: Session, versao_id: int) -> list[tuple[ScriptSecao, list[ScriptItem]]]:
    secoes = db.scalars(select(ScriptSecao).where(ScriptSecao.versao_id == versao_id)
                        .order_by(ScriptSecao.ordem, ScriptSecao.id)).all()
    ids = [s.id for s in secoes]
    itens = db.scalars(select(ScriptItem).where(ScriptItem.secao_id.in_(ids or [-1]))
                       .order_by(ScriptItem.ordem, ScriptItem.id)).all()
    por = {sid: [] for sid in ids}
    for i in itens:
        por[i.secao_id].append(i)
    return [(s, por[s.id]) for s in secoes]


def em_uso(db: Session, versao_id: int) -> int:
    return db.scalar(select(func.count(Avaliacao.id)).where(Avaliacao.script_versao_id == versao_id)) or 0


def serializar(db: Session, v: ScriptVersao) -> dict:
    m = db.get(ScriptModelo, v.modelo_id) if v.modelo_id else None
    # rascunho vindo de PDF: marca os itens que parecem críticos (só sugestão, a admin decide) e leva o texto extraído
    importado = v.origem == "pdf" and v.status == "rascunho"
    out = {
        "id": v.id, "nome": v.nome, "numero": v.numero, "status": v.status, "modelo_id": v.modelo_id,
        "modelo": {"id": m.id, "chave": m.chave, "nome": m.nome} if m else None,
        "valor_divergencia": v.valor_divergencia, "criado_em": v.criado_em.isoformat() if v.criado_em else None,
        "criado_por": v.criado_por, "publicada_em": v.publicada_em.isoformat() if v.publicada_em else None,
        "avaliacoes": em_uso(db, v.id),
        "secoes": [{
            "id": s.id, "ordem": s.ordem, "titulo": s.titulo, "aplicabilidade": s.aplicabilidade,
            "aplicabilidade_label": APLICABILIDADES.get(s.aplicabilidade, s.aplicabilidade), "orientacao": s.orientacao,
            "itens": [{"id": i.id, "ordem": i.ordem, "texto": i.texto, "orientacao": i.orientacao, "peso": i.peso,
                       "critico": bool(i.critico),
                       "critico_sugerido": importado and not i.critico and sugerir_critico(i.texto, i.orientacao)}
                      for i in itens],
        } for s, itens in secoes_e_itens(db, v.id)],
        "origem": v.origem or "manual", "arquivo_nome": v.arquivo_nome,
    }
    if importado:
        out["texto_origem"] = v.texto_origem
        out["avisos_importacao"] = json.loads(v.avisos_importacao) if v.avisos_importacao else []
    return out


def _gravar_estrutura(db: Session, v: ScriptVersao, secoes: list[dict]) -> None:
    for si, s in enumerate(secoes):
        sec = ScriptSecao(versao_id=v.id, ordem=si, titulo=s["titulo"].strip()[:160],
                          aplicabilidade=s.get("aplicabilidade") or "sempre", orientacao=s.get("orientacao"))
        db.add(sec)
        db.flush()
        for ii, it in enumerate(s.get("itens") or []):
            db.add(ScriptItem(secao_id=sec.id, ordem=ii, texto=it["texto"].strip(), orientacao=it.get("orientacao"),
                              peso=float(it.get("peso") or 1.0), critico=bool(it.get("critico"))))
    db.flush()


def novo_rascunho(db: Session, base: ScriptVersao | None, autor: str | None,
                  modelo: ScriptModelo | None = None) -> ScriptVersao:
    """Nova versão em rascunho do modelo, copiando a estrutura da versão base (normalmente a ativa).

    A numeração é por modelo. Sem modelo: o da versão base, ou o padrão.
    """
    modelo_id = modelo.id if modelo else (base.modelo_id if base and base.modelo_id else garantir_padrao(db).id)
    numero = (db.scalar(select(func.max(ScriptVersao.numero)).where(_do_modelo(modelo_id))) or 0) + 1
    nome = base.nome if base else (modelo.nome if modelo else "Novo script")
    v = ScriptVersao(nome=nome, numero=numero, status="rascunho", modelo_id=modelo_id,
                     valor_divergencia=base.valor_divergencia if base else 0.5, criado_por=autor)
    db.add(v)
    db.flush()
    if base:
        estrutura = serializar(db, base)["secoes"]
        _gravar_estrutura(db, v, estrutura)
    return v


def substituir_estrutura(db: Session, v: ScriptVersao, nome: str, valor_divergencia: float, secoes: list[dict]) -> None:
    """Troca a estrutura inteira de um rascunho (o editor manda o script todo de uma vez)."""
    antigas = [s.id for s in db.scalars(select(ScriptSecao).where(ScriptSecao.versao_id == v.id)).all()]
    if antigas:
        db.query(ScriptItem).filter(ScriptItem.secao_id.in_(antigas)).delete(synchronize_session=False)
        db.query(ScriptSecao).filter(ScriptSecao.id.in_(antigas)).delete(synchronize_session=False)
    v.nome, v.valor_divergencia = nome.strip()[:120], valor_divergencia
    _gravar_estrutura(db, v, secoes)


def publicar(db: Session, v: ScriptVersao) -> None:
    """Ativa a versão e arquiva a que estava ativa no mesmo modelo (os outros modelos não mudam)."""
    for outra in db.scalars(select(ScriptVersao).where(ScriptVersao.status == "ativa", ScriptVersao.id != v.id,
                                                       _do_modelo(v.modelo_id))).all():
        outra.status = "arquivada"
    v.status, v.publicada_em = "ativa", agora()
