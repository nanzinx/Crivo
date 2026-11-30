"""Cliente da API Argus (doc-api-argus.pdf): auth por header Token-Signature."""
import base64
import ssl
from datetime import datetime
from pathlib import Path

import httpx

from ..config import settings


class ArgusError(RuntimeError):
    pass


def _client() -> httpx.Client:
    if not settings.argus_token:
        raise ArgusError("ARGUS_TOKEN não configurado")
    ctx = ssl.create_default_context()
    ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
    return httpx.Client(
        base_url=settings.argus_base_url.rstrip("/"),
        timeout=120,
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


def campaign_ids() -> list[int]:
    return [int(x) for x in settings.argus_campaign_ids.split(",") if x.strip().isdigit()]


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
    """POST /report/ligacoesdetalhadas — gera itens paginando por idProxPagina (máx. 7 dias/consulta)."""
    body: dict = {"idCampanha": id_campanha}
    if id_status_ligacao is not None:
        body["idStatusLigacao"] = id_status_ligacao  # 1 = ATENDIMENTO
    if ultimos_minutos:
        body["ultimosMinutos"] = ultimos_minutos
    else:
        body["periodoInicial"] = inicio.strftime("%Y-%m-%d %H:%M:%S")
        body["periodoFinal"] = fim.strftime("%Y-%m-%d %H:%M:%S")
    with _client() as c:
        while True:
            r = c.post("/report/ligacoesdetalhadas", json=body)
            verificar(r)
            j = r.json()
            if j.get("codStatus", 1) < 1:
                raise ArgusError(j.get("descStatus"))
            yield from j.get("ligacoesDetalhadas", [])
            if j.get("endOfTable") or not j.get("idProxPagina"):
                break
            body["ultimoId"] = j["idProxPagina"]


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
    (400): nesse caso tenta campanha por campanha (ARGUS_CAMPAIGN_IDS) e, por fim, via GET."""
    base: dict = {}
    if ultimos_minutos:
        base["ultimosMinutos"] = ultimos_minutos
    else:
        base["periodoInicial"] = inicio.strftime("%Y-%m-%d %H:%M:%S")
        base["periodoFinal"] = fim.strftime("%Y-%m-%d %H:%M:%S")
    if id_campanha is not None:
        tentativas = [[("POST", {**base, "idCampanha": id_campanha})], [("GET", {**base, "idCampanha": id_campanha})]]
    else:
        camps = campaign_ids()
        tentativas = [[("POST", base)]]
        if camps:
            tentativas.append([("POST", {**base, "idCampanha": c}) for c in camps])
            tentativas.append([("GET", {**base, "idCampanha": c}) for c in camps])
        tentativas.append([("GET", base)])
    erros = []
    with _client() as c:
        for consultas in tentativas:
            try:
                paginas = [list(_paginar(c, caminho, chave, metodo, body)) for metodo, body in consultas]
            except ArgusError as e:
                erros.append(str(e))
                if "400" not in str(e) and "404" not in str(e) and "405" not in str(e):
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
    else:
        body["periodoInicial"] = inicio.strftime("%Y-%m-%d %H:%M:%S")
        body["periodoFinal"] = fim.strftime("%Y-%m-%d %H:%M:%S")
    with _client() as c:
        while True:
            r = c.post("/report/tabulacoesdetalhadas", json=body)
            verificar(r)
            j = r.json()
            if j.get("codStatus", 1) < 1:
                raise ArgusError(j.get("descStatus") or "falha em /report/tabulacoesdetalhadas")
            yield from j.get("tabulacoes") or j.get(" tabulacoes") or []
            if j.get("endOfTable", True) or not j.get("idProxPagina"):
                break
            body["ultimoId"] = j["idProxPagina"]


def entradas_saidas(inicio: datetime | None = None, fim: datetime | None = None, ultimos_minutos: int | None = None,
                    id_campanha: int | None = None):
    """POST /report/entradasaida (máx. 30 dias por consulta)."""
    yield from _relatorio("/report/entradasaida", "entradasSaidas", inicio, fim, ultimos_minutos, id_campanha)


def pausas_detalhadas(inicio: datetime | None = None, fim: datetime | None = None, ultimos_minutos: int | None = None,
                      id_campanha: int | None = None):
    """POST /report/pausasdetalhadas (máx. 90 dias por consulta)."""
    yield from _relatorio("/report/pausasdetalhadas", "pausasDetalhadas", inicio, fim, ultimos_minutos, id_campanha)


def download_gravacao(id_campanha: int, id_ligacao: int, pre_atendimento: bool = False) -> Path:
    """POST /cmd/downloadgravacao — salva em ARGUS_DOWNLOAD_DIR e devolve o caminho."""
    fmt = settings.argus_audio_format.upper()
    body = {"idCampanha": id_campanha, "idLigacao": id_ligacao, "formato": fmt,
            "preAtendimento": "S" if pre_atendimento else "N",
            "opcaoCanais": settings.argus_audio_channels, "base64": "S"}
    with _client() as c:
        r = c.post("/cmd/downloadgravacao", json=body)
        verificar(r)
        j = r.json()
    if "arquivoBase64" not in j:
        raise ArgusError(f"Resposta sem áudio: {str(j)[:200]}")
    out_dir = Path(settings.argus_download_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"c{id_campanha}_id{id_ligacao}{'_pre' if pre_atendimento else ''}.{fmt.lower()}"
    out.write_bytes(base64.b64decode(j["arquivoBase64"]))
    return out
