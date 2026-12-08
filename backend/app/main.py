import asyncio
import time
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from . import worker
from .api import (auth, avaliacoes, calls, configuracao, desempenho, eventos, monitoramento, notificacoes, operadores,
                  planos, ponto, saude, supervisao, sync, tabulacoes, webhooks)
from .config import settings
from .database import init_db
from .services import argus_client, sincronizador

log = logging.getLogger("crivo")


async def _poll_argus():
    """Fallback: periodicamente busca as ligações recentes (cobre falhas de webhook).

    Roda em thread para não bloquear a API (o cliente Argus é síncrono, timeout de 120 s).
    Sucesso e falha ficam registrados em /api/v1/saude.
    """
    intervalo = max(1, settings.argus_poll_minutos) * 60
    await asyncio.sleep(5)  # a primeira já ao subir: traz o dia de hoje inteiro (o que entrou com o servidor parado)
    while True:
        try:
            await asyncio.to_thread(sincronizador.sincronizar_recentes, settings.argus_poll_minutos * 3)
        except Exception:  # pragma: no cover - sincronizar já registra a falha
            log.exception("polling Argus")
        await asyncio.sleep(intervalo)


async def _operacao_argus():
    """Com ARGUS_TOKEN: operadores/equipes e ponto (entrada/saída e pausas) pela API, sem planilha."""
    from .database import SessionLocal
    from .services import argus_operacao

    def _rodar():
        with SessionLocal() as db:
            argus_operacao.ciclo(db)

    while True:
        try:
            await asyncio.to_thread(_rodar)
        except Exception:  # pragma: no cover - o ciclo já registra a falha na Saúde
            log.exception("operação Argus (operadores e ponto)")
        await asyncio.sleep(max(5, settings.argus_ponto_minutos) * 60)


async def _pasta_discadora():
    """Pasta vigiada com o relatório detalhado da discadora (quem desligou). Temporário até a API do Argus expor."""
    from .database import SessionLocal
    from .services import local_ingestor, status

    def _rodar():
        with SessionLocal() as db:
            return local_ingestor.importar_pasta_discadora(db)

    while True:
        try:
            r = await asyncio.to_thread(_rodar)
            if r["arquivos"]:
                linhas = sum(d.get("linhas_enriquecidas", 0) for d in r["detalhes"])
                status.registrar(status.CRUZAMENTO, r["erros"] == 0,
                                 f"Pasta da discadora: {r['importados']} arquivo(s) importado(s), "
                                 f"{linhas} linhas cruzadas, {r['erros']} com erro")
        except Exception as e:  # pragma: no cover
            log.exception("pasta da discadora")
            status.registrar(status.CRUZAMENTO, False, f"Pasta da discadora: {type(e).__name__}: {e}")
        await asyncio.sleep(max(1, settings.discadora_csv_minutos) * 60)


async def _limpar_audio():
    """Apaga as gravações baixadas do Argus sem acesso há AUDIO_RETENCAO_HORAS (voltam a ser baixadas ao ouvir)."""
    from .services import audio, status

    await asyncio.sleep(60)  # deixa o servidor subir antes da primeira limpeza
    while True:
        try:
            await asyncio.to_thread(audio.limpar)
        except Exception as e:  # pragma: no cover
            log.exception("limpeza de áudio")
            status.registrar(status.LIMPEZA_AUDIO, False, f"{type(e).__name__}: {e}")
        await asyncio.sleep(max(1, settings.audio_limpeza_minutos) * 60)


def _ciclo_monitoramento() -> None:
    """Avalia os alertas e, na hora certa, gera e envia o relatório do dia."""
    from .database import SessionLocal
    from .models import agora
    from .services import alertas, relatorio

    with SessionLocal() as db:
        alertas.avaliar(db)
        t = agora()
        if relatorio.deve_gerar(t, relatorio.ultimo_gerado(db)):
            relatorio.enviar(db, relatorio.gerar(db, t.date()))
    _gerar_apontamentos()


def _gerar_apontamentos() -> None:
    """Apontamentos automáticos: hoje (só ponto e avaliação, o dia está aberto) e ontem (tudo). Cada dia em sessão própria."""
    from datetime import timedelta

    from .database import SessionLocal
    from .models import agora
    from .services import eventos

    hoje = agora().date()
    for dia, parcial in ((hoje, True), (hoje - timedelta(days=1), False)):
        try:
            with SessionLocal() as db:
                eventos.gerar_automaticos(db, dia, parcial=parcial)
                db.commit()
        except Exception:  # pragma: no cover - um dia com problema não pode travar o monitoramento
            log.exception("apontamentos automáticos de %s", dia)


async def _monitorar():
    while True:
        await asyncio.sleep(max(1, settings.alerta_intervalo_minutos) * 60)
        try:
            await asyncio.to_thread(_ciclo_monitoramento)
        except Exception:  # pragma: no cover
            log.exception("monitoramento (alertas/relatório)")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    worker.start()
    task = asyncio.create_task(_poll_argus()) if settings.argus_token else None  # sem ARGUS_CAMPAIGN_IDS: todas as ativas
    monitor = asyncio.create_task(_monitorar())
    operacao = asyncio.create_task(_operacao_argus()) if settings.argus_token and settings.argus_ponto_automatico else None
    pasta = asyncio.create_task(_pasta_discadora())
    limpeza = asyncio.create_task(_limpar_audio())
    yield
    monitor.cancel()
    pasta.cancel()
    limpeza.cancel()
    if operacao:
        operacao.cancel()
    if task:
        task.cancel()


app = FastAPI(title="BenCrivo", description="BenCrivo (BenConsig): monitoria de qualidade das ligações, tabulação do Argus × monitoria humana",
              version="0.4.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_methods=["*"], allow_headers=["*"])
app.add_middleware(GZipMiddleware, minimum_size=1024)  # JSON das listas e do Desempenho chega bem menor (ngrok)


@app.middleware("http")
async def _tempo(request: Request, call_next):
    """Mede cada requisição; as lentas (> 2 s) ficam na Saúde do sistema para achar o gargalo."""
    t0 = time.perf_counter()
    resposta = await call_next(request)
    seg = time.perf_counter() - t0
    if seg > 2 and request.url.path.startswith("/api/"):
        from .services import status as _status
        _status.lenta(request.method, request.url.path, seg)
        log.warning("requisição lenta: %s %s %.1fs", request.method, request.url.path, seg)
    return resposta
protegido = [Depends(auth.exigir_login)]  # o webhook do Argus usa segredo próprio; /health fica aberto
so_sistema = [*protegido, Depends(auth.exigir_sistema)]  # alertas, relatórios e saúde: admin e leitura
app.include_router(auth.router)
app.include_router(calls.router, dependencies=protegido)
app.include_router(webhooks.router)
app.include_router(sync.router, dependencies=protegido)
app.include_router(saude.router, dependencies=so_sistema)
app.include_router(tabulacoes.router, dependencies=protegido)
app.include_router(monitoramento.router, dependencies=so_sistema)
app.include_router(notificacoes.router, dependencies=protegido)
app.include_router(avaliacoes.router, dependencies=protegido)
app.include_router(supervisao.router, dependencies=protegido)
app.include_router(ponto.router, dependencies=protegido)
app.include_router(operadores.router, dependencies=protegido)
app.include_router(configuracao.router, dependencies=protegido)
app.include_router(eventos.router, dependencies=protegido)
app.include_router(planos.router, dependencies=protegido)
app.include_router(desempenho.router, dependencies=protegido)


@app.get("/health")
def health():
    return {"ok": True, "argus": bool(settings.argus_token)}
