"""Cliente da API Argus (doc-api-argus.pdf): auth por header Token-Signature."""
import base64
import logging
import os
import re
import ssl
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx

from ..config import settings

log = logging.getLogger("argus")


TIMEOUT = 120  # segundos; a trava do download de gravação (services/audio.py) dura isso + 30 s


class ArgusError(RuntimeError):
    pass


class GravacaoInexistente(ArgusError):
    """O Argus respondeu, mas não tem a gravação (ligação antiga, apagada ou sem áudio)."""


# Como o Argus diz que não tem a gravação (heurística: validar com uma ligação antiga)
_NAO_TEM = re.compile(r"n[ãa]o (foi )?encontrad|inexistente|n[ãa]o existe|n[ãa]o possui|sem grava[çc]|"
                      r"nenhuma grava[çc]|grava[çc][ãa]o indispon", re.I)


def _client() -> httpx.Client:
    if not settings.argus_token:
        raise ArgusError("ARGUS_TOKEN não configurado")
    ctx = ssl.create_default_context()
    ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
    return httpx.Client(
        base_url=settings.argus_base_url.rstrip("/"),
        timeout=TIMEOUT,
        verify=ctx,
        headers={"Token-Signature": settings.argus_token},
    )


def verificar(r: httpx.Response) -> None:
    """Como raise_for_status, mas com o motivo que o Argus devolveu (descStatus ou o texto da resposta)."""
    if r.status_code < 400:
        return
    motivo = ""
    try:
        j = r.json()
        motivo = j.get("descStatus") or j.get("message") or j.get("erro") or str(j)
    except Exception:  # noqa: BLE001
        motivo = (r.text or "").strip()
    raise ArgusError(f"{r.status_code} em {r.request.url.path}: {motivo[:300] or r.reason_phrase}")


# O manual não diz o formato de data dos períodos, e cada relatório do Argus aceita um. Tentamos estes, em
# ordem, e lembramos o que funcionou para cada endpoint.
FORMATOS_DATA = ("%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M", "%Y-%m-%d %H:%M",
                 "%d/%m/%Y", "%Y-%m-%d")
_formato_ok: dict[str, str] = {}


def _com_datas(caminho: str, inicio: datetime | None, fim: datetime | None, consulta) -> list:
    """Chama `consulta(periodo)` com o período nos formatos de data até o Argus aceitar (sem período: direto)."""
    if inicio is None or fim is None:
        return list(consulta({}))
    ordem = [_formato_ok[caminho]] if caminho in _formato_ok else []
    ordem += [f for f in FORMATOS_DATA if f not in ordem]
    erro = None
    for fmt in ordem:
        periodo = {"periodoInicial": inicio.strftime(fmt), "periodoFinal": fim.strftime(fmt)}
        try:
            itens = list(consulta(periodo))
        except ArgusError as e:
            if "formato" in str(e).lower() or "periodo" in str(e).lower() or "período" in str(e).lower():
                erro = e
                continue
            raise
        _formato_ok[caminho] = fmt
        return itens
    raise erro or ArgusError(f"nenhum formato de data aceito em {caminho}")


def campaign_ids() -> list[int]:
    """Campanhas configuradas em ARGUS_CAMPAIGN_IDS (vazio = nenhuma configurada)."""
    return [int(x) for x in settings.argus_campaign_ids.split(",") if x.strip().isdigit()]


_campanhas_api: tuple[float, list[int]] = (0.0, [])


def campanhas_para_sincronizar() -> list[int]:
    """As de ARGUS_CAMPAIGN_IDS; sem elas, as campanhas ativas da conta (pela API, guardadas por 1 h)."""
    global _campanhas_api
    if ids := campaign_ids():
        return ids
    if not settings.argus_token:
        return []
    quando, ids = _campanhas_api
    if ids and time.monotonic() - quando < 3600:
        return ids
    try:
        ids = [int(c["idCampanha"]) for c in listar_campanhas() if c.get("idCampanha") and c.get("ativo", True) is not False]
    except Exception:  # noqa: BLE001 - quem chama registra a falha (sem campanhas = "Defina ARGUS_CAMPAIGN_IDS")
        log.exception("não deu para listar as campanhas do Argus")
        return ids
    _campanhas_api = (time.monotonic(), ids)
    return ids


def listar_gravacoes(id_campanha: int, **filtros) -> list[dict]:
    """POST /cmd/listargravacoes — exige nrLead|idSkill|codCliente|cpfCnpj|telefone."""
    with _client() as c:
        r = c.post("/cmd/listargravacoes", json={"idCampanha": id_campanha, **filtros})
        verificar(r)
        j = r.json()
    if j.get("codStatus", 1) < 1:
        raise ArgusError(j.get("descStatus"))
    return j.get("retornoLigacoesItens", [])


def ligacoes_detalhadas(id_campanha: int, inicio: datetime | None = None, fim: datetime | None = None,
                        ultimos_minutos: int | None = None, id_status_ligacao: int | None = 1):
    """POST /report/ligacoesdetalhadas, paginando por idProxPagina (máx. 7 dias por consulta)."""
    body: dict = {"idCampanha": id_campanha}
    if id_status_ligacao is not None:
        body["idStatusLigacao"] = id_status_ligacao  # 1 = ATENDIMENTO
    if ultimos_minutos:
        body["ultimosMinutos"] = ultimos_minutos
        inicio = fim = None
    caminho = "/report/ligacoesdetalhadas"
    with _client() as c:
        yield from _com_datas(caminho, inicio, fim,
                              lambda periodo: _paginar(c, caminho, "ligacoesDetalhadas", "POST", {**body, **periodo}))


def _cmd(caminho: str, body: dict, chave: str) -> list[dict]:
    """POST num /cmd/... que devolve {codStatus, descStatus, <chave>: [...]}"""
    with _client() as c:
        r = c.post(caminho, json={k: v for k, v in body.items() if v is not None})
        verificar(r)
        j = r.json()
    if j.get("codStatus", 1) < 1:
        raise ArgusError(j.get("descStatus") or f"falha em {caminho}")
    return j.get(chave) or []


def listar_campanhas() -> list[dict]:
    """POST /cmd/listarcampanhas: campanhas com a quantidade de grupos e operadores."""
    return _cmd("/cmd/listarcampanhas", {}, "campanhas")


def listar_grupos(id_campanha: int | None = None) -> list[dict]:
    """POST /cmd/listargrupos: grupos operacionais e virtuais ativos."""
    return _cmd("/cmd/listargrupos", {"idCampanha": id_campanha}, "grupos")


def listar_usuarios(id_campanha: int | None = None, ativo: bool | None = True, operadores: bool = True) -> list[dict]:
    """POST /cmd/listarusuarios: usuários com o grupo e o supervisor em cada campanha (só operadores, por padrão)."""
    return _cmd("/cmd/listarusuarios", {"idCampanha": id_campanha,
                                        "ativo": None if ativo is None else ("true" if ativo else "false"),
                                        "idTipoUsuario": 2 if operadores else None}, "usuarios")


def _relatorio(caminho: str, chave: str, inicio: datetime | None, fim: datetime | None,
               ultimos_minutos: int | None, id_campanha: int | None):
    """Relatórios de ponto. O manual diz que a campanha é opcional, mas há contas em que o Argus recusa sem ela
    (400): nesse caso tenta campanha por campanha (ARGUS_CAMPAIGN_IDS) e, por fim, via GET. O formato da data
    também varia: ver _com_datas."""
    base: dict = {}
    if ultimos_minutos:
        base["ultimosMinutos"] = ultimos_minutos
        inicio = fim = None
    if id_campanha is not None:
        tentativas = [[("POST", {**base, "idCampanha": id_campanha})], [("GET", {**base, "idCampanha": id_campanha})]]
    else:
        camps = campanhas_para_sincronizar()
        tentativas = [[("POST", base)]]
        if camps:
            tentativas.append([("POST", {**base, "idCampanha": c}) for c in camps])
            tentativas.append([("GET", {**base, "idCampanha": c}) for c in camps])
        tentativas.append([("GET", base)])
    erros = []
    with _client() as c:
        for consultas in tentativas:
            try:
                paginas = [_com_datas(caminho, inicio, fim,
                                      lambda periodo, m=metodo, b=body: _paginar(c, caminho, chave, m, {**b, **periodo}))
                           for metodo, body in consultas]
            except ArgusError as e:
                erros.append(str(e))
                if not any(cod in str(e) for cod in ("400", "404", "405")):
                    raise  # token inválido, servidor fora...: não adianta variar o pedido
                continue
            for itens in paginas:
                yield from itens
            return
    raise ArgusError(f"o Argus recusou {caminho} em todas as formas: " + " | ".join(dict.fromkeys(erros)))


def _paginar(c: httpx.Client, caminho: str, chave: str, metodo: str, body: dict):
    body = dict(body)
    while True:
        r = c.post(caminho, json=body) if metodo == "POST" else c.get(caminho, params=body)
        verificar(r)
        j = r.json()
        if j.get("codStatus", 1) < 1:
            raise ArgusError(j.get("descStatus") or f"falha em {caminho}")
        # a documentação tem um espaço antes de alguns nomes de campo: aceita as duas formas
        yield from j.get(chave) or j.get(f" {chave}") or []
        if j.get("endOfTable", True) or not j.get("idProxPagina"):
            break
        body["ultimoId"] = j["idProxPagina"]


def tabulacoes_detalhadas(id_campanha: int, inicio: datetime | None = None, fim: datetime | None = None,
                          ultimos_minutos: int | None = None):
    """POST /report/tabulacoesdetalhadas (máx. 31 dias): a tabulação que cada operador fez, por lead."""
    body: dict = {"idCampanha": id_campanha}
    if ultimos_minutos:
        body["ultimosMinutos"] = ultimos_minutos
        inicio = fim = None
    caminho = "/report/tabulacoesdetalhadas"
    with _client() as c:
        yield from _com_datas(caminho, inicio, fim,
                              lambda periodo: _paginar(c, caminho, "tabulacoes", "POST", {**body, **periodo}))


def entradas_saidas(inicio: datetime | None = None, fim: datetime | None = None, ultimos_minutos: int | None = None,
                    id_campanha: int | None = None):
    """POST /report/entradasaida (máx. 30 dias por consulta)."""
    yield from _relatorio("/report/entradasaida", "entradasSaidas", inicio, fim, ultimos_minutos, id_campanha)


def pausas_detalhadas(inicio: datetime | None = None, fim: datetime | None = None, ultimos_minutos: int | None = None,
                      id_campanha: int | None = None):
    """POST /report/pausasdetalhadas (máx. 90 dias por consulta)."""
    yield from _relatorio("/report/pausasdetalhadas", "pausasDetalhadas", inicio, fim, ultimos_minutos, id_campanha)


def download_gravacao(id_campanha: int, id_ligacao: int, pre_atendimento: bool = False) -> Path:
    """POST /cmd/downloadgravacao — salva em ARGUS_DOWNLOAD_DIR e devolve o caminho.

    Escreve num arquivo `.part` e só então troca pelo definitivo (os.replace): quem lê nunca pega o arquivo pela
    metade. Gravação que o Argus não tem levanta GravacaoInexistente (as demais falhas, ArgusError ou erro de rede).
    """
    fmt = settings.argus_audio_format.upper()
    body = {"idCampanha": id_campanha, "idLigacao": id_ligacao, "formato": fmt,
            "preAtendimento": "S" if pre_atendimento else "N",
            "opcaoCanais": settings.argus_audio_channels, "base64": "S"}
    with _client() as c:
        r = c.post("/cmd/downloadgravacao", json=body)
        try:
            verificar(r)
        except ArgusError as e:
            if _NAO_TEM.search(str(e)):
                raise GravacaoInexistente(str(e)) from None
            raise
        j = r.json()
    if j.get("codStatus", 1) < 1:
        desc = j.get("descStatus") or "o Argus recusou o download"
        raise (GravacaoInexistente if _NAO_TEM.search(desc) else ArgusError)(desc)
    if not j.get("arquivoBase64"):
        raise GravacaoInexistente(f"Resposta sem áudio: {str(j)[:200]}")
    out_dir = Path(settings.argus_download_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"c{id_campanha}_id{id_ligacao}{'_pre' if pre_atendimento else ''}.{fmt.lower()}"
    parcial = out.with_name(f"{out.name}.{os.getpid()}-{threading.get_ident()}.part")
    try:
        parcial.write_bytes(base64.b64decode(j["arquivoBase64"]))
        os.replace(parcial, out)
    except BaseException:
        parcial.unlink(missing_ok=True)
        raise
    return out
