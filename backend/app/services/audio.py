"""Gravação sob demanda: a ingestão não baixa o áudio. Ele é buscado no Argus quando alguém ouve, avalia ou exporta o
.zip, e apagado depois de AUDIO_RETENCAO_HORAS sem acesso (a janela se renova a cada acesso).

Estados (Call.audio_status):
    nao_baixado   o Argus tem a gravação e ela ainda não foi baixada
    baixando      download em andamento (trava `audio_baixando_ate`, que expira sozinha)
    disponivel    arquivo no disco
    falhou        o último download deu erro passageiro (rede, token, Argus fora): dá para tentar de novo
    indisponivel  o Argus não tem a gravação (ou a ligação não tem de onde baixar)
    expirado      apagada pela limpeza depois de N horas sem acesso; baixa de novo ao ouvir

Um processo só (uvicorn sem --workers): a fila em memória (app/worker.py) evita pedidos repetidos e a trava no banco
(UPDATE condicional, como a trava da avaliação) garante um download por vez por ligação entre as threads (fila e .zip).
Cada download fica em `audio_downloads`: quem pediu e por quê (LGPD) e quanto demorou (Saúde).
"""
import logging
import math
import os
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from ..config import settings
from ..database import SessionLocal
from ..models import AudioDownload, Avaliacao, Call, Usuario, agora
from . import argus_client, status

log = logging.getLogger("audio")

NAO_BAIXADO, BAIXANDO, DISPONIVEL = "nao_baixado", "baixando", "disponivel"
FALHOU, INDISPONIVEL, EXPIRADO = "falhou", "indisponivel", "expirado"
ESTADOS = (NAO_BAIXADO, BAIXANDO, DISPONIVEL, FALHOU, INDISPONIVEL, EXPIRADO)
MOTIVOS = ("ouvir", "avaliar", "analisar", "zip", "reprocessar", "tentar_de_novo")

TRAVA = timedelta(seconds=argus_client.TIMEOUT + 30)  # download que passar disso morreu: outro pode tentar
RENOVAR_ACESSO = timedelta(minutes=10)  # o player pede o arquivo várias vezes (Range): grava o acesso no máx. a cada 10 min
TENTAR_DE_NOVO_APOS = timedelta(minutes=5)  # falha passageira: um pedido novo tenta de novo sozinho depois disso
RECENTE = timedelta(minutes=10)  # a limpeza não apaga arquivo escrito há menos que isso
PARCIAL = timedelta(hours=1)  # .part mais velho que isso é de um download que morreu no meio
_NOME_BAIXADO = re.compile(r"^c\d+_id\d+(_pre)?\.\w+$", re.I)  # nome que argus_client.download_gravacao dá

MENSAGENS = {
    NAO_BAIXADO: "A gravação será buscada no Argus ao ouvir.",
    BAIXANDO: "Buscando a gravação no Argus…",
    DISPONIVEL: "Gravação pronta.",
    FALHOU: "Não foi possível baixar a gravação do Argus.",
    INDISPONIVEL: "O Argus não tem esta gravação.",
    EXPIRADO: "A gravação foi apagada do servidor por falta de uso e será buscada de novo no Argus ao ouvir.",
}


# --------------------------------------------------------------------------- estado
def baixavel(c: Call) -> bool:
    """Dá para buscar a gravação no Argus (campanha + ligação)."""
    return bool(c.id_campanha and c.id_ligacao)


def no_disco(c: Call) -> bool:
    return bool(c.caminho_audio) and Path(c.caminho_audio).is_file()


def tem_gravacao(c: Call) -> bool:
    """A ligação tem gravação: registrada (no disco ou no acervo) ou baixável do Argus."""
    return bool(c.caminho_audio) or baixavel(c)


def _trava_ativa(c: Call, now: datetime | None = None) -> bool:
    return c.audio_status == BAIXANDO and c.audio_baixando_ate is not None and c.audio_baixando_ate > (now or agora())


def estado(c: Call, now: datetime | None = None) -> str:
    """Estado efetivo do áudio, conferindo o disco, a fila e a trava (o `audio_status` gravado pode estar velho)."""
    from .. import worker

    if no_disco(c):
        return DISPONIVEL
    if _trava_ativa(c, now) or worker.na_fila(c.id):
        return BAIXANDO
    if not baixavel(c):
        return INDISPONIVEL
    if c.audio_status in (FALHOU, INDISPONIVEL, EXPIRADO):
        return c.audio_status
    return NAO_BAIXADO


def pode_ouvir(c: Call) -> bool:
    """A gravação chega ao player: já está no disco ou pode ser buscada no Argus."""
    return estado(c) != INDISPONIVEL


def apagavel(caminho: str | None) -> bool:
    """Só o que o BenCrivo baixou do Argus: dentro de ARGUS_DOWNLOAD_DIR e nunca o acervo local (RECORDINGS_DIR)."""
    if not caminho:
        return False
    p = Path(caminho)
    if not _dentro(p, Path(settings.argus_download_dir)):
        return False
    return not _dentro(p, Path(settings.recordings_dir)) or bool(_NOME_BAIXADO.match(p.name))


def expira_em(c: Call) -> datetime | None:
    """Quando a limpeza vai apagar o arquivo (None: não está no disco ou é do acervo local, que nunca é apagado)."""
    if not no_disco(c) or not baixavel(c) or not apagavel(c.caminho_audio):
        return None
    base = c.audio_ultimo_acesso_em or c.audio_baixado_em
    return base + timedelta(hours=settings.audio_retencao_horas) if base else None


def descrever(c: Call, now: datetime | None = None) -> dict:
    """O que o painel precisa para mostrar o estado da gravação (player, detalhe da ligação, avaliação)."""
    from .. import worker

    now = now or agora()
    e = estado(c, now)
    iso = lambda d: d.isoformat() if d else None  # noqa: E731
    desde = None
    if e == BAIXANDO:
        desde = worker.na_fila(c.id) or (c.audio_baixando_ate - TRAVA if c.audio_baixando_ate else None)
    msg = MENSAGENS[e]
    if e == INDISPONIVEL and not baixavel(c):
        msg = "Esta ligação não tem gravação." if not c.caminho_audio else "O arquivo da gravação não está no servidor."
    elif e == EXPIRADO:
        msg = (f"A gravação foi apagada do servidor depois de {settings.audio_retencao_horas} h sem uso e será "
               "buscada de novo no Argus ao ouvir.")
    return {
        "estado": e,
        "pronto": e == DISPONIVEL,
        "mensagem": msg,
        "tem_gravacao": tem_gravacao(c),
        "baixavel": baixavel(c),
        "erro": c.audio_erro if e in (FALHOU, INDISPONIVEL) else None,
        "erro_em": iso(c.audio_erro_em) if e in (FALHOU, INDISPONIVEL) else None,
        "pode_tentar_de_novo": e in (FALHOU, INDISPONIVEL) and baixavel(c),
        "baixando_ha_s": max(0, round((now - desde).total_seconds())) if desde else None,
        "baixado_em": iso(c.audio_baixado_em),
        "ultimo_acesso_em": iso(c.audio_ultimo_acesso_em),
        "expira_em": iso(expira_em(c)) if e == DISPONIVEL else None,
        "expirado_em": iso(c.audio_expirado_em) if e == EXPIRADO else None,
        "retencao_horas": settings.audio_retencao_horas,
    }


# --------------------------------------------------------------------------- pedir e baixar
def _quem(usuario: Usuario | None) -> tuple[int | None, str | None]:
    return (usuario.id, usuario.nome) if usuario else (None, None)


def solicitar(db: Session, c: Call, motivo: str = "ouvir", usuario: Usuario | None = None,
              tentar_de_novo: bool = False, baixar_de_novo: bool = False) -> str:
    """Pede o download (sem esperar), se a gravação ainda não está no disco. Devolve o estado depois do pedido.

    Falha passageira só é tentada de novo depois de TENTAR_DE_NOVO_APOS (ou com `tentar_de_novo`); gravação que o
    Argus não tem, só com `tentar_de_novo`. `baixar_de_novo` baixa mesmo que o arquivo exista (ex.: corrompido).
    """
    from .. import worker

    e = estado(c)
    if not baixavel(c) or e == BAIXANDO:
        return e
    if e == DISPONIVEL and not baixar_de_novo:
        return e
    if not (tentar_de_novo or baixar_de_novo):
        if e == INDISPONIVEL:
            return e
        if e == FALHOU and c.audio_erro_em and agora() - c.audio_erro_em < TENTAR_DE_NOVO_APOS:
            return e
    uid, nome = _quem(usuario)
    worker.enqueue(c.id, force=baixar_de_novo, motivo=motivo, usuario_id=uid, usuario_nome=nome)
    return BAIXANDO


def reservar(db: Session, c: Call, forcar: bool = False) -> bool:
    """Trava atômica do download (UPDATE condicional): só pega se ninguém estiver baixando (ou a trava venceu).

    Sem `forcar`, só pega se nada mudou desde que a ligação foi lida: se outra thread acabou de baixar, não baixa de novo.
    """
    now = agora()
    livre = or_(Call.audio_status.is_(None), Call.audio_status != BAIXANDO, Call.audio_baixando_ate.is_(None),
                Call.audio_baixando_ate < now)
    conds = [Call.id == c.id, livre]
    if not forcar:
        conds.append(Call.audio_status.is_(None) if c.audio_status is None else Call.audio_status == c.audio_status)
        conds.append(Call.audio_baixado_em.is_(None) if c.audio_baixado_em is None
                     else Call.audio_baixado_em == c.audio_baixado_em)
    r = db.execute(update(Call).where(*conds).values(audio_status=BAIXANDO, audio_baixando_ate=now + TRAVA)
                   .execution_options(synchronize_session=False))
    db.commit()
    db.refresh(c)
    return r.rowcount == 1


def classificar_erro(e: Exception) -> tuple[str, str]:
    """(estado, mensagem): o Argus não tem a gravação -> indisponível; o resto (rede, token, Argus fora) -> falhou."""
    msg = (str(e) or type(e).__name__).strip()
    if isinstance(e, argus_client.GravacaoInexistente):
        return INDISPONIVEL, f"O Argus não tem esta gravação ({msg[:300]})."
    if isinstance(e, argus_client.ArgusError):
        return FALHOU, msg[:500]
    return FALHOU, f"{type(e).__name__}: {msg}"[:500]


def baixar(call_id: int, motivo: str = "ouvir", usuario_id: int | None = None, usuario_nome: str | None = None,
           forcar: bool = False) -> str:
    """Baixa a gravação agora (bloqueia até o Argus responder). Devolve o estado final.

    Usa a própria sessão (roda nas threads da fila e do .zip). Se outra thread já está baixando, não baixa:
    devolve `baixando` (use `aguardar`). A análise local do áudio roda no primeiro download e fica salva.
    """
    from . import analise_audio, avaliacoes, pipeline

    with SessionLocal() as db:
        c = db.get(Call, call_id)
        if c is None:
            return INDISPONIVEL
        if not baixavel(c):
            return estado(c)
        if not forcar and no_disco(c):
            return DISPONIVEL
        if not reservar(db, c, forcar):
            return BAIXANDO
        reg = AudioDownload(call_id=c.id, iniciado_em=agora(), motivo=(motivo or "ouvir")[:20], usuario_id=usuario_id,
                            usuario_nome=(usuario_nome or None) and usuario_nome[:80])
        t0 = time.monotonic()
        try:
            caminho = argus_client.download_gravacao(c.id_campanha, c.id_ligacao)
        except Exception as e:  # noqa: BLE001 - qualquer falha vira estado + mensagem para quem pediu
            novo, msg = classificar_erro(e)
            now = agora()
            # baixar de novo que falhou: o arquivo antigo continua valendo
            c.audio_status = DISPONIVEL if no_disco(c) else novo
            c.audio_erro, c.audio_erro_em, c.audio_baixando_ate = msg, now, None
            reg.ok, reg.resultado, reg.erro = False, novo, msg
            reg.segundos, reg.concluido_em = round(time.monotonic() - t0, 2), now
            db.add(reg)
            db.commit()
            log.warning("download da gravação da ligação %s falhou (%s): %s", c.id, novo, msg)
            status.registrar(status.DOWNLOAD, novo != FALHOU, f"Ligação #{c.id}: {msg}", db=db)
            return c.audio_status
        now = agora()
        segundos = round(time.monotonic() - t0, 2)
        c.caminho_audio = str(caminho)
        c.audio_status, c.audio_baixado_em, c.audio_ultimo_acesso_em = DISPONIVEL, now, now
        c.audio_baixando_ate = c.audio_erro = c.audio_erro_em = c.audio_expirado_em = None
        if not c.duracao_segundos:
            c.duracao_segundos = pipeline.duracao_audio(c.caminho_audio)
        if c.status in (avaliacoes.PENDENTE, avaliacoes.ERRO):
            c.status = avaliacoes.PENDENTE_AVALIACAO
        if c.erro and c.erro.startswith("download"):
            c.erro = None
        try:
            tamanho = os.path.getsize(caminho)
        except OSError:
            tamanho = None
        reg.ok, reg.resultado, reg.bytes, reg.segundos, reg.concluido_em = True, DISPONIVEL, tamanho, segundos, now
        db.add(reg)
        db.commit()
        status.registrar(status.DOWNLOAD, True, f"Ligação #{c.id} em {segundos:.1f} s", db=db)
        # fala por lado e bip de caixa postal: uma vez só (fica salva quando o arquivo é apagado);
        # baixar de novo refaz só se a análise anterior falhou (arquivo corrompido)
        try:
            analise_audio.analisar_ligacao(db, c, forcar=forcar and bool((c.analise_audio or {}).get("erro")))
            db.commit()
        except Exception:  # noqa: BLE001
            log.exception("análise do áudio da ligação %s", c.id)
            db.rollback()
        return DISPONIVEL


def aguardar(db: Session, c: Call, segundos: float) -> str:
    """Espera (no máx. `segundos`) o download em andamento terminar. Devolve o estado ao fim da espera."""
    fim = time.monotonic() + segundos
    while True:
        db.refresh(c)
        e = estado(c)
        if e != BAIXANDO or time.monotonic() >= fim:
            return e
        time.sleep(0.2)


def tocar_acesso(db: Session, c: Call) -> bool:
    """Registra que a gravação foi usada (a retenção conta daqui). No máx. a cada RENOVAR_ACESSO, e só se o arquivo
    ainda for o mesmo: se a limpeza acabou de apagar, não "ressuscita" o estado."""
    if not c.caminho_audio:
        return False
    now = agora()
    r = db.execute(update(Call).where(
        Call.id == c.id, Call.caminho_audio == c.caminho_audio,
        or_(Call.audio_ultimo_acesso_em.is_(None), Call.audio_ultimo_acesso_em < now - RENOVAR_ACESSO))
        .values(audio_ultimo_acesso_em=now).execution_options(synchronize_session=False))
    db.commit()
    if r.rowcount:
        db.refresh(c)
    return bool(r.rowcount)


# --------------------------------------------------------------------------- limpeza
def _dentro(p: Path, pasta: Path) -> bool:
    try:
        p.resolve().relative_to(pasta.resolve())
        return True
    except (ValueError, OSError):
        return False


def pastas_sobrepostas() -> bool:
    """ARGUS_DOWNLOAD_DIR e RECORDINGS_DIR são a mesma pasta (ou uma dentro da outra)."""
    a, r = Path(settings.argus_download_dir), Path(settings.recordings_dir)
    return _dentro(a, r) or _dentro(r, a)


def limpar(now: datetime | None = None) -> dict:
    """Apaga as gravações baixadas do Argus sem acesso há AUDIO_RETENCAO_HORAS (voltam a ser baixadas ao ouvir).

    Só apaga dentro de ARGUS_DOWNLOAD_DIR, nunca o acervo local. Pula: o que está na fila de download, a ligação que
    uma monitora está avaliando (rascunho com trava ativa) e arquivo escrito há menos de 10 min. Primeiro marca a
    ligação como expirada (UPDATE condicional: quem acabou de ouvir ganha), depois apaga o arquivo.
    Também apaga arquivos órfãos (sem ligação; nunca se as pastas se sobrepõem) e `.part` de downloads que morreram.
    """
    from .. import worker

    now = now or agora()
    retencao = timedelta(hours=settings.audio_retencao_horas)
    limite = now - retencao
    res = {"apagadas": 0, "orfaos": 0, "parciais": 0, "puladas": 0, "erros": 0, "bytes": 0}
    pasta = Path(settings.argus_download_dir)
    ultimo = func.coalesce(Call.audio_ultimo_acesso_em, Call.audio_baixado_em)
    with SessionLocal() as db:
        travadas = set(db.scalars(select(Avaliacao.call_id).where(Avaliacao.status == "rascunho",
                                                                  Avaliacao.trava_ate > now)))
        candidatas = db.scalars(select(Call).where(Call.audio_status == DISPONIVEL, Call.caminho_audio.is_not(None),
                                                   or_(ultimo.is_(None), ultimo < limite))).all()
        for c in candidatas:
            if not baixavel(c) or not apagavel(c.caminho_audio):
                continue  # acervo local ou sem como baixar de novo: nunca apaga
            if c.id in travadas or worker.na_fila(c.id):
                res["puladas"] += 1
                continue
            p = Path(c.caminho_audio)
            try:
                st = p.stat()
            except OSError:
                st = None
            if st:
                escrito = datetime.fromtimestamp(st.st_mtime)
                if now - escrito < RECENTE or (c.audio_ultimo_acesso_em is None and c.audio_baixado_em is None
                                               and escrito > limite):
                    res["puladas"] += 1
                    continue
            r = db.execute(update(Call).where(
                Call.id == c.id, Call.audio_status == DISPONIVEL, Call.caminho_audio == c.caminho_audio,
                or_(ultimo.is_(None), ultimo < limite))
                .values(audio_status=EXPIRADO, audio_expirado_em=now, caminho_audio=None)
                .execution_options(synchronize_session=False))
            db.commit()
            if r.rowcount != 1:  # alguém ouviu agora há pouco
                res["puladas"] += 1
                continue
            try:
                p.unlink(missing_ok=True)
                res["apagadas"] += 1
                res["bytes"] += st.st_size if st else 0
            except OSError as e:  # Windows: arquivo aberto. Vira órfão e sai no próximo ciclo
                log.warning("não apagou %s: %s", p, e)
                res["erros"] += 1

        referenciados = {str(Path(x).resolve()) for x in
                         db.scalars(select(Call.caminho_audio).where(Call.caminho_audio.is_not(None)))}
    if pasta.is_dir():
        orfaos_ok = not pastas_sobrepostas()
        for f in pasta.iterdir():
            try:
                if not f.is_file():
                    continue
                st = f.stat()
                idade = now - datetime.fromtimestamp(st.st_mtime)
                if f.name.endswith(".part"):
                    if idade > PARCIAL:
                        f.unlink(missing_ok=True)
                        res["parciais"] += 1
                    continue
                if (orfaos_ok and _NOME_BAIXADO.match(f.name) and idade > max(RECENTE, retencao)
                        and str(f.resolve()) not in referenciados):
                    f.unlink(missing_ok=True)
                    res["orfaos"] += 1
                    res["bytes"] += st.st_size
            except OSError as e:
                log.warning("limpeza: %s: %s", f, e)
                res["erros"] += 1
    detalhe = (f"{res['apagadas']} gravação(ões) apagada(s) depois de {settings.audio_retencao_horas} h sem uso, "
               f"{res['orfaos']} arquivo(s) órfão(s), {res['parciais']} download(s) incompleto(s); "
               f"{res['bytes'] / 1_048_576:.1f} MB liberados")
    if res["puladas"]:
        detalhe += f"; {res['puladas']} em uso ficaram para depois"
    if res["erros"]:
        detalhe += f"; {res['erros']} não puderam ser apagados agora (em uso)"
    status.registrar(status.LIMPEZA_AUDIO, True, detalhe)
    if res["apagadas"] or res["orfaos"] or res["parciais"]:
        log.info("limpeza de áudio: %s", detalhe)
    return res


# --------------------------------------------------------------------------- saúde
def _percentil(valores: list[float], p: float) -> float | None:
    """Percentil pelo posto mais próximo (sem interpolar): p95 de 20 downloads = o 19º mais lento."""
    if not valores:
        return None
    v = sorted(valores)
    return round(v[max(0, math.ceil(p / 100 * len(v)) - 1)], 1)


def resumo(db: Session, now: datetime | None = None) -> dict:
    """Bloco `audio` da Saúde: estados, disco, tempos de download (p50/p95) e os últimos downloads com quem pediu."""
    now = now or agora()
    por_estado = dict(db.execute(select(Call.audio_status, func.count()).where(Call.audio_status.is_not(None))
                                 .group_by(Call.audio_status)).all())
    arquivos = tamanho = 0
    pasta = Path(settings.argus_download_dir)
    if pasta.is_dir():
        for f in os.scandir(pasta):
            try:
                if f.is_file() and not f.name.endswith(".part"):
                    arquivos += 1
                    tamanho += f.stat().st_size
            except OSError:
                continue
    ok7 = db.scalars(select(AudioDownload.segundos).where(
        AudioDownload.ok.is_(True), AudioDownload.segundos.is_not(None),
        AudioDownload.iniciado_em >= now - timedelta(days=7))).all()
    ok24 = db.scalars(select(AudioDownload.segundos).where(
        AudioDownload.ok.is_(True), AudioDownload.segundos.is_not(None),
        AudioDownload.iniciado_em >= now - timedelta(hours=24))).all()
    por_resultado_24h = dict(db.execute(select(AudioDownload.resultado, func.count())
                                        .where(AudioDownload.iniciado_em >= now - timedelta(hours=24))
                                        .group_by(AudioDownload.resultado)).all())
    recentes_2h = db.scalars(select(AudioDownload).where(AudioDownload.iniciado_em >= now - timedelta(hours=2))
                             .order_by(AudioDownload.id.desc())).all()
    ultimos = db.execute(select(AudioDownload, Call.id_ligacao).join(Call, Call.id == AudioDownload.call_id)
                         .order_by(AudioDownload.id.desc()).limit(10)).all()
    iso = lambda d: d.isoformat() if d else None  # noqa: E731
    return {
        "retencao_horas": settings.audio_retencao_horas,
        "por_estado": {e: por_estado.get(e, 0) for e in ESTADOS},
        "no_disco": {"arquivos": arquivos, "bytes": tamanho, "pasta": str(pasta)},
        "downloads": {
            "n_7d": len(ok7),
            "p50_s": _percentil(ok7, 50),
            "p95_s": _percentil(ok7, 95),
            "max_s": round(max(ok7), 1) if ok7 else None,
            "n_24h": sum(por_resultado_24h.values()),
            "p95_24h_s": _percentil(ok24, 95),
            "n_ok_24h": len(ok24),
            "falhas_24h": por_resultado_24h.get(FALHOU, 0),
            "indisponiveis_24h": por_resultado_24h.get(INDISPONIVEL, 0),
            "tentativas_2h": len(recentes_2h),
            "falhas_2h": sum(1 for d in recentes_2h if d.resultado == FALHOU),
            "ultimo_erro": next((d.erro for d in recentes_2h if d.resultado == FALHOU), None),
            "ultimos": [{"call_id": d.call_id, "id_ligacao": lig, "em": iso(d.iniciado_em), "segundos": d.segundos,
                         "bytes": d.bytes, "ok": d.ok, "resultado": d.resultado, "motivo": d.motivo,
                         "usuario": d.usuario_nome, "erro": d.erro} for d, lig in ultimos],
        },
    }
