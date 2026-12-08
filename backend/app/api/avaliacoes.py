"""Avaliação das ligações pela monitoria: script de vendas versionado, fila, rascunho com trava, finalização."""
from datetime import date, datetime, time

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Avaliacao, Call, Parametro, ScriptModelo, ScriptVersao, agora
from ..services import amostragem, audio, avaliacoes, equipes, script, script_pdf, supervisao
from .auth import escopo_equipe, exigir_papel

router = APIRouter(prefix="/api/v1", tags=["avaliacoes"])
monitoria = exigir_papel("monitora", "admin", mensagem="Só a monitoria de qualidade avalia ligações.")
so_admin = exigir_papel("admin", mensagem="Só administradores editam o script e os parâmetros.")

PARAMETROS = {
    "meta_diaria": ("Meta diária de avaliações por monitora", "30"),
    "cota_semanal": ("Avaliações por operador por semana (a fila garante essa cota antes do resto)", "5"),
    "fila_sorteio_pct": ("% da fila sorteada, para a monitoria não ficar previsível (0 a 50)", "20"),
}


def _usuario(request: Request):
    return getattr(request.state, "usuario", None)


def _erro(e: Exception):
    if isinstance(e, avaliacoes.Invalida):
        raise HTTPException(422, {"mensagem": "A avaliação ainda não pode ser concluída.", "problemas": e.problemas})
    raise HTTPException(409, str(e))


def _avaliacao(db: Session, aid: int, grupos: list[str] | None = None) -> Avaliacao:
    a = db.get(Avaliacao, aid)
    c = db.get(Call, a.call_id) if a else None
    if not a or not c or not equipes.no_escopo(c, grupos):
        raise HTTPException(404, "Avaliação não encontrada")
    return a


# --------------------------------------------------------------------------- script
def _modelo(db: Session, ref: str | int | None):
    m = script.modelo(db, ref)
    if m is None:
        raise HTTPException(404, "Script não encontrado")
    return m


@router.get("/scripts/modelos")
def script_modelos(db: Session = Depends(get_db)):
    """Modelos de script (padrão primeiro), com a versão ativa e o rascunho de cada um."""
    return [script.serializar_modelo(db, m) for m in script.modelos(db)]


class ModeloIn(BaseModel):
    chave: str = Field(min_length=2, max_length=40)
    nome: str = Field(min_length=1, max_length=120)
    descricao: str | None = None

    @field_validator("chave")
    @classmethod
    def _chave(cls, v):
        v = v.strip().lower()
        if not script.CHAVE_RE.match(v):
            raise ValueError("A chave usa só letras minúsculas, números, - e _ (2 a 40 caracteres).")
        return v


class ModeloPatch(BaseModel):
    nome: str | None = Field(None, min_length=1, max_length=120)
    descricao: str | None = None
    ativo: bool | None = None


@router.post("/scripts/modelos")
def script_criar_modelo(dados: ModeloIn, db: Session = Depends(get_db), _u=Depends(so_admin)):
    if db.scalars(select(ScriptModelo).where(ScriptModelo.chave == dados.chave)).first():
        raise HTTPException(409, f"Já existe um script com a chave “{dados.chave}”.")
    m = ScriptModelo(chave=dados.chave, nome=dados.nome.strip(), descricao=(dados.descricao or "").strip() or None,
                     ativo=True)
    db.add(m)
    db.commit()
    return script.serializar_modelo(db, m)


@router.patch("/scripts/modelos/{mid}")
def script_editar_modelo(mid: int, dados: ModeloPatch, db: Session = Depends(get_db), _u=Depends(so_admin)):
    m = _modelo(db, mid)
    corpo = dados.model_dump(exclude_unset=True)
    if corpo.get("ativo") is False and m.chave == script.PADRAO:
        raise HTTPException(409, "O script padrão não pode ser desativado: ele vale quando nenhuma regra se aplica.")
    if corpo.get("nome"):
        m.nome = corpo["nome"].strip()
    if "descricao" in corpo:
        m.descricao = (corpo["descricao"] or "").strip() or None
    if corpo.get("ativo") is not None:
        m.ativo = corpo["ativo"]
    db.commit()
    return script.serializar_modelo(db, m)


class RegraIn(BaseModel):
    campo: str
    valor: str = Field(min_length=1, max_length=128)
    prioridade: int = 0

    @field_validator("campo")
    @classmethod
    def _campo(cls, v):
        if v not in script.CAMPOS_REGRA:
            raise ValueError("Campo deve ser campanha, grupo ou tipo_discagem.")
        return v


@router.get("/scripts/modelos/{mid}/regras")
def script_regras(mid: int, db: Session = Depends(get_db), _u=Depends(so_admin)):
    m = _modelo(db, mid)
    return [script.serializar_regra(r) for r in script.regras(db, m.id)]


@router.put("/scripts/modelos/{mid}/regras")
def script_definir_regras(mid: int, dados: list[RegraIn], db: Session = Depends(get_db), _u=Depends(so_admin)):
    """Substitui a lista de regras do modelo (campanha, grupo ou tipo de discagem -> este script)."""
    m = _modelo(db, mid)
    try:
        rs = script.definir_regras(db, m, [r.model_dump() for r in dados])
    except script.RegraConflito as e:
        db.rollback()
        raise HTTPException(409, str(e))
    except ValueError as e:
        db.rollback()
        raise HTTPException(422, str(e))
    db.commit()
    return [script.serializar_regra(r) for r in rs]


@router.get("/scripts/ativo")
def script_ativo(modelo: str | None = None, db: Session = Depends(get_db)):
    """Versão ativa do script (`modelo` = id ou chave; sem ele, o padrão)."""
    m = _modelo(db, modelo)
    v = script.ativo(db, m.id)
    if not v:
        raise HTTPException(404, f"O script “{m.nome}” ainda não tem versão publicada")
    return script.serializar(db, v)


@router.get("/scripts/versoes")
def script_versoes(modelo: str | None = None, db: Session = Depends(get_db)):
    stmt = select(ScriptVersao)
    if modelo:
        stmt = stmt.where(ScriptVersao.modelo_id == _modelo(db, modelo).id)
    vs = db.scalars(stmt.order_by(ScriptVersao.modelo_id, ScriptVersao.numero.desc())).all()
    return [{"id": v.id, "nome": v.nome, "numero": v.numero, "status": v.status, "modelo_id": v.modelo_id,
             "criado_por": v.criado_por, "criado_em": v.criado_em.isoformat() if v.criado_em else None,
             "publicada_em": v.publicada_em.isoformat() if v.publicada_em else None,
             "avaliacoes": script.em_uso(db, v.id)} for v in vs]


@router.get("/scripts/versoes/{vid}")
def script_versao(vid: int, db: Session = Depends(get_db)):
    v = db.get(ScriptVersao, vid)
    if not v:
        raise HTTPException(404, "Versão não encontrada")
    return script.serializar(db, v)


class NovoRascunhoIn(BaseModel):
    modelo_id: int | None = None


@router.post("/scripts/versoes")
def script_novo_rascunho(request: Request, dados: NovoRascunhoIn | None = None, db: Session = Depends(get_db),
                         _u=Depends(so_admin)):
    """Nova versão em rascunho do modelo (padrão se não vier), copiando a ativa. Se já há rascunho, devolve ele."""
    m = _modelo(db, dados.modelo_id if dados else None)
    rasc = db.scalars(select(ScriptVersao).where(ScriptVersao.status == "rascunho",
                                                 ScriptVersao.modelo_id == m.id)).first()
    if not rasc:
        u = _usuario(request)
        rasc = script.novo_rascunho(db, script.ativo(db, m.id), u.nome if u else "Acesso local", m)
        db.commit()
    return script.serializar(db, rasc)


@router.post("/scripts/importar-pdf")
def script_importar_pdf(request: Request, arquivo: UploadFile = File(...), modelo_id: int = Form(...),
                        substituir: bool = Form(False), db: Session = Depends(get_db), _u=Depends(so_admin)):
    """Cria um RASCUNHO do modelo a partir de um PDF (leitura por títulos e perguntas, sem IA). A admin revisa e publica."""
    m = _modelo(db, modelo_id)
    dados = arquivo.file.read(script_pdf.LIMITE_BYTES + 1)
    if len(dados) > script_pdf.LIMITE_BYTES:
        raise HTTPException(413, f"O PDF passa de {script_pdf.LIMITE_BYTES // (1024 * 1024)} MB.")
    u = _usuario(request)
    try:
        v, avisos = script_pdf.importar(db, m, arquivo.filename or "script.pdf", dados, u.nome if u else "Acesso local",
                                       substituir=substituir)
    except script_pdf.PdfGrande as e:
        raise HTTPException(413, str(e))
    except (script_pdf.PdfIlegivel, script_pdf.SemConteudo) as e:
        raise HTTPException(422, str(e))
    except script_pdf.RascunhoExistente as e:
        raise HTTPException(409, str(e))
    db.commit()
    return {"versao": script.serializar(db, v), "avisos": avisos}


class ItemIn(BaseModel):
    texto: str = Field(min_length=1)
    orientacao: str | None = None
    peso: float = Field(1.0, gt=0, le=100)
    critico: bool = False


class SecaoIn(BaseModel):
    titulo: str = Field(min_length=1)
    aplicabilidade: str = "sempre"
    orientacao: str | None = None
    itens: list[ItemIn] = []

    @field_validator("aplicabilidade")
    @classmethod
    def _apl(cls, v):
        if v not in script.APLICABILIDADES:
            raise ValueError("Aplicabilidade deve ser sempre, venda, recusa ou se_ocorrer.")
        return v


class ScriptIn(BaseModel):
    nome: str = Field(min_length=1)
    valor_divergencia: float = Field(0.5, ge=0, le=1)
    secoes: list[SecaoIn] = Field(min_length=1)


@router.put("/scripts/versoes/{vid}")
def script_salvar(vid: int, dados: ScriptIn, db: Session = Depends(get_db), _u=Depends(so_admin)):
    v = db.get(ScriptVersao, vid)
    if not v:
        raise HTTPException(404, "Versão não encontrada")
    if v.status != "rascunho" or script.em_uso(db, v.id):
        raise HTTPException(409, "Só um rascunho ainda não usado em avaliações pode ser editado. Crie uma nova versão.")
    script.substituir_estrutura(db, v, dados.nome, dados.valor_divergencia, [s.model_dump() for s in dados.secoes])
    db.commit()
    return script.serializar(db, v)


@router.post("/scripts/versoes/{vid}/publicar")
def script_publicar(vid: int, db: Session = Depends(get_db), _u=Depends(so_admin)):
    v = db.get(ScriptVersao, vid)
    if not v:
        raise HTTPException(404, "Versão não encontrada")
    if v.status != "rascunho":
        raise HTTPException(409, "Só um rascunho pode ser publicado.")
    if not any(itens for _, itens in script.secoes_e_itens(db, v.id)):
        raise HTTPException(422, "O script precisa de pelo menos um item.")
    script.publicar(db, v)
    db.commit()
    return script.serializar(db, v)


@router.delete("/scripts/versoes/{vid}")
def script_descartar(vid: int, db: Session = Depends(get_db), _u=Depends(so_admin)):
    v = db.get(ScriptVersao, vid)
    if not v or v.status != "rascunho" or script.em_uso(db, v.id):
        raise HTTPException(409, "Só um rascunho não usado pode ser descartado.")
    script.substituir_estrutura(db, v, v.nome, v.valor_divergencia, [])
    db.delete(v)
    db.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- parâmetros
def parametro(db: Session, chave: str) -> str:
    p = db.get(Parametro, chave)
    return p.valor if p else PARAMETROS[chave][1]


@router.get("/parametros")
def ler_parametros(db: Session = Depends(get_db)):
    return {k: {"descricao": d, "valor": parametro(db, k)} for k, (d, _) in PARAMETROS.items()}


@router.put("/parametros")
def salvar_parametros(dados: dict[str, str], db: Session = Depends(get_db), _u=Depends(so_admin)):
    for k, v in dados.items():
        if k not in PARAMETROS:
            raise HTTPException(422, f"Parâmetro desconhecido: {k}")
        if not str(v).isdigit():
            raise HTTPException(422, f"{PARAMETROS[k][0]}: use um número inteiro.")
        if k == "fila_sorteio_pct" and int(v) > 50:
            raise HTTPException(422, "O sorteio vai de 0 a 50% da fila.")
        p = db.get(Parametro, k) or Parametro(chave=k)
        p.valor, p.atualizado_em = str(v), agora()
        db.add(p)
    db.commit()
    return ler_parametros(db)


# --------------------------------------------------------------------------- fila e avaliação
@router.get("/avaliacoes/fila")
def fila(request: Request, operador: str | None = None, data_inicio: date | None = None, data_fim: date | None = None,
         page: int = 1, page_size: int = 30, ordem: str = Query("prioridade", pattern="^(prioridade|antigas|recentes)$"),
         db: Session = Depends(get_db), grupos=Depends(escopo_equipe)):
    """Ligações com gravação esperando a monitoria (e rascunhos em andamento), mais antigas primeiro."""
    stmt = select(Call).where(Call.status.in_((avaliacoes.PENDENTE_AVALIACAO, avaliacoes.EM_AVALIACAO)))
    if grupos is not None:
        stmt = stmt.where(equipes.filtro(grupos))
    if operador:
        stmt = stmt.where(Call.operador_nome == operador)
    if data_inicio:
        stmt = stmt.where(Call.data_ligacao >= datetime.combine(data_inicio, time.min))
    if data_fim:
        stmt = stmt.where(Call.data_ligacao <= datetime.combine(data_fim, time.max))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    page_size = max(1, min(page_size, 100))
    motivos: dict[int, list[str]] = {}
    if ordem == "prioridade":
        # amostragem inteligente: cota por operador, sinais de risco e sorteio (até 5000 ligações do período)
        candidatas = db.scalars(stmt.order_by(Call.data_ligacao.asc().nullslast(), Call.id).limit(5000)).all()
        fila_ord = amostragem.ordenar(db, list(candidatas), agora().date(), int(parametro(db, "cota_semanal")),
                                      int(parametro(db, "fila_sorteio_pct")))
        pagina = fila_ord[(max(page, 1) - 1) * page_size:max(page, 1) * page_size]
        calls = [i.call for i in pagina]
        motivos = {i.call.id: i.motivos for i in pagina}
    else:
        ordenar = ((Call.data_ligacao.desc().nullslast(), Call.id.desc()) if ordem == "recentes"
                   else (Call.data_ligacao.asc().nullslast(), Call.id))
        calls = db.scalars(stmt.order_by(*ordenar)
                           .offset((max(page, 1) - 1) * page_size).limit(page_size)).all()
    avs = {a.id: a for a in db.scalars(select(Avaliacao).where(
        Avaliacao.id.in_([c.avaliacao_id for c in calls if c.avaliacao_id] or [-1])))}
    u = _usuario(request)
    hoje = datetime.combine(agora().date(), time.min)
    feitas = select(func.count(Avaliacao.id)).where(Avaliacao.finalizada_em >= hoje,
                                                    Avaliacao.status.in_(("finalizada", "nao_avaliavel")))
    if u:
        feitas = feitas.where(Avaliacao.monitora_id == u.id)
    itens = []
    for c in calls:
        a = avs.get(c.avaliacao_id)
        itens.append({
            "id": c.id, "id_ligacao": c.id_ligacao, "data_ligacao": c.data_ligacao.isoformat() if c.data_ligacao else None,
            "duracao_segundos": c.duracao_segundos, "operador_nome": c.operador_nome,
            "tabulacao_operador": c.tabulacao_operador, "grupo": c.grupo_origem, "status": c.status,
            "tem_audio": (estado_audio := audio.estado(c)) != audio.INDISPONIVEL,
            "audio_estado": estado_audio,  # a gravação é baixada do Argus quando a monitora abre a ligação
            "motivos": motivos.get(c.id, []),
            "rascunho": {"monitora": a.monitora_nome, "trava": a.trava_nome if avaliacoes.trava_ativa(a) else None,
                         "minha": avaliacoes.trava_ativa(a) and avaliacoes.e_minha(a, u)} if a else None,
        })
    return {"total": total, "page": page, "page_size": page_size, "itens": itens,
            "meta": {"diaria": int(parametro(db, "meta_diaria")), "feitas_hoje": db.scalar(feitas) or 0}}


@router.post("/calls/{call_id}/avaliacao")
def iniciar(call_id: int, request: Request, db: Session = Depends(get_db), _u=Depends(monitoria)):
    """Abre (ou retoma) a avaliação do script da ligação e trava para a monitora."""
    c = db.get(Call, call_id)
    if not c:
        raise HTTPException(404, "Ligação não encontrada")
    try:
        a = avaliacoes.iniciar(db, c, _usuario(request))
    except avaliacoes.Conflito as e:
        _erro(e)
    db.commit()
    return avaliacoes.serializar_completa(db, a, _usuario(request))


@router.get("/avaliacoes/{aid}")
def ler(aid: int, request: Request, db: Session = Depends(get_db), grupos=Depends(escopo_equipe)):
    a = _avaliacao(db, aid, grupos)
    d = avaliacoes.serializar_completa(db, a, _usuario(request))
    d["ciencia"] = supervisao.serializar_ciencia(supervisao.ciencias(db, [a.id]).get(a.id))
    return d


class ItemAvIn(BaseModel):
    item_id: int
    estado: str | None = None
    comentario: str | None = None

    @field_validator("estado")
    @classmethod
    def _est(cls, v):
        if v is not None and v not in avaliacoes.ESTADOS:
            raise ValueError("Estado deve ser acertou, errou, divergencia ou nao_se_aplica.")
        return v


class MarcaIn(BaseModel):
    item_id: int | None = None
    segundos: float = Field(ge=0)
    tipo: str = "nota"
    texto: str | None = None

    @field_validator("tipo")
    @classmethod
    def _tipo(cls, v):
        if v not in avaliacoes.TIPOS_MARCA:
            raise ValueError("Tipo deve ser acertou, errou, divergencia ou nota.")
        return v


class RascunhoIn(BaseModel):
    desfecho: str | None = None
    categoria: str | None = None
    subcategoria: str | None = None
    outros_descricao: str | None = Field(None, max_length=200)
    pediu_nao_ligar: bool | None = None
    observacao: str | None = None
    feedback_fortes: str | None = None
    feedback_melhorar: str | None = None
    itens: list[ItemAvIn] | None = None
    marcas: list[MarcaIn] | None = None

    @field_validator("desfecho")
    @classmethod
    def _desf(cls, v):
        if v is not None and v not in avaliacoes.DESFECHOS:
            raise ValueError("Desfecho deve ser venda, recusa, outro ou sem_conversa.")
        return v


@router.put("/avaliacoes/{aid}")
def salvar(aid: int, dados: RascunhoIn, request: Request, db: Session = Depends(get_db), _u=Depends(monitoria)):
    """Autosave do rascunho (renova a trava). Só os campos enviados mudam."""
    a = _avaliacao(db, aid)
    corpo = dados.model_dump(exclude_unset=True)
    try:
        avaliacoes.salvar(db, a, _usuario(request), corpo)
    except avaliacoes.Conflito as e:
        db.rollback()
        _erro(e)
    db.commit()
    return avaliacoes.serializar_completa(db, a, _usuario(request))


def _acao(db, a, request, fn, *args):
    try:
        fn(db, a, _usuario(request), *args)
    except (avaliacoes.Conflito, avaliacoes.Invalida) as e:
        db.rollback()
        _erro(e)
    db.commit()
    return avaliacoes.serializar_completa(db, a, _usuario(request))


@router.post("/avaliacoes/{aid}/finalizar")
def finalizar(aid: int, request: Request, db: Session = Depends(get_db), _u=Depends(monitoria)):
    return _acao(db, _avaliacao(db, aid), request, avaliacoes.finalizar)


class MotivoIn(BaseModel):
    motivo: str = ""


@router.post("/avaliacoes/{aid}/nao-avaliavel")
def nao_avaliavel(aid: int, dados: MotivoIn, request: Request, db: Session = Depends(get_db), _u=Depends(monitoria)):
    return _acao(db, _avaliacao(db, aid), request, avaliacoes.marcar_nao_avaliavel, dados.motivo)


@router.post("/avaliacoes/{aid}/reabrir")
def reabrir(aid: int, dados: MotivoIn, request: Request, db: Session = Depends(get_db), _u=Depends(monitoria)):
    return _acao(db, _avaliacao(db, aid), request, avaliacoes.reabrir, dados.motivo)


class TrocarScriptIn(BaseModel):
    modelo_id: int


@router.put("/avaliacoes/{aid}/script")
def trocar_script(aid: int, dados: TrocarScriptIn, request: Request, db: Session = Depends(get_db),
                  _u=Depends(monitoria)):
    """Troca o script de um rascunho que ainda não tem itens marcados (senão 409)."""
    return _acao(db, _avaliacao(db, aid), request, avaliacoes.trocar_script, dados.modelo_id)


@router.delete("/avaliacoes/{aid}/trava")
def liberar(aid: int, request: Request, forcar: bool = False, db: Session = Depends(get_db), _u=Depends(monitoria)):
    u = _usuario(request)
    if forcar and u is not None and u.papel != "admin":
        raise HTTPException(403, "Só um administrador libera a avaliação de outra pessoa.")
    a = _avaliacao(db, aid)
    try:
        avaliacoes.liberar_trava(db, a, u, forcar)
    except avaliacoes.Conflito as e:
        _erro(e)
    db.commit()
    return {"ok": True}
