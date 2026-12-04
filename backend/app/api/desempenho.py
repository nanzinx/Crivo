"""Painel de desempenho (L7): tabela estilo planilha por operador ou equipe e a exportação em Excel."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import agora
from ..services import desempenho, exportacoes, planilha
from .auth import escopo_equipe

router = APIRouter(prefix="/api/v1", tags=["desempenho"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PADRAO_DIAS = 7


def _periodo(data_inicio: date | None, data_fim: date | None) -> tuple[date, date]:
    """Sem datas = últimos 7 dias, hoje incluído."""
    fim = data_fim or agora().date()
    return data_inicio or fim - timedelta(days=PADRAO_DIAS - 1), fim


@router.get("/desempenho")
def tabela(data_inicio: date | None = None, data_fim: date | None = None, grupo: list[str] | None = Query(None),
           agrupar: str = "operador", db: Session = Depends(get_db), grupos=Depends(escopo_equipe)):
    """Indicadores por operador (ou por equipe) no período. Todos os perfis logados; o supervisor só vê as equipes dele."""
    if agrupar not in desempenho.AGRUPAMENTOS:
        raise HTTPException(422, "agrupar deve ser 'operador' ou 'equipe'.")
    ini, fim = _periodo(data_inicio, data_fim)
    try:
        return desempenho.tabela(db, ini, fim, grupos, agrupar, grupo)
    except desempenho.PeriodoInvalido as e:
        raise HTTPException(422, str(e))


@router.get("/desempenho/exportar.xlsx")
def exportar_xlsx(request: Request, data_inicio: date | None = None, data_fim: date | None = None,
                  grupo: list[str] | None = Query(None), db: Session = Depends(get_db), grupos=Depends(escopo_equipe)):
    """Planilha com a identidade da BenConsig: Resumo, Operadores, Equipes e Metas (legenda)."""
    ini, fim = _periodo(data_inicio, data_fim)
    try:
        dados = desempenho.coletar(db, ini, fim, grupos, grupo)
    except desempenho.PeriodoInvalido as e:
        raise HTTPException(422, str(e))
    u = getattr(request.state, "usuario", None)
    arquivo = exportacoes.desempenho(db, dados, u.nome if u else None)
    return Response(arquivo, media_type=XLSX, headers={
        "Content-Disposition": f'attachment; filename="{planilha.nome_arquivo("desempenho")}"'})
