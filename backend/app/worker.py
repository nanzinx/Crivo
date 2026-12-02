"""Fila em processo (threads) que baixa as gravações do Argus sob demanda (ver services/audio.py).

Um pedido por ligação: pedir de novo enquanto ela está na fila (ou baixando) não duplica o download.
Troque por Celery/Redis ao escalar para mais de um processo.
"""
import logging
import queue
import threading
from datetime import datetime

from .models import agora

log = logging.getLogger("worker")
_q: "queue.Queue[tuple[int, bool, str, int | None, str | None]]" = queue.Queue()
_queued: dict[int, datetime] = {}  # ligação -> quando entrou na fila (sai quando o download termina)
_lock = threading.Lock()
_iniciado = False


def enqueue(call_id: int, force: bool = False, motivo: str = "ouvir", usuario_id: int | None = None,
            usuario_nome: str | None = None) -> bool:
    """Põe o download na fila. `force`: baixa de novo mesmo que o arquivo exista. `motivo` e o usuário vão para o
    registro do download (quem pediu e por quê). Devolve False se a ligação já estava na fila."""
    with _lock:
        if call_id in _queued:
            return False
        _queued[call_id] = agora()
    _q.put((call_id, force, motivo, usuario_id, usuario_nome))
    return True


def na_fila(call_id: int) -> datetime | None:
    """Quando a ligação entrou na fila, se ainda está nela (esperando ou baixando)."""
    with _lock:
        return _queued.get(call_id)


def queue_size() -> int:
    return _q.qsize()


def _run():
    from .services import audio

    while True:
        cid, force, motivo, uid, nome = _q.get()
        try:
            audio.baixar(cid, motivo, uid, nome, forcar=force)
        except Exception:
            log.exception("falha ao baixar a gravação da ligação %s", cid)
        finally:
            with _lock:
                _queued.pop(cid, None)
            _q.task_done()


def start(n_threads: int = 2):
    """Sobe as threads da fila (uma vez por processo)."""
    global _iniciado
    with _lock:
        if _iniciado:
            return
        _iniciado = True
    for i in range(n_threads):
        threading.Thread(target=_run, name=f"worker-{i}", daemon=True).start()
