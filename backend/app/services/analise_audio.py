"""Análise local do áudio da ligação, sem IA e sem custo: ajuda a monitora a saber se o cliente estava na linha.

Com a gravação em estéreo separando as pontas (ARGUS_AUDIO_CHANNELS=3), operador e cliente ficam em canais
diferentes. Para cada lado medimos:
- **fala**: trechos claramente acima do ruído de fundo (estalos isolados não contam);
- **som de linha**: o ruído de fundo. Silêncio digital (≈ -70 dBFS ou menos) = ninguém do outro lado;
  ruído de ambiente com a linha aberta = tem alguém (ou algo) ali, mesmo calado;
- **bip**: tom puro e estável entre 600 Hz e 2,5 kHz por 0,25 a 2,5 s (o bip da caixa postal). O tom de
  chamada brasileiro (425 Hz) fica de fora.

O resultado vira uma SUGESTÃO para a monitora (nunca o resultado da ligação) e as ondas de cada lado, para o
player. Tudo é conservador: na dúvida, "inconclusivo".
"""
import logging
from pathlib import Path

from ..config import settings

log = logging.getLogger("analise_audio")

TAXA = 8000  # telefonia: 8 kHz basta
QUADRO = 240  # 30 ms
MAX_SEGUNDOS = 30 * 60
PICOS = 400  # pontos da onda desenhada no player
SILENCIO_DIGITAL_DB = -68.0  # abaixo disso o "ruído" é zero digital: não há linha aberta
FALA_MIN_S = 1.0  # menos que isso de fala não conta como "falou"
VERSAO = 2
SEM_CONTATO = {"LIGACAO_MUDA", "CAIXA_POSTAL", "MUDA_OU_CAIXA"}  # códigos de tabulação "sem conversa"


def carregar(path: str):
    """Devolve (amostras int16 [n, canais], canais). PyAV (FFmpeg embutido), reamostrado a 8 kHz."""
    import av
    import numpy as np

    with av.open(str(path)) as cont:
        stream = next(s for s in cont.streams if s.type == "audio")
        canais = min(2, stream.codec_context.channels or 1)
        res = av.AudioResampler(format="s16", layout="stereo" if canais == 2 else "mono", rate=TAXA)
        partes, total = [], 0
        for frame in cont.decode(stream):
            for f in res.resample(frame):
                partes.append(f.to_ndarray().reshape(-1, canais))
                total += len(partes[-1])
            if total > MAX_SEGUNDOS * TAXA:
                break
        for f in res.resample(None):
            partes.append(f.to_ndarray().reshape(-1, canais))
    if not partes:
        raise ValueError("áudio sem amostras")
    return np.concatenate(partes), canais


def _db(x):
    """Nível (dBFS) por quadro de 30 ms."""
    import numpy as np

    n = len(x) // QUADRO
    if n == 0:
        return np.zeros(0)
    q = x[: n * QUADRO].astype(np.float64).reshape(n, QUADRO)
    return 20 * np.log10(np.sqrt((q ** 2).mean(axis=1)) / 32768 + 1e-9)


def _ruido(db) -> float | None:
    """Ruído de fundo: percentil 10 só dos quadros com algum som (o zero digital não conta)."""
    import numpy as np

    com_som = db[db > SILENCIO_DIGITAL_DB]
    return float(np.percentile(com_som, 10)) if len(com_som) else None


def _fala(db):
    """Quadros com fala: acima do ruído de fundo + 10 dB (limiar preso entre -55 e -40 dBFS), sem estalos."""
    import numpy as np

    if not len(db):
        return np.zeros(0, dtype=bool)
    ruido = _ruido(db)
    limiar = min(max((ruido if ruido is not None else -80.0) + 10.0, -55.0), -40.0)
    ativo = db > limiar
    viz = np.convolve(ativo.astype(int), np.ones(3, dtype=int), mode="same")
    return ativo & (viz >= 2)


def _bips(x) -> list[float]:
    """Inícios (s) de tons puros e estáveis de 600–2500 Hz com 0,25–2,5 s (bip de caixa postal)."""
    import numpy as np

    n = len(x) // QUADRO
    if n == 0:
        return []
    q = x[: n * QUADRO].astype(np.float64).reshape(n, QUADRO) * np.hanning(QUADRO)
    esp = np.abs(np.fft.rfft(q, n=1024, axis=1)) ** 2
    freqs = np.fft.rfftfreq(1024, 1 / TAXA)
    pico = esp.argmax(axis=1)
    total = esp.sum(axis=1) + 1e-12
    # energia concentrada em ±80 Hz em volta do pico (o lóbulo da janela) = tom puro; voz espalha muito mais
    idx = np.clip(pico[:, None] + np.arange(-10, 11)[None, :], 0, esp.shape[1] - 1)
    concentracao = np.take_along_axis(esp, idx, axis=1).sum(axis=1) / total
    f = freqs[pico]
    tom = (concentracao > 0.8) & (f >= 600) & (f <= 2500) & (_db(x) > -45)
    out, i = [], 0
    while i < n:
        if not tom[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and tom[j + 1] and abs(f[j + 1] - f[i]) <= 60:
            j += 1
        dur = (j - i + 1) * QUADRO / TAXA
        if 0.25 <= dur <= 2.5:
            out.append(round(i * QUADRO / TAXA, 1))
        i = j + 1
    return out


def _lado(x) -> dict:
    import numpy as np

    db = _db(x)
    fala = _fala(db)
    seg = QUADRO / TAXA
    idx = np.flatnonzero(fala)
    return {
        "fala_s": round(float(fala.sum()) * seg, 1),
        "primeira_fala_s": round(float(idx[0]) * seg, 1) if len(idx) else None,
        "ruido_db": round(r, 1) if (r := _ruido(db)) is not None else None,
        "pico_db": round(float(db.max()), 1) if len(db) else None,
        # linha aberta = há som (ruído de ambiente ou voz) em boa parte da ligação, não zero digital
        "linha_aberta": bool(len(db)) and float((db > SILENCIO_DIGITAL_DB).mean()) > 0.3,
        "bips_s": _bips(x),
        "onda": _onda(x),
    }


def _onda(x) -> list[int]:
    """Picos normalizados (0–100) para desenhar a onda do lado no player."""
    import numpy as np

    if not len(x):
        return []
    n = min(PICOS, len(x))
    blocos = np.array_split(np.abs(x.astype(np.int32)), n)
    picos = np.array([b.max() if len(b) else 0 for b in blocos], dtype=np.float64)
    ref = max(float(np.percentile(picos, 99)), 1.0)
    return [int(v) for v in np.clip(picos / ref * 100, 0, 100)]


def _separados(x) -> bool:
    """Estéreo de verdade (um lado por canal)? Canais quase iguais = mono duplicado."""
    import numpy as np

    a, b = x[:, 0].astype(np.float64), x[:, 1].astype(np.float64)
    if a.std() < 1 or b.std() < 1:
        return True
    return abs(float(np.corrcoef(a, b)[0, 1])) < 0.9


def analisar(path: str | Path) -> dict:
    x, canais = carregar(str(path))
    dur = round(len(x) / TAXA, 1)
    if canais == 2 and _separados(x):
        op_c = 1 if settings.argus_canal_operador == 1 else 0
        op, cli = _lado(x[:, op_c]), _lado(x[:, 1 - op_c])
        r = {"versao": VERSAO, "duracao_s": dur, "separado": True, "canal_operador": op_c, "operador": op, "cliente": cli}
    else:
        import numpy as np

        mono = x[:, 0] if x.shape[1] == 1 else x.astype(np.int32).mean(axis=1).astype(np.int16)
        r = {"versao": VERSAO, "duracao_s": dur, "separado": False, "ambos": _lado(mono)}
    r["sugestao"] = sugerir(r)
    return r


def sugerir(r: dict) -> dict:
    """Sugestão para a monitora (codigo, texto, categoria sugerida). Nunca é o resultado da ligação."""
    if not r["separado"]:
        a = r["ambos"]
        if a["fala_s"] < FALA_MIN_S and not a["bips_s"]:
            return {"codigo": "sem_fala", "categoria": "LIGACAO_MUDA",
                    "texto": "Nenhuma fala na gravação (áudio mono: não dá para separar operador e cliente)."}
        if a["bips_s"]:
            return {"codigo": "bip", "categoria": "CAIXA_POSTAL",
                    "texto": f"Bip de caixa postal aos {a['bips_s'][0]:.0f} s (áudio mono)."}
        return {"codigo": "mono", "categoria": None,
                "texto": f"{a['fala_s']:.0f} s de fala na gravação. Áudio mono: não dá para separar os lados."}
    op, cli = r["operador"], r["cliente"]
    op_fala, cli_fala = op["fala_s"] >= FALA_MIN_S, cli["fala_s"] >= FALA_MIN_S
    if cli["bips_s"] and (not op_fala or cli["bips_s"][0] < (op["primeira_fala_s"] or 1e9) + 5):
        return {"codigo": "caixa_postal", "categoria": "CAIXA_POSTAL",
                "texto": f"Bip de caixa postal do lado do cliente aos {cli['bips_s'][0]:.0f} s"
                         + (f", depois de {cli['fala_s']:.0f} s de mensagem gravada." if cli_fala else ".")}
    if not op_fala and not cli_fala:
        if not cli["linha_aberta"] and not op["linha_aberta"]:
            return {"codigo": "muda_total", "categoria": "LIGACAO_MUDA",
                    "texto": "Silêncio total dos dois lados: ligação muda."}
        return {"codigo": "sem_conversa", "categoria": "LIGACAO_MUDA",
                "texto": "Ninguém falou, mas há som de linha" + (" do lado do cliente." if cli["linha_aberta"] else ".")}
    if op_fala and not cli_fala:
        if cli["linha_aberta"]:
            return {"codigo": "cliente_calado", "categoria": "LIGACAO_MUDA",
                    "texto": f"O cliente está na linha (há som de ambiente do lado dele) mas não falou; "
                             f"o operador falou {op['fala_s']:.0f} s."}
        return {"codigo": "cliente_sem_som", "categoria": "LIGACAO_MUDA",
                "texto": f"Nenhum som do lado do cliente (nem ruído de linha): provável ligação muda. "
                         f"O operador falou {op['fala_s']:.0f} s sozinho."}
    if cli_fala and not op_fala:
        return {"codigo": "so_cliente", "categoria": None,
                "texto": f"Só o cliente falou ({cli['fala_s']:.0f} s); o operador ficou em silêncio."}
    return {"codigo": "conversa", "categoria": None,
            "texto": f"Os dois lados falaram: cliente {cli['fala_s']:.0f} s, operador {op['fala_s']:.0f} s."}


def alerta_tabulacao(r: dict | None, tabulacao_normalizada: str | None) -> str | None:
    """Aviso quando a tabulação contradiz o áudio (ex.: tabulou muda, mas o cliente falou)."""
    if not r or not tabulacao_normalizada or tabulacao_normalizada in ("NAO_TABULADO", "OUTRO"):
        return None
    cod = r["sugestao"]["codigo"]
    sem_contato = tabulacao_normalizada in SEM_CONTATO
    falou = (r["cliente"]["fala_s"] if r["separado"] else r["ambos"]["fala_s"]) >= 1.5  # um "alô? alô?" já conta
    if sem_contato and falou and cod in ("conversa", "so_cliente", "mono"):
        quem = "o cliente" if r["separado"] else "alguém"
        seg = r["cliente"]["fala_s"] if r["separado"] else r["ambos"]["fala_s"]
        return f"O operador tabulou muda/caixa postal, mas {quem} falou {seg:.0f} s na gravação."
    if not sem_contato and cod in ("muda_total", "cliente_sem_som"):
        return "O operador tabulou uma conversa, mas não há som do lado do cliente."
    if not sem_contato and cod == "cliente_calado":
        return "O operador tabulou uma conversa, mas o cliente não falou nada na gravação (só som de ambiente)."
    return None


def analisar_ligacao(db, call, forcar: bool = False) -> dict | None:
    """Analisa e guarda na ligação (uma vez; `forcar` refaz). Nunca derruba quem chamou."""
    if not call.caminho_audio or not Path(call.caminho_audio).is_file():
        return None
    if call.analise_audio and call.analise_audio.get("versao") == VERSAO and not forcar:
        return call.analise_audio
    try:
        call.analise_audio = analisar(call.caminho_audio)
    except Exception as e:  # noqa: BLE001 - áudio corrompido, formato estranho...
        log.warning("análise do áudio da ligação %s falhou: %s", call.id, e)
        call.analise_audio = {"versao": VERSAO, "erro": str(e)[:200]}
    db.flush()
    return call.analise_audio
