from datetime import date, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import worker
from ..database import get_db
from ..models import Call, agora
from ..services import audio, equipes, local_ingestor, pipeline, sincronizador, status
from .auth import escopo_equipe

router = APIRouter(prefix="/api/v1/sync", tags=["sync"])


@router.post("/local")
def sync_local(limit: int | None = None, db: Session = Depends(get_db)):
    """Importa a pasta de gravações + CSV de escuta + HTML legado e CRUZA com o relatório da discadora."""
    try:
        folder = local_ingestor.import_folder(db, limit=limit)
        csv_ = local_ingestor.import_legacy_csv(db)
        html_ = local_ingestor.import_legacy_html(db)
        cruz = local_ingestor.import_cruzar_dados(db)
        ident = pipeline.revalidar_identidades(db)
    except Exception as e:
        db.rollback()
        status.registrar(status.IMPORTACAO, False, f"{type(e).__name__}: {e}")
        raise HTTPException(500, f"Falha na importação: {e}")
    status.registrar(status.IMPORTACAO, True,
                     f"{folder.get('novas', 0)} novas, {folder.get('vinculadas', 0)} vinculadas")
    status.registrar(status.CRUZAMENTO, "erro" not in cruz,
                     cruz.get("erro") or f"{cruz['linhas_enriquecidas']} linhas cruzadas")
    return {"pasta": folder, "csv": csv_, "html": html_, "cruzamento": cruz, "identidades_revalidadas": ident}


@router.post("/cruzar")
async def sync_cruzar(arquivo: UploadFile | None = File(None), db: Session = Depends(get_db)):
    """Cruza o relatório detalhado da discadora. Envie o CSV (upload) ou use o caminho CRUZAR_CSV do .env."""
    conteudo = await arquivo.read() if arquivo else None
    res = local_ingestor.import_cruzar_dados(db, conteudo=conteudo)
    status.registrar(status.CRUZAMENTO, "erro" not in res,
                     res.get("erro") or f"{res['linhas_enriquecidas']} linhas cruzadas")
    if "erro" in res and arquivo:
        raise HTTPException(400, res["erro"])
    return res


@router.post("/discadora-pasta")
def sync_discadora_pasta(db: Session = Depends(get_db)):
    """Roda agora a importação da pasta vigiada (DISCADORA_CSV_DIR) com o relatório da discadora."""
    res = local_ingestor.importar_pasta_discadora(db)
    if res["arquivos"]:
        status.registrar(status.CRUZAMENTO, res["erros"] == 0,
                         f"Pasta da discadora: {res['importados']} importado(s), {res['erros']} com erro")
    return res


_recuperando = __import__("threading").Lock()  # uma recuperação de período por vez


@router.post("/argus")
def sync_argus(data_inicio: date | None = None, data_fim: date | None = None, ultimos_minutos: int | None = None):
    """Polling/backfill via /report/ligacoesdetalhadas (janelas de até 7 dias por consulta).

    As ligações entram direto na fila de avaliação; a gravação é baixada do Argus quando alguém ouve ou avalia.
    Período de mais de 1 dia: roda em segundo plano (o painel corta requisições longas) e o resultado aparece na
    Saúde do sistema ("Sincronização manual")."""
    if data_inicio and (data_fim or date.today()) > data_inicio:
        import threading
        fim = data_fim or date.today()
        if _recuperando.locked():
            return {"ok": True, "em_segundo_plano": True, "ligacoes": 0, "aviso": "Já há uma recuperação em andamento."}

        def _rodar():
            with _recuperando:
                sincronizador.sincronizar(None, data_inicio, fim)
        threading.Thread(target=_rodar, daemon=True, name="recuperar-periodo").start()
        return {"ok": True, "em_segundo_plano": True, "ligacoes": 0, "dias": (fim - data_inicio).days + 1}
    res = sincronizador.sincronizar(ultimos_minutos, data_inicio, data_fim)
    if not res["ok"]:
        code = 400 if "ARGUS_CAMPAIGN_IDS" in res.get("erro", "") else 502
        raise HTTPException(code, f"Falha Argus: {res['erro']}")
    return res


@router.post("/operadores")
def sync_operadores(db: Session = Depends(get_db)):
    """Atualiza agora operadores, ramais, equipes e supervisores a partir da API do Argus."""
    from ..services import argus_client, argus_operacao

    try:
        r = argus_operacao.sincronizar_operadores(db)
    except argus_client.ArgusError as e:
        status.registrar(status.OPERADORES, False, str(e))
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001 - rede/HTTP
        status.registrar(status.OPERADORES, False, str(e))
        raise HTTPException(502, f"Argus indisponível: {e}")
    db.commit()
    status.registrar(status.OPERADORES, True, f"{r['operadores']} operadores do Argus")
    return r


@router.post("/ponto")
def sync_ponto(data: date, pausas: bool = True, db: Session = Depends(get_db)):
    """Busca agora no Argus o ponto (e as pausas) de um dia."""
    from ..services import argus_client, argus_operacao

    try:
        r = argus_operacao.importar_ponto(db, data, pausas)
    except argus_client.ArgusError as e:
        db.rollback()
        status.registrar(status.PONTO, False, str(e))
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001
        db.rollback()
        status.registrar(status.PONTO, False, str(e))
        raise HTTPException(502, f"Argus indisponível: {e}")
    db.commit()
    status.registrar(status.PONTO, True, f"ponto de {data.strftime('%d/%m')} pela API")
    return r


@router.post("/process")
def tentar_falhas_de_novo(request: Request, horas: int = Query(24, ge=1, le=24 * 30), limit: int = Query(500, ge=1, le=5000),
                          db: Session = Depends(get_db)):
    """Tenta de novo baixar as gravações cujo download falhou nas últimas `horas` (rede, token, Argus fora do ar).

    Não baixa as demais: a gravação é buscada no Argus sob demanda (ouvir, avaliar, .zip)."""
    u = getattr(request.state, "usuario", None)
    calls = db.scalars(select(Call).where(Call.audio_status == audio.FALHOU, Call.audio_erro_em >= agora() - timedelta(hours=horas))
                       .order_by(Call.audio_erro_em.desc()).limit(limit)).all()
    n = sum(worker.enqueue(c.id, motivo="tentar_de_novo", usuario_id=u.id if u else None, usuario_nome=u.nome if u else None)
            for c in calls if audio.baixavel(c))
    return {"enfileiradas": n}


@router.post("/reprocess/{call_id}")
def reprocess(call_id: int, request: Request, db: Session = Depends(get_db), grupos=Depends(escopo_equipe)):
    """Baixa a gravação de novo do Argus (ex.: arquivo corrompido ou falha no download). Não desfaz a avaliação."""
    c = db.get(Call, call_id)
    if not c or not equipes.no_escopo(c, grupos):
        raise HTTPException(404, "Ligação não encontrada")
    if not audio.baixavel(c):
        raise HTTPException(409, "Esta ligação não tem gravação no Argus para baixar de novo.")
    u = getattr(request.state, "usuario", None)
    return {"enfileirada": worker.enqueue(c.id, force=True, motivo="reprocessar", usuario_id=u.id if u else None,
                                          usuario_nome=u.nome if u else None)}


@router.get("/status")
def fila_status():
    return {"fila": worker.queue_size()}
