from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import Call
from ..services import argus_operacao, audio, avaliacoes, ponto, pipeline, status

router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])


def _dt(v) -> datetime | None:
    if not v:
        return None
    s = str(v).replace("T", " ")[:19]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _norm(k: str) -> str:
    return "".join(ch for ch in k.lower() if ch.isalnum())


TABULACAO = ("tabulacaoDesc", "tabulado", "tabulacao", "descTabulacao", "descricaoTabulacao", "tabulacaoDescricao",
             "nomeTabulacao", "tabulacaoOperador", "dsTabulacao")
GRUPO = ("grupoOrigem", "grupoUsuarioDesc", "grupoOperacional", "grupoAtual", "grupoDesc", "grupo")


def achar_tabulacao(p: dict) -> str | None:
    """Descrição da tabulação: pelos nomes conhecidos ou, se o Argus mandar outro, por qualquer campo de texto
    com "tabula" no nome (que não seja código/id/data)."""
    norm = {_norm(k): v for k, v in p.items()}
    for k in TABULACAO:
        v = norm.get(_norm(k))
        if isinstance(v, str) and v.strip():
            return v.strip()
    for k, v in p.items():
        nk = _norm(k)
        if "tabula" in nk and not any(x in nk for x in ("id", "cod", "data", "dt", "hora", "tipo", "categoria", "origem")) \
                and isinstance(v, str) and v.strip() and not v.strip().isdigit():
            return v.strip()
    return None


def achar_desligamento(p: dict) -> tuple[str | None, str | None]:
    """Quem desligou: pela sinalização SIP ("BYE recebido" = o cliente desligou; "BYE enviado" = o lado do
    operador) ou por um campo que já diga CLIENTE/OPERADOR. Procura qualquer campo com "deslig", "sip",
    "sinaliza" ou "finaliza" no nome."""
    for k, v in p.items():
        nk = _norm(k)
        if not isinstance(v, str) or not v.strip() or not any(x in nk for x in ("deslig", "sip", "sinaliza", "finaliza")):
            continue
        t = v.strip()
        up = t.upper()
        if "BYE RECEBIDO" in up or up in ("CLIENTE", "DESTINO", "B") or "CLIENTE" in up:
            return "CLIENTE", t
        if "BYE ENVIADO" in up or up in ("OPERADOR", "ORIGEM", "A", "AGENTE", "ATENDENTE") or "OPERADOR" in up:
            return "OPERADOR", t
        return "OUTRO", t
    return None, None


def upsert_from_argus(db: Session, p: dict, origem: str = "argus", encerrada: bool = True) -> Call | None:
    """Aceita payload de webhook (tipos 1/2) ou item de /report/ligacoesdetalhadas / listargravacoes.

    Não baixa a gravação: ela é buscada no Argus sob demanda (services/audio.py). Ligação `encerrada` (webhook de
    tabulação, relatório de ligações) com gravação no Argus vai direto para a fila da monitora; a que ainda está em
    andamento (webhook tipo 1) fica `pendente`.
    """
    norm = {_norm(k): v for k, v in p.items()}
    g = lambda *ks: next((norm[_norm(k)] for k in ks if norm.get(_norm(k)) not in (None, "")), None)  # noqa: E731
    id_lig = g("idLigacao")
    if not id_lig:
        return None
    id_lig = int(id_lig)
    call = db.scalars(select(Call).where(Call.id_ligacao == id_lig)).first()
    if call is None:
        call = Call(id_ligacao=id_lig, origem=origem, status="pendente")
        db.add(call)
    call.id_campanha = g("idCampanha") or call.id_campanha
    call.nr_lead = g("nrLead") or call.nr_lead
    call.telefone = g("telefone", "dddTelefone") or call.telefone
    call.nome_esperado = g("nomeCliente") or call.nome_esperado
    call.operador_id = g("codUsuarioIntegracao", "idUsuario") or call.operador_id
    call.operador_nome = g("nomeUsuario", "usuarioOperador") or call.operador_nome
    call.tabulacao_operador = achar_tabulacao(p) or call.tabulacao_operador
    por, detalhe = achar_desligamento(p)
    if por:
        call.desligado_por, call.desligamento_detalhe = por, (detalhe or "")[:200] or call.desligamento_detalhe
    grupo = g(*GRUPO)
    if isinstance(grupo, str) and grupo.strip():
        call.grupo_origem = grupo.strip()
    if not call.grupo_origem:  # o Argus não manda a equipe: vem do cadastro de operadores (API ou ponto)
        call.grupo_origem = (argus_operacao.equipe_por_ramal(db, call.operador_id)
                             or ponto.equipe_do_operador(db, call.operador_nome))
    id_tab = g("idTabulacao", "codTabulacao", "tabulacaoId")
    if id_tab is not None and str(id_tab).isdigit():
        call.id_tabulacao_argus = int(id_tab)
    call.data_ligacao = _dt(g("dataInicioLigacao", "dataHoraLigacao")) or call.data_ligacao
    tronco = g("troncoDesc", "tronco")
    if isinstance(tronco, str) and tronco.strip():
        call.tronco = tronco.strip()
    reacao = g("tempoSegundosReacaoOperador", "tempoReacaoOperador")
    if isinstance(reacao, (int, float)) or (isinstance(reacao, str) and reacao.strip().isdigit()):
        call.tempo_reacao_operador = int(reacao)
    tipo = g("tipoLigacao")
    if isinstance(tipo, str) and tipo.strip():
        call.tipo_discagem = tipo.strip().upper()[:32]
    dur = g("tempoLigacao", "tempoSegundos")
    if dur is not None:
        call.duracao_segundos = float(dur)
    if audio.baixavel(call) and not call.caminho_audio and call.audio_status is None:
        call.audio_status = audio.NAO_BAIXADO
    if encerrada and call.status in (avaliacoes.PENDENTE, avaliacoes.ERRO) and audio.tem_gravacao(call):
        call.status = avaliacoes.PENDENTE_AVALIACAO  # a monitora já pode pegar: o áudio vem quando ela abrir
    db.flush()
    if call.tabulacao_operador or call.id_tabulacao_argus:
        pipeline.atualizar_divergencia(db, call)  # registra a tabulação no catálogo
    db.commit()
    return call


@router.post("/argus")
async def argus_webhook(request: Request, db: Session = Depends(get_db),
                        x_webhook_secret: str | None = Header(None), secret: str | None = None):
    if settings.argus_webhook_secret and (x_webhook_secret or secret) != settings.argus_webhook_secret:
        raise HTTPException(403, "Segredo inválido")
    p = await request.json()
    status.registrar(status.WEBHOOK, True, f"idTipoWebhook={p.get('idTipoWebhook')} idLigacao={p.get('idLigacao')}")
    tipo = int(p.get("idTipoWebhook", 0) or 0)
    if tipo not in (1, 2):
        return {"ok": True, "ignorado": f"idTipoWebhook={tipo}"}
    # tipo 2 (tabulação) = ligação encerrada: vai para a fila da monitora, sem baixar a gravação agora
    call = upsert_from_argus(db, p, encerrada=tipo == 2)
    if call is None:
        return {"ok": True, "ignorado": "sem idLigacao (tabulação sem ligação)"}
    return {"ok": True, "id": call.id, "status": call.status}
