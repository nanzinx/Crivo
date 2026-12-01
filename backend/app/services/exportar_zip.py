"""Exporta gravações num .zip organizado em pastas: Equipe / Operador / Cliente / Tabulação.

Feito para a monitoria baixar e mandar no BenHub. Junto vai `lista_gravacoes.xlsx` (com a identidade da
BenConsig), com o caminho de cada arquivo no .zip, os dados da ligação, as que ficaram de fora (e por quê) e um link
em cada linha que toca o áudio depois de extraído.

As gravações que não estão no servidor são baixadas do Argus antes (`baixar_faltantes`: algumas ao mesmo tempo, com
prazo e um disjuntor se o Argus começar a falhar). Montar o .zip pode passar dos 30 s do proxy do painel: por isso
ele roda num job (`iniciar_job`), que o painel acompanha até ficar pronto.
"""
import logging
import os
import re
import tempfile
import threading
import time
import unicodedata
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import select

from ..config import settings
from ..database import SessionLocal
from ..models import Avaliacao, Call, Usuario, agora
from . import audio

log = logging.getLogger("exportar_zip")
_PROIBIDOS = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def pasta(nome: str | None, padrao: str) -> str:
    """Nome seguro para pasta/arquivo em Windows, Mac e Linux (mantém acentos)."""
    n = unicodedata.normalize("NFC", (nome or "").strip())
    n = _PROIBIDOS.sub(" ", n)
    n = re.sub(r"\s+", " ", n).strip(" .")
    return (n or padrao)[:60].rstrip(" .") or padrao


def caminho(c: Call) -> str:
    quando = c.data_ligacao.strftime("%Y-%m-%d_%H%M%S") if c.data_ligacao else "sem-data"
    ext = Path(c.caminho_audio or "").suffix.lower() or ".mp3"
    return "/".join([
        pasta(c.grupo_origem, "Sem equipe"),
        pasta(c.operador_nome, "Sem operador"),
        pasta(c.cliente_identificado or c.nome_esperado, "Cliente não identificado"),
        pasta(c.tabulacao_operador, "Sem tabulação"),
        f"{quando}_lig{c.id_ligacao or c.id}{ext}",
    ])


def gerar(destino, calls: list[Call], avals: dict[int, Avaliacao], autor: str | None = None,
          faltas: dict[int, str] | None = None) -> dict:
    """Escreve o .zip em `destino` (arquivo aberto em modo binário). Devolve quantas entraram e quantas não.

    `faltas`: por que cada gravação ficou de fora (de `baixar_faltantes`), para a planilha."""
    from . import exportacoes

    faltas = faltas or {}
    itens = []
    usados: set[str] = set()
    # MP3/WAV já são comprimidos o bastante: guarda sem recomprimir (mais rápido)
    with zipfile.ZipFile(destino, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as z:
        for c in calls:
            a = avals.get(c.avaliacao_id) if c.avaliacao_id else None
            arq = caminho(c)
            existe = audio.no_disco(c)
            if existe:
                n, base = 2, arq
                while arq in usados:  # mesma ligação não se repete, mas por segurança
                    arq = base.replace(".", f"_{n}.", 1) if "." in base else f"{base}_{n}"
                    n += 1
                usados.add(arq)
                try:
                    z.write(c.caminho_audio, arq)
                except FileNotFoundError:  # a limpeza apagou agora há pouco
                    existe = False
            motivo = None if existe else faltas.get(c.id) or _motivo(c)
            itens.append((c, a, arq, existe, motivo))
        z.writestr("lista_gravacoes.xlsx", exportacoes.lista_gravacoes(itens, autor),
                   compress_type=zipfile.ZIP_DEFLATED)
    incluidas = sum(1 for *_, ok, _m in itens if ok)
    return {"incluidas": incluidas, "sem_audio": len(itens) - incluidas}


def _motivo(c: Call) -> str:
    """Por que a gravação não está no .zip, pelo estado do áudio."""
    if not audio.tem_gravacao(c):
        return "sem gravação no servidor"
    e = audio.estado(c)
    if e == audio.INDISPONIVEL:
        return "o Argus não tem esta gravação" if audio.baixavel(c) else "sem gravação no servidor"
    if e == audio.FALHOU:
        return f"falha no download do Argus: {c.audio_erro or 'sem detalhe'}"
    return "não foi baixada do Argus"


# --------------------------------------------------------------------------- baixar as que faltam
DISJUNTOR = 10  # falhas passageiras num mesmo .zip: o Argus está fora, não adianta insistir


def baixar_faltantes(calls: list[Call], usuario: Usuario | None = None, progresso=None,
                     prazo_s: float | None = None) -> dict[int, str]:
    """Baixa do Argus as gravações que ainda não estão no servidor, ZIP_DOWNLOAD_CONCORRENCIA por vez.

    Para depois de ZIP_DOWNLOAD_PRAZO_MINUTOS (o .zip sai com as que deu tempo) ou de DISJUNTOR falhas passageiras
    (o Argus está fora). `progresso(feitas, total)` é chamado a cada gravação.
    Devolve {id da ligação: por que ficou de fora} das que não chegaram.
    """
    faltas: dict[int, str] = {}
    alvo: list[int] = []
    for c in calls:
        e = audio.estado(c)
        if e == audio.DISPONIVEL:
            continue
        if not audio.baixavel(c) or e == audio.INDISPONIVEL:
            faltas[c.id] = _motivo(c)
        else:
            alvo.append(c.id)
    total, feitas = len(alvo), 0
    if progresso:
        progresso(0, total)
    if not alvo:
        return faltas
    uid, nome = (usuario.id, usuario.nome) if usuario else (None, None)
    fim = time.monotonic() + (prazo_s if prazo_s is not None else settings.zip_download_prazo_minutos * 60)
    erros = 0
    trava = threading.Lock()
    parar = threading.Event()

    def um(cid: int) -> tuple[int, str | None]:
        nonlocal erros
        if parar.is_set():
            return cid, f"não baixada: o Argus falhou {DISJUNTOR} vezes e o download foi interrompido"
        if time.monotonic() > fim:
            return cid, f"não baixada: passou do prazo de {settings.zip_download_prazo_minutos} min"
        e = audio.baixar(cid, "zip", uid, nome)
        with SessionLocal() as db:
            c = db.get(Call, cid)
            if e == audio.BAIXANDO:  # outra pessoa está baixando esta agora: espera ela
                e = audio.aguardar(db, c, max(0.0, fim - time.monotonic()))
            if e == audio.DISPONIVEL:
                return cid, None
            if e == audio.FALHOU:
                with trava:
                    erros += 1
                    if erros >= DISJUNTOR:
                        parar.set()
            return cid, _motivo(c)

    with ThreadPoolExecutor(max_workers=max(1, settings.zip_download_concorrencia), thread_name_prefix="zip") as ex:
        for cid, motivo in ex.map(um, alvo):
            feitas += 1
            if motivo:
                faltas[cid] = motivo
            if progresso:
                progresso(feitas, total)
    if parar.is_set():
        log.warning("zip: o Argus falhou %d vezes; %d gravações ficaram de fora", erros, len(faltas))
    return faltas


# --------------------------------------------------------------------------- job (o painel acompanha)
MAX_POR_USUARIO, MAX_TOTAL = 1, 2  # .zip sendo montados ao mesmo tempo (cada um baixa várias gravações do Argus)
GUARDAR = timedelta(hours=1)  # o .zip pronto fica disponível por 1 h (os jobs ficam na memória do processo)
ATIVOS = ("na_fila", "baixando", "compactando")


class Ocupado(Exception):
    """Já há .zip demais sendo montado (vira HTTP 429)."""


@dataclass
class ZipJob:
    ids: list[int]
    dono_id: int | None
    dono_nome: str | None
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: str = "na_fila"  # na_fila | baixando | compactando | pronto | erro
    total: int = 0
    a_baixar: int = 0
    baixadas: int = 0
    incluidas: int = 0
    sem_audio: int = 0
    erro: str | None = None
    arquivo: str | None = None
    nome: str = ""
    criado_em: datetime = field(default_factory=agora)
    concluido_em: datetime | None = None


_jobs: dict[str, ZipJob] = {}
_jobs_lock = threading.Lock()


def _limpar_jobs() -> None:
    """Esquece os jobs terminados há mais de GUARDAR e apaga os arquivos deles."""
    limite = agora() - GUARDAR
    with _jobs_lock:
        velhos = [j for j in _jobs.values() if j.concluido_em and j.concluido_em < limite]
        for j in velhos:
            _jobs.pop(j.id, None)
    for j in velhos:
        if j.arquivo:
            try:
                os.unlink(j.arquivo)
            except OSError:
                pass


def iniciar_job(ids: list[int], usuario: Usuario | None) -> ZipJob:
    """Começa a montar o .zip numa thread. MAX_POR_USUARIO por pessoa e MAX_TOTAL no servidor (senão, Ocupado)."""
    _limpar_jobs()
    uid, nome = (usuario.id, usuario.nome) if usuario else (None, None)
    with _jobs_lock:
        ativos = [j for j in _jobs.values() if j.status in ATIVOS]
        if sum(1 for j in ativos if j.dono_id == uid) >= MAX_POR_USUARIO:
            raise Ocupado("Você já tem um .zip sendo montado. Espere ele terminar para pedir outro.")
        if len(ativos) >= MAX_TOTAL:
            raise Ocupado(f"Já há {MAX_TOTAL} arquivos .zip sendo montados. Tente de novo em alguns minutos.")
        j = ZipJob(ids=list(ids), dono_id=uid, dono_nome=nome, total=len(ids),
                   nome=f"gravacoes_{agora().strftime('%Y-%m-%d_%H%M')}.zip")
        _jobs[j.id] = j
    threading.Thread(target=_rodar, args=(j,), name=f"zip-{j.id[:8]}", daemon=True).start()
    return j


def job(job_id: str) -> ZipJob | None:
    _limpar_jobs()
    with _jobs_lock:
        return _jobs.get(job_id)


def _rodar(j: ZipJob) -> None:
    # só id e nome atravessam para a thread (o usuário da requisição é de outra sessão do banco)
    usuario = SimpleNamespace(id=j.dono_id, nome=j.dono_nome) if j.dono_id or j.dono_nome else None
    try:
        ordem = (Call.grupo_origem, Call.operador_nome, Call.data_ligacao)
        with SessionLocal() as db:
            calls = db.scalars(select(Call).where(Call.id.in_(j.ids)).order_by(*ordem)).all()
            j.status = "baixando"

            def progresso(feitas: int, total: int) -> None:
                j.baixadas, j.a_baixar = feitas, total

            faltas = baixar_faltantes(calls, usuario, progresso)
            j.status = "compactando"
            db.expire_all()  # recarrega o caminho das que acabaram de chegar
            calls = db.scalars(select(Call).where(Call.id.in_(j.ids)).order_by(*ordem)).all()
            aids = [c.avaliacao_id for c in calls if c.avaliacao_id]
            avals = {a.id: a for a in db.scalars(select(Avaliacao).where(Avaliacao.id.in_(aids or [-1])))}
            tmp = tempfile.NamedTemporaryFile(prefix="crivo_", suffix=".zip", delete=False)
            try:
                with tmp:
                    r = gerar(tmp, calls, avals, j.dono_nome, faltas)
            except Exception:
                os.unlink(tmp.name)
                raise
        j.arquivo, j.incluidas, j.sem_audio, j.status = tmp.name, r["incluidas"], r["sem_audio"], "pronto"
        log.info("zip de gravações: %s incluídas, %s sem áudio, por %s", r["incluidas"], r["sem_audio"],
                 j.dono_nome or "acesso local")
    except Exception as e:  # noqa: BLE001
        log.exception("zip de gravações")
        j.status, j.erro = "erro", f"{type(e).__name__}: {e}"[:300]
    finally:
        j.concluido_em = agora()


def serializar_job(j: ZipJob) -> dict:
    return {"id": j.id, "status": j.status, "pronto": j.status == "pronto", "total": j.total,
            "a_baixar": j.a_baixar, "baixadas": j.baixadas, "incluidas": j.incluidas, "sem_audio": j.sem_audio,
            "erro": j.erro, "nome": j.nome, "dono": j.dono_nome, "criado_em": j.criado_em.isoformat(),
            "concluido_em": j.concluido_em.isoformat() if j.concluido_em else None}
