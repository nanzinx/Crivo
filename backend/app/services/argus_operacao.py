"""Integra com a API do Argus o que antes vinha de planilha: operadores/equipes e o controle de ponto.

- Operadores (/cmd/listarusuarios): nome, ramal, grupo e supervisor de cada operador. Atualiza o cadastro de
  operadores e preenche a equipe das ligações (o webhook manda só o ramal e o nome do operador).
- Ponto (/report/entradasaida e /report/pausasdetalhadas): monta as mesmas tabelas dos CSVs exportados do
  Argus e usa o mesmo importador (mesmas regras da planilha). Reimportar um dia substitui.

A documentação da API não lista os campos de cada linha dos relatórios de ponto. Os nomes são reconhecidos por
aproximação (ex.: "nomeUsuario" ou "operador"); se faltar algum campo essencial, o erro mostra os campos
recebidos, para ajustar o mapeamento (ver scripts/argus_diagnostico.py).
"""
import logging
import re
import unicodedata
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Operador, PontoImportacao, agora
from . import argus_client, ponto, status

log = logging.getLogger("argus_operacao")


# --------------------------------------------------------------------------- operadores
def sincronizar_operadores(db: Session) -> dict:
    campanhas = set(argus_client.campaign_ids())
    usuarios = argus_client.listar_usuarios(ativo=None)
    t, vistos = agora(), {}
    # O Argus pode ter mais de uma conta com o mesmo nome (ex.: uma antiga, inativa). Inativas primeiro, para a
    # conta ativa prevalecer; e cada nome vira um operador só (a chave é o nome normalizado).
    for u in sorted(usuarios, key=lambda u: bool(u.get("ativo", True))):
        nome = (u.get("nome") or "").strip()
        if not nome:
            continue
        vinc = [c for c in (u.get("campanhas") or []) if not campanhas or c.get("idCampanha") in campanhas]
        principal = next((c for c in vinc if c.get("grupoUsuarioDesc")), None)
        k = ponto.chave(nome)
        o = vistos.get(k) or db.get(Operador, k) or Operador(chave=k, nome=nome)
        vistos[k] = o
        o.nome, o.ramal, o.id_usuario_argus = nome, (str(u["ramal"]).strip() if u.get("ramal") else o.ramal), u.get("idUsuario")
        o.ativo = bool(u.get("ativo", True))
        if principal:
            o.grupo = principal["grupoUsuarioDesc"].strip()
            o.supervisor_argus = (principal.get("nomeUsuarioSupervisor") or "").strip() or None
        o.origem, o.atualizado_em = "argus", t
        db.add(o)
    db.flush()
    preenchidas = ponto.preencher_equipes(db)
    inativos = sum(1 for o in vistos.values() if not o.ativo)
    return {"operadores": len(vistos), "inativos": inativos, "ligacoes_com_equipe": preenchidas}


def equipe_por_ramal(db: Session, ramal: str | None) -> str | None:
    if not ramal:
        return None
    return db.scalar(select(Operador.grupo).where(Operador.ramal == str(ramal).strip(), Operador.grupo.is_not(None)).limit(1))


# --------------------------------------------------------------------------- ponto pela API
def _norm(k: str) -> str:
    k = "".join(ch for ch in unicodedata.normalize("NFD", k or "") if unicodedata.category(ch) != "Mn")
    return "".join(ch for ch in k.lower() if ch.isalnum())


CAMPOS_PONTO = {
    "data": ("data", "datareferencia", "dia", "dataponto"),
    "grupo": ("grupoatual", "grupousuariodesc", "grupooperacional", "grupo", "grupodesc"),
    "operador": ("operador", "nomeusuario", "nomeoperador", "usuariooperador", "usuario", "nome"),
    "entrada": ("entrada", "horaentrada", "dataentrada", "datahoraentrada", "primeiraentrada", "login", "datalogin"),
    "saida": ("saida", "horasaida", "datasaida", "datahorasaida", "ultimasaida", "logout", "datalogout"),
}
CAMPOS_PAUSA = {
    "grupo": ("grupooperacional", "grupoatual", "grupousuariodesc", "grupo"),
    "operador": ("operador", "nomeusuario", "nomeoperador", "usuariooperador", "usuario", "nome"),
    # "ocupadoDesc" por último: nos estados de ocupado (ex.: NOVO LEAD) o Argus manda pausDesc vazio
    "descricao": ("descricaodapausa", "descricaopausa", "pausadesc", "pausdesc", "pausa", "descpausa", "motivopausa",
                  "descricao", "ocupadodesc"),
    "inicio": ("inicio", "datainicio", "iniciopausa", "datahorainicio", "datainiciopausa"),
    "fim": ("fim", "datafim", "fimpausa", "datahorafim", "datafimpausa"),
    "tempo": ("tempo", "tempopausa", "duracao", "tempoemsegundos", "temposegundos", "segundos", "tempototal"),
}


def _pega(item: dict, nomes: tuple[str, ...]):
    norm = {_norm(k): v for k, v in item.items()}
    for n in nomes:
        if n in norm and norm[n] not in (None, ""):
            return norm[n]
    return None


# Data/hora ISO do Argus: "2026-11-30T08:00:00.000-03:00" -> "2026-11-30 08:00:00" (hora local, sem ms nem fuso)
_ISO = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?$")


def _texto(v) -> str:
    """Texto limpo. Só converte o "T" de data ISO: nomes como "ARTHUR" ficam intactos."""
    if v is None:
        return ""
    s = str(v).strip()
    m = _ISO.match(s)
    return f"{m[1]} {m[2]}" if m else s


def _hora(v) -> str:
    """'2026-11-26 09:58:00' / '09:58' / '09:58:00' -> '09:58:00'"""
    s = _texto(v)
    return s.split(" ")[-1] if s else ""


def _duracao(v) -> str:
    if isinstance(v, (int, float)) or (isinstance(v, str) and v.strip().isdigit()):
        seg = int(float(v))
        return f"{seg // 3600:02d}:{seg // 60 % 60:02d}:{seg % 60:02d}"
    return _texto(v)


class FormatoInesperado(argus_client.ArgusError):
    pass


def _faltando(itens: list[dict], campos: dict, obrigatorios: tuple[str, ...]) -> None:
    if not itens:
        return
    # o campo existe se aparece preenchido em alguma linha (a 1ª pode vir vazia: pausa sem nome, operador sem saída)
    falta = [c for c in obrigatorios if all(_pega(it, campos[c]) is None for it in itens)]
    if falta:
        raise FormatoInesperado(f"o relatório do Argus veio sem {', '.join(falta)}. Campos recebidos: "
                                f"{', '.join(sorted(itens[0].keys()))}")


def tabela_ponto(itens: list[dict], dia: date) -> list[list[str]]:
    _faltando(itens, CAMPOS_PONTO, ("operador", "entrada"))
    linhas = [["Data", "Grupo Atual", "Operador", "Entrada", "Saída"]]
    vistos: set = set()
    for it in itens:
        ent = _texto(_pega(it, CAMPOS_PONTO["entrada"]))
        data = _texto(_pega(it, CAMPOS_PONTO["data"])) or (ent.split(" ")[0] if " " in ent else dia.isoformat())
        linha = [data.split(" ")[0], _texto(_pega(it, CAMPOS_PONTO["grupo"])), _texto(_pega(it, CAMPOS_PONTO["operador"])),
                 _hora(ent), _hora(_pega(it, CAMPOS_PONTO["saida"]))]
        if tuple(linha) not in vistos:  # a mesma linha vinda por mais de uma campanha
            vistos.add(tuple(linha))
            linhas.append(linha)
    return linhas


def tabela_pausas(itens: list[dict]) -> list[list[str]]:
    _faltando(itens, CAMPOS_PAUSA, ("operador", "descricao", "inicio"))
    linhas = [["", "Grupo Operacional", "Operador", "Descrição da Pausa", "Inicio", "Fim", "Tempo"]]
    vistas: set = set()
    for it in itens:
        linha = ["", _texto(_pega(it, CAMPOS_PAUSA["grupo"])), _texto(_pega(it, CAMPOS_PAUSA["operador"])),
                 _texto(_pega(it, CAMPOS_PAUSA["descricao"]) or _pega(it, ("tipopausadesc",)) or "Sem descrição"),
                 _texto(_pega(it, CAMPOS_PAUSA["inicio"])),
                 _texto(_pega(it, CAMPOS_PAUSA["fim"])), _duracao(_pega(it, CAMPOS_PAUSA["tempo"]))]
        chave = (linha[2], linha[3], linha[4], linha[5])  # a mesma pausa por mais de uma campanha conta uma vez
        if chave not in vistas:
            vistas.add(chave)
            linhas.append(linha)
    return linhas


def importar_ponto(db: Session, dia: date, pausas: bool = True) -> dict:
    """Busca no Argus o ponto (e as pausas) de um dia e importa como se fossem os CSVs."""
    ini, fim = datetime.combine(dia, time.min), datetime.combine(dia, time(23, 59, 59))
    out = {"data": dia.isoformat()}
    itens = list(argus_client.entradas_saidas(ini, fim))
    if itens:
        r = ponto.importar_tabela(db, f"API Argus · entrada/saída {dia.strftime('%d/%m')}", tabela_ponto(itens, dia), "Argus (API)")
        out["ponto"] = {"linhas": r.linhas, "erro": r.erro}
    else:
        out["ponto"] = {"linhas": 0, "erro": None}
    if pausas:
        itens = list(argus_client.pausas_detalhadas(ini, fim))
        if itens:
            r = ponto.importar_tabela(db, f"API Argus · pausas {dia.strftime('%d/%m')}", tabela_pausas(itens), "Argus (API)")
            out["pausas"] = {"linhas": r.linhas, "erro": r.erro}
    return out


DIAS_RECUPERAR = 7  # o ciclo busca de novo os dias fechados que faltam, até esta distância
_fechados_buscados: set[date] = set()  # dias fechados já buscados neste processo (dia vazio não deixa registro)


def ciclo(db: Session, t: datetime | None = None) -> dict:
    """Rodado periodicamente: operadores, ponto de hoje e (uma vez cada) os dias fechados que faltam."""
    t = t or agora()
    out: dict = {}
    try:
        out["operadores"] = sincronizar_operadores(db)
        db.commit()
        status.registrar(status.OPERADORES, True, f"{out['operadores']['operadores']} operadores do Argus")
    except Exception as e:  # noqa: BLE001
        db.rollback()
        status.registrar(status.OPERADORES, False, f"listarusuarios: {e}")
    try:
        out["hoje"] = importar_ponto(db, t.date())
        # dias fechados que faltam (servidor parado, Argus fora): até 7 dias atrás, cada um uma vez depois de fechado
        out["fechados"] = []
        for n in range(DIAS_RECUPERAR, 0, -1):
            dia = t.date() - timedelta(days=n)
            fechado = db.scalar(select(PontoImportacao.id).where(
                PontoImportacao.tipo == "pausas", PontoImportacao.data_ref == dia,
                PontoImportacao.importado_em >= datetime.combine(dia + timedelta(days=1), time.min)))
            if not fechado and dia not in _fechados_buscados:
                importar_ponto(db, dia)
                db.commit()
                _fechados_buscados.add(dia)
                out["fechados"].append(dia.isoformat())
        db.commit()
        status.registrar(status.PONTO, True, f"ponto de {t.strftime('%d/%m')}: {out['hoje']['ponto']['linhas']} linhas")
    except Exception as e:  # noqa: BLE001
        db.rollback()
        status.registrar(status.PONTO, False, f"ponto pela API: {e}")
    return out
