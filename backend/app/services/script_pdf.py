"""Importação de um modelo de script a partir de PDF, por heurística (sem IA).

`ler_linhas` extrai as linhas do PDF com fonte e negrito; `estruturar` (pura, testável sem PDF) transforma essas
linhas em seções e itens. O resultado é só um rascunho: a admin revisa tudo na tela do script antes de publicar,
inclusive a aplicabilidade das seções e os itens sugeridos como críticos.
"""
import io
import re
import statistics
import unicodedata
from typing import NamedTuple

LIMITE_BYTES = 10 * 1024 * 1024
LIMITE_PAGINAS = 30
ESCANEADO = "PDF escaneado: sem texto (OCR não suportado)"
MARCAS = {"benconsig"}  # nome da marca sozinho numa linha (logotipo/rodapé)


class PdfIlegivel(Exception):
    """Não é um PDF, está corrompido ou protegido por senha (vira HTTP 422)."""


class PdfGrande(Exception):
    """PDF com mais páginas do que o permitido (vira HTTP 413)."""


class Linha(NamedTuple):
    texto: str
    tamanho: float
    negrito: bool
    pagina: int


def apl_se_ocorrer() -> str:
    """Aplicabilidade das seções de objeção ("só se ocorreu"). Outro branch cria `se_ocorrer`; sem ela, "sempre"."""
    from . import script

    # TODO: remover o recuo para "sempre" quando `se_ocorrer` existir em script.APLICABILIDADES neste branch.
    return "se_ocorrer" if "se_ocorrer" in script.APLICABILIDADES else "sempre"


# --------------------------------------------------------------------------- leitura do PDF
def ler_linhas(dados: bytes, max_paginas: int | None = LIMITE_PAGINAS) -> list[Linha]:
    """Linhas do PDF: (texto, tamanho da fonte, negrito, página). Página sem texto vira uma linha vazia (marcador)."""
    if not dados.lstrip()[:1024].startswith(b"%PDF"):
        raise PdfIlegivel("O arquivo não é um PDF.")
    import pdfplumber

    try:
        pdf = pdfplumber.open(io.BytesIO(dados))
    except Exception as e:  # PDF corrompido, criptografado etc.
        raise PdfIlegivel("Não foi possível ler o PDF (arquivo corrompido ou protegido).") from e
    saida: list[Linha] = []
    with pdf:
        if max_paginas is not None and len(pdf.pages) > max_paginas:
            raise PdfGrande(f"O PDF tem {len(pdf.pages)} páginas; o limite é {max_paginas}.")
        for n, pagina in enumerate(pdf.pages, start=1):
            try:
                linhas = pagina.extract_text_lines(layout=False, strip=True, return_chars=True)
            except Exception as e:
                raise PdfIlegivel("Não foi possível ler o PDF (arquivo corrompido).") from e
            achou = False
            for ln in linhas:
                texto = " ".join(ln["text"].split())
                letras = [c for c in ln.get("chars", []) if c.get("text", "").strip()]
                if not texto or not letras:
                    continue
                tamanho = round(statistics.median(c["size"] for c in letras) * 2) / 2
                negritos = sum(1 for c in letras if "bold" in str(c.get("fontname", "")).lower())
                saida.append(Linha(texto, tamanho, negritos / len(letras) >= 0.7, n))
                achou = True
            if not achou:
                saida.append(Linha("", 0.0, False, n))
    return saida


# --------------------------------------------------------------------------- heurísticas
def _norm(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


_CRITICO = re.compile(r"\bsenha|documento|anuenci|obrigatori|nao (?:pode |deve )?prometer|nao prometa")
_ORIENT = re.compile(r"^\s*(?:obs\b|observa[cç][aã]o|orienta[cç][aã]o|objetivo|ap[oó]s a resposta)", re.I)
_PARTE = re.compile(r"^parte\s*\d+\b", re.I)
_NUMERADA = re.compile(r"^\d+[.)]\s+(.+)$")
_MARCADOR = re.compile(r"^\s*(?:[•·▪●○■✓✔☐☑*]|[-–—](?=\s)|\[\s*[xX✓]?\s*\]|\(\s*\d+\s*\)|\d+[.)](?=\s))\s*")
_PONTUACAO_FIM = ".?!,;:"
_ASPAS = "“”\"«»'"


def sugerir_critico(texto: str, orientacao: str | None = None) -> bool:
    """Só uma sugestão (senha, documento, anuência, obrigatório, "não prometer"); a admin decide."""
    return bool(_CRITICO.search(_norm(f"{texto} {orientacao or ''}")))


def _sem_aspas_fim(t: str) -> str:
    return t.rstrip(_ASPAS + " )]")


def _termina(t: str) -> bool:
    s = _sem_aspas_fim(t)
    return bool(s) and s[-1] in ".!?:;…"


def _aspas_abertas(t: str) -> bool:
    return t.count("“") > t.count("”") or t.count('"') % 2 == 1


def _toda_entre_aspas(t: str) -> bool:
    return len(t) > 2 and t[0] in "“\"" and t[-1] in "”\"" and not _aspas_abertas(t)


def _aplicabilidade(titulo: str, contexto: str, parte: bool) -> str:
    n = _norm(titulo)
    if parte:  # "PARTE n - SCRIPT DE VENDAS" não torna tudo "venda": só a Parte 2 / objeções mudam o contexto
        return apl_se_ocorrer() if re.search(r"parte\s*2\b|objec", n) else "sempre"
    if _toda_entre_aspas(titulo.strip()) or "objec" in n:
        return apl_se_ocorrer()
    if "recusa" in n:
        return "recusa"
    if re.search(r"fechamento|venda|efetivac", n):
        return "venda"
    return contexto


_NUM_PAGINA = re.compile(r"^(?:p(?:agina|ag\.?|\.)\s*)?\d+(?:\s*(?:de|/)\s*\d+)?$")


def _chave(texto: str) -> str:
    """Chave para achar cabeçalho/rodapé: o texto normalizado; só a numeração de página ignora o número."""
    n = _norm(texto).strip()
    return re.sub(r"\d+", "#", n) if _NUM_PAGINA.match(n) else n


def _repetidas(linhas: list[Linha]) -> set[str]:
    """Textos de cabeçalho/rodapé: nas 2 primeiras/últimas linhas de (quase) todas as páginas, números ignorados."""
    paginas: dict[int, list[Linha]] = {}
    for l in linhas:
        paginas.setdefault(l.pagina, []).append(l)
    if len(paginas) < 2:
        return set()
    contagem: dict[str, set[int]] = {}
    for p, ls in paginas.items():
        for l in ls[:2] + ls[-2:]:
            contagem.setdefault(_chave(l.texto), set()).add(p)
    minimo = max(2, -(-len(paginas) * 8 // 10))
    return {k for k, ps in contagem.items() if len(ps) >= minimo}


def _mediana_corpo(linhas: list[Linha]) -> float:
    tam: list[float] = []
    for l in linhas:
        tam += [l.tamanho] * max(1, len(l.texto))
    return statistics.median(tam) if tam else 0.0


def estruturar(linhas) -> dict:
    """Linhas -> {"secoes": [{titulo, aplicabilidade, orientacao?, itens: [{texto, orientacao, critico_sugerido}]}], "avisos"}."""
    todas = [Linha(*l) for l in linhas]
    avisos: list[str] = []
    paginas = sorted({l.pagina for l in todas})
    com_texto = {l.pagina for l in todas if l.texto.strip()}
    if not com_texto:
        return {"secoes": [], "avisos": [ESCANEADO]}
    sem_texto = [p for p in paginas if p not in com_texto]
    if sem_texto:
        avisos.append(f"Página(s) {', '.join(map(str, sem_texto))} sem texto (imagem?): OCR não suportado, o conteúdo "
                      "delas não foi importado.")

    reais = [Linha(" ".join(l.texto.split()), l.tamanho, l.negrito, l.pagina) for l in todas if l.texto.strip()]
    repetidas = _repetidas(reais)
    kept = [l for l in reais if _chave(l.texto) not in repetidas
            and not _NUM_PAGINA.match(_norm(l.texto).strip())  # "Página 2", "2 de 5": numeração, mesmo sem repetir
            and re.sub(r"[^a-z0-9]", "", _norm(l.texto)) not in MARCAS]
    if not kept:
        return {"secoes": [], "avisos": avisos + ["Só foram encontrados cabeçalhos e rodapés."]}

    corpo = _mediana_corpo(kept)
    peso_negrito = sum(len(l.texto) for l in kept if l.negrito) / sum(len(l.texto) for l in kept)
    negrito_vale = peso_negrito < 0.6  # corpo todo em negrito: o negrito não distingue títulos

    secoes: list[dict] = []
    contexto = "sempre"
    objecoes = False  # dentro da parte de objeções/recusa ("PARTE 2 ...")
    pend: tuple[str, bool] | None = None  # título aguardando o primeiro item (texto, é "PARTE n")
    atual: dict | None = None
    ult: dict | None = None
    modo: str | None = None  # "item" | "orient": a que a próxima linha de continuação se junta
    rotulo: str | None = None  # "OBSERVAÇÃO:" sozinho na linha: o texto vem na linha seguinte
    prefixo: str | None = None  # "APÓS A RESPOSTA:" sozinho: vira a orientação do próximo item

    def titulo_de(t: str, l: Linha) -> tuple[bool, bool]:
        """(é título, é cabeçalho de PARTE)."""
        if _PARTE.match(t) and len(t) <= 90:
            return True, True
        n = _NUMERADA.match(t)
        if n:
            resto = n.group(1).strip()
            return (len(resto) <= 60 and len(resto.split()) <= 6 and _sem_aspas_fim(resto)[-1:] not in tuple(_PONTUACAO_FIM)), False
        if len(t) > 90 or not re.search(r"\w", t):
            return False, False
        sem_pont = _sem_aspas_fim(t)[-1:] not in tuple(_PONTUACAO_FIM)
        curta = len(t) <= 60
        if corpo and l.tamanho >= 1.15 * corpo and not _termina(t):
            return True, False
        if negrito_vale and l.negrito and curta and sem_pont and not _MARCADOR.match(t):
            return True, False
        letras = re.sub(r"[^A-Za-zÀ-ÿ]", "", t)
        if (len(letras) >= 3 and t == t.upper() and curta and len(t.split()) <= 8 and sem_pont
                and not _MARCADOR.match(t)):
            return True, False
        if ((objecoes or contexto != "sempre") and _toda_entre_aspas(t) and (len(t.split()) <= 4 or (negrito_vale and l.negrito))
                and not re.search(r"[.?!]", t[1:-1])):
            return True, False  # objeção curta entre aspas na parte das objeções
        return False, False

    def secao_atual() -> dict:
        nonlocal atual, pend
        if atual is None or pend is not None:
            titulo, parte = pend if pend else ("Geral", False)
            if not pend:
                avisos.append("Havia texto antes do primeiro título; ele foi colocado no bloco “Geral”.")
            apl = _aplicabilidade(titulo, contexto, parte)
            atual = {"titulo": re.sub(r"^\d+[.)]\s*", "", titulo), "aplicabilidade": apl, "itens": []}
            if apl == "sempre" and not parte and (_toda_entre_aspas(titulo) or "objec" in _norm(titulo)):
                avisos.append(f"O bloco “{titulo}” parece ser de objeção (“só se ocorrer”), mas esse tipo ainda não "
                              "existe: ficou como “Sempre”. Revise.")
            secoes.append(atual)
            pend = None
        return atual

    def novo_item(texto: str) -> None:
        nonlocal ult, modo
        sec = secao_atual()
        nonlocal prefixo
        ult = {"texto": texto, "orientacao": prefixo, "critico_sugerido": False}
        prefixo = None
        sec["itens"].append(ult)
        modo = "item"

    for l in kept:
        t = l.texto
        if _ORIENT.match(t) and t.rstrip().endswith(":"):  # só o rótulo; o conteúdo vem na linha seguinte
            if re.search(r"resposta", _norm(t)):
                prefixo = "Depois da resposta do cliente."
            else:
                rotulo = t
            continue
        if rotulo is not None and not titulo_de(t, l)[0]:
            texto_or = f"{rotulo} {t}"
            rotulo = None
            sec = secao_atual()
            if ult is not None and ult in sec["itens"]:
                ult["orientacao"] = f"{ult['orientacao']} {texto_or}" if ult["orientacao"] else texto_or
                modo = "orient"
            else:
                sec["orientacao"] = f"{sec['orientacao']} {texto_or}" if sec.get("orientacao") else texto_or
                ult, modo = None, None
            continue
        rotulo = None
        if _ORIENT.match(t):
            sec = secao_atual()
            if ult is not None and ult in sec["itens"]:
                ult["orientacao"] = f"{ult['orientacao']} {t}" if ult["orientacao"] else t
                modo = "orient"
            else:
                sec["orientacao"] = f"{sec['orientacao']} {t}" if sec.get("orientacao") else t
                ult, modo = None, None
            continue
        eh_titulo, parte = titulo_de(t, l)
        if eh_titulo:
            if pend is not None and not pend[1]:
                avisos.append(f"Bloco sem itens ignorado: “{pend[0]}”.")
            if parte:
                contexto = _aplicabilidade(t, "sempre", True)
                objecoes = bool(re.search(r"parte\s*2\b|objec|recusa", _norm(t)))
            pend, ult, modo = (t, parte), None, None
            continue
        m = _MARCADOR.match(t)
        corpo_txt = t[m.end():].strip() if m else t
        if m and not corpo_txt:
            continue
        # continuação de linha quebrada: o anterior não terminou e esta começa em minúscula (ou aspas ainda abertas)
        if not m and ult is not None and pend is None and modo in ("item", "orient"):
            alvo = ult["texto"] if modo == "item" else (ult["orientacao"] or "")
            colchete_aberto = alvo.count("[") > alvo.count("]")
            if ((_aspas_abertas(alvo) or colchete_aberto) and modo == "item") or (not _termina(alvo) and corpo_txt[:1].islower()):
                if modo == "item":
                    ult["texto"] = f"{ult['texto']} {corpo_txt}"
                else:
                    ult["orientacao"] = f"{ult['orientacao']} {corpo_txt}"
                continue
        novo_item(corpo_txt)

    if pend is not None and not pend[1]:
        avisos.append(f"Bloco sem itens ignorado: “{pend[0]}”.")
    saida = []
    for s in secoes:
        if not s["itens"]:
            if s.get("orientacao"):
                avisos.append(f"O bloco “{s['titulo']}” só tem orientação, sem itens para marcar: ignorado.")
            continue
        for it in s["itens"]:
            it["critico_sugerido"] = sugerir_critico(it["texto"], it["orientacao"])
        saida.append(s)
    if not saida:
        avisos.append("Nenhum item reconhecido no PDF.")
    return {"secoes": saida, "avisos": avisos}


def texto_das_linhas(linhas: list[Linha]) -> str:
    """Texto extraído (para conferência na tela de revisão), com uma linha em branco entre as páginas."""
    partes, pagina = [], None
    for l in linhas:
        if pagina is not None and l.pagina != pagina:
            partes.append("")
        pagina = l.pagina
        if l.texto.strip():
            partes.append(l.texto)
    return "\n".join(partes)


# --------------------------------------------------------------------------- importação (cria o rascunho)
class RascunhoExistente(Exception):
    """O modelo já tem um rascunho em edição (vira HTTP 409): publique ou descarte antes de importar."""


class SemConteudo(Exception):
    """O PDF não rendeu nenhum item (vira HTTP 422); a mensagem diz o motivo."""


def importar(db, modelo, nome_arquivo: str, dados: bytes, autor: str | None, substituir: bool = False):
    """Lê o PDF e cria um RASCUNHO do modelo com a estrutura reconhecida. Devolve (versão, avisos).

    Não publica nada nem guarda o PDF: só o nome, o hash (sha256) e o texto extraído.
    """
    import hashlib
    import json

    from sqlalchemy import select

    from ..models import ScriptVersao
    from . import script

    rasc = db.scalars(select(ScriptVersao).where(ScriptVersao.status == "rascunho",
                                                 ScriptVersao.modelo_id == modelo.id)).first()
    if rasc is not None:
        if not substituir or script.em_uso(db, rasc.id):
            raise RascunhoExistente("Este script já tem um rascunho em edição. Publique, descarte ou substitua pelo PDF.")
        script.substituir_estrutura(db, rasc, rasc.nome, rasc.valor_divergencia, [])
        db.delete(rasc)  # o PDF substitui o rascunho que estava em edição
        db.flush()
    linhas = ler_linhas(dados)
    res = estruturar(linhas)
    if not res["secoes"]:
        raise SemConteudo(res["avisos"][0] if res["avisos"] else "Nenhum conteúdo reconhecido no PDF.")
    avisos = list(res["avisos"])
    digest = hashlib.sha256(dados).hexdigest()
    antes = db.scalars(select(ScriptVersao).where(ScriptVersao.arquivo_hash == digest)
                       .order_by(ScriptVersao.id.desc())).first()
    if antes is not None:
        avisos.insert(0, f"Este mesmo arquivo já foi importado antes (versão {antes.numero}, "
                         f"{antes.arquivo_nome or 'sem nome'}).")
    v = script.novo_rascunho(db, None, autor, modelo)
    v.origem, v.arquivo_nome, v.arquivo_hash = "pdf", (nome_arquivo or "script.pdf")[:255], digest
    v.texto_origem = texto_das_linhas(linhas)
    v.avisos_importacao = json.dumps(avisos, ensure_ascii=False)
    script._gravar_estrutura(db, v, [{"titulo": s["titulo"], "aplicabilidade": s["aplicabilidade"],
                                      "orientacao": s.get("orientacao"),
                                      "itens": [{"texto": i["texto"], "orientacao": i["orientacao"], "critico": False}
                                                for i in s["itens"]]} for s in res["secoes"]])
    return v, avisos
