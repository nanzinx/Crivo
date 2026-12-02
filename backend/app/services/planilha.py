"""Planilhas Excel (.xlsx) com a identidade da BenConsig, para a monitoria exportar e mandar no BenHub.

Cada planilha tem:
- uma aba "Resumo" com a logo, o título, os filtros usados, os indicadores e um gráfico;
- abas de dados com cabeçalho na cor da marca, filtro em cada coluna, primeira linha e primeira coluna fixas,
  linhas intercaladas e destaques automáticos (atraso, falha crítica, nota baixa...), prontas para impressão.

Cores: as do site da BenConsig (azul #0756a8, azul-escuro #063f7c, amarelo #ffd32a).
"""
import io
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from typing import Any, Callable

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.drawing.image import Image as XLImage
from openpyxl.formatting.rule import ColorScaleRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from ..models import agora

AZUL, AZUL_ESCURO, AMARELO = "FF0756A8", "FF063F7C", "FFFFD32A"
TEXTO, SUAVE, MUTED = "FF12365D", "FFF0F6FC", "FF55728F"
BORDA = "FFD4E3F3"
VERMELHO, VERMELHO_SUAVE = "FFB91C1C", "FFFDE8E8"
AMBAR, AMBAR_SUAVE = "FF8A6100", "FFFFF4CC"
VERDE, VERDE_SUAVE = "FF15803D", "FFE3F6EA"
FONTE = "Calibri"  # presente em qualquer Excel; a fonte do site (Plus Jakarta Sans) nem sempre está instalada
LOGO = Path(__file__).resolve().parent.parent / "static" / "benconsig-logo.png"

_fill = lambda cor: PatternFill("solid", start_color=cor, end_color=cor)  # noqa: E731
_linha = Side(style="thin", color=BORDA)
_borda = Border(left=_linha, right=_linha, top=_linha, bottom=_linha)

# formatos prontos
HORA = "hh:mm"
DURACAO = "[h]:mm:ss"
DATA = "dd/mm/yyyy"
DATAHORA = "dd/mm/yyyy hh:mm"
INTEIRO = "#,##0"
DECIMAL = "#,##0.0"
PCT = '0.0"%"'


def seg(s: int | float | None) -> float | None:
    """Segundos -> fração de dia (é assim que o Excel guarda horas e durações)."""
    return None if s is None else s / 86400


@dataclass
class Coluna:
    titulo: str
    largura: float = 14
    formato: str | None = None
    alinhar: str = "left"  # left | center | right
    total: str | None = None  # "soma" | "media": linha de total no fim
    link: bool = False  # valor = (texto, url)


@dataclass
class Destaque:
    """Regra de destaque por linha: fórmula do Excel sobre a primeira linha de dados (ex.: '$J2>0')."""
    formula: str
    cor_fundo: str = VERMELHO_SUAVE
    cor_texto: str = VERMELHO
    negrito: bool = True
    coluna: str | None = None  # só esta coluna (ex.: "N"); sem ela, a linha inteira
    de: int | None = None  # só desta linha da planilha (1-based; a fórmula é escrita para ela)...
    ate: int | None = None  # ...até esta (com `coluna`: regras por faixa de linhas, ex.: meta diferente por equipe)


@dataclass
class Pasta:
    titulo: str
    subtitulo: str = ""
    autor: str | None = None
    wb: Workbook = field(default_factory=Workbook)

    def __post_init__(self):
        self.wb.properties.title = f"BenCrivo · {self.titulo}"
        self.wb.properties.creator = "BenCrivo · BenConsig"
        self.resumo: Worksheet = self.wb.active
        self.resumo.title = "Resumo"
        self._linha_resumo = 1
        self._cabecalho_resumo()

    # ------------------------------------------------------------------ resumo
    def _cabecalho_resumo(self) -> None:
        ws = self.resumo
        ws.sheet_view.showGridLines = False
        for col, larg in zip("ABCDEFGHI", (3, 22, 18, 18, 18, 18, 18, 18, 3)):
            ws.column_dimensions[col].width = larg
        if LOGO.exists():
            img = XLImage(str(LOGO))
            img.width = img.height = 64
            ws.add_image(img, "B2")
        for r, h in ((1, 10), (2, 18), (3, 30), (4, 18), (5, 16)):
            ws.row_dimensions[r].height = h
        ws["C3"].alignment = Alignment(vertical="center")
        # impressão do resumo: uma página, paisagem
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 1
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.oddFooter.left.text = f"BenCrivo · {self.titulo}"
        ws["C2"] = "BenCrivo"
        ws["C2"].font = Font(name=FONTE, size=11, bold=True, color=AZUL)
        ws["C3"] = self.titulo
        ws["C3"].font = Font(name=FONTE, size=20, bold=True, color=AZUL_ESCURO)
        ws["C4"] = self.subtitulo
        ws["C4"].font = Font(name=FONTE, size=11, color=MUTED)
        for col in "BCDEFGH":  # faixa amarela da marca
            ws[f"{col}6"].fill = _fill(AMARELO)
        ws.row_dimensions[6].height = 5
        gerado = f"Gerado em {agora().strftime('%d/%m/%Y %H:%M')}" + (f" por {self.autor}" if self.autor else "")
        ws["C5"] = gerado
        ws["C5"].font = Font(name=FONTE, size=9, italic=True, color=MUTED)
        self._linha_resumo = 8

    def indicadores(self, itens: list[tuple[str, Any, str | None]]) -> None:
        """Cartões de indicadores (até 6 por linha): (rótulo, valor, formato)."""
        ws, r = self.resumo, self._linha_resumo
        for i, (rotulo, valor, formato) in enumerate(itens):
            linha, col = r + (i // 6) * 3, 2 + i % 6
            c1, c2 = ws.cell(linha, col, rotulo), ws.cell(linha + 1, col, valor)
            c1.font = Font(name=FONTE, size=9, bold=True, color=MUTED)
            c2.font = Font(name=FONTE, size=18, bold=True, color=AZUL_ESCURO)
            for c in (c1, c2):
                c.fill = _fill(SUAVE)
                c.alignment = Alignment(horizontal="left", vertical="center", indent=1, wrap_text=True)
                c.border = Border(left=Side(style="thick", color=AZUL))
            if formato:
                c2.number_format = formato
            ws.row_dimensions[linha].height = 26
            ws.row_dimensions[linha + 1].height = 30
        self._linha_resumo = r + ((len(itens) - 1) // 6 + 1) * 3 + 1

    def filtros(self, itens: list[tuple[str, str]]) -> None:
        if not itens:
            return
        ws, r = self.resumo, self._linha_resumo
        ws.cell(r, 2, "Filtros usados").font = Font(name=FONTE, size=11, bold=True, color=AZUL_ESCURO)
        for i, (k, v) in enumerate(itens, start=1):
            ws.cell(r + i, 2, k).font = Font(name=FONTE, size=10, color=MUTED)
            ws.cell(r + i, 3, v).font = Font(name=FONTE, size=10, color=TEXTO)
        self._linha_resumo = r + len(itens) + 2

    def nota(self, texto: str) -> None:
        ws, r = self.resumo, self._linha_resumo
        ws.cell(r, 2, texto).font = Font(name=FONTE, size=9, italic=True, color=MUTED)
        self._linha_resumo = r + 2

    def grafico(self, aba: Worksheet, titulo: str, col_rotulo: int, col_valor: int, ate_linha: int,
                tipo: str = "barra", eixo: str = "", maximo: float | None = None) -> None:
        """Gráfico na aba Resumo a partir de uma aba de dados (uma série, cor da marca)."""
        if ate_linha < 2:
            return
        valores = [aba.cell(r, col_valor).value for r in range(2, ate_linha + 1)]
        if not any(isinstance(v, (int, float)) and v for v in valores):
            return  # tudo zero ou vazio: o gráfico não diz nada
        ch = BarChart() if tipo == "barra" else LineChart()
        if tipo == "barra":
            ch.type, ch.gapWidth = "bar", 60
            ch.y_axis.majorGridlines = None
        ch.title, ch.style, ch.legend = titulo, 2, None
        ch.y_axis.title = eixo
        if maximo is not None:
            ch.y_axis.scaling.min, ch.y_axis.scaling.max = 0, maximo
        dados = Reference(aba, min_col=col_valor, min_row=1, max_row=ate_linha)
        rotulos = Reference(aba, min_col=col_rotulo, min_row=2, max_row=ate_linha)
        ch.add_data(dados, titles_from_data=True)
        ch.set_categories(rotulos)
        s = ch.series[0]
        s.graphicalProperties.solidFill = AZUL
        s.graphicalProperties.line.solidFill = AZUL
        if tipo == "barra":
            s.dLbls = DataLabelList()
            s.dLbls.showVal = True
            s.dLbls.showSerName = s.dLbls.showCatName = s.dLbls.showLegendKey = s.dLbls.showPercent = False
            ch.x_axis.scaling.orientation = "maxMin"  # o primeiro da lista em cima
        ch.height, ch.width = 7.5 + 0.35 * min(ate_linha, 25) if tipo == "barra" else 8, 22
        self.resumo.add_chart(ch, f"B{self._linha_resumo}")
        self._linha_resumo += int(ch.height * 2) + 3

    # ------------------------------------------------------------------ abas de dados
    def tabela(self, nome: str, colunas: list[Coluna], linhas: list[list[Any]], destaques: list[Destaque] = (),
               escala_cor: tuple[int, float, float, float] | None = None, legenda: str | None = None) -> Worksheet:
        """Aba de dados. `escala_cor` = (coluna 1-based, mínimo, meio, máximo): vermelho → amarelo → verde."""
        ws = self.wb.create_sheet(nome[:31])
        ws.sheet_properties.tabColor = AZUL
        ws.sheet_view.showGridLines = False
        n = len(colunas)
        for j, c in enumerate(colunas, start=1):
            cel = ws.cell(1, j, c.titulo)
            cel.font = Font(name=FONTE, size=10, bold=True, color="FFFFFFFF")
            cel.fill = _fill(AZUL)
            cel.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cel.border = Border(bottom=Side(style="medium", color=AMARELO))
            ws.column_dimensions[get_column_letter(j)].width = c.largura
        ws.row_dimensions[1].height = 32
        corpo = Font(name=FONTE, size=10, color=TEXTO)
        for i, linha in enumerate(linhas, start=2):
            for j, (c, v) in enumerate(zip(colunas, linha), start=1):
                if c.link and isinstance(v, tuple):
                    texto, url = v
                    cel = ws.cell(i, j, texto)
                    if url:
                        cel.hyperlink = url
                        cel.font = Font(name=FONTE, size=10, color=AZUL, underline="single")
                    else:
                        cel.font = corpo
                else:
                    cel = ws.cell(i, j, v)
                    cel.font = corpo
                cel.alignment = Alignment(horizontal=c.alinhar, vertical="center", wrap_text=c.largura >= 30)
                cel.border = Border(bottom=_linha)
                if c.formato:
                    cel.number_format = c.formato
        ultima = max(1, len(linhas) + 1)
        area = f"A1:{get_column_letter(n)}{ultima}"
        ws.auto_filter.ref = area
        ws.freeze_panes = "B2"
        if linhas:
            dados = f"A2:{get_column_letter(n)}{ultima}"
            for d in destaques:  # destaques primeiro: têm prioridade sobre as listras
                alvo = (f"{d.coluna}{d.de}:{d.coluna}{d.ate or ultima}" if d.coluna and d.de
                        else f"{d.coluna}2:{d.coluna}{ultima}" if d.coluna else dados)
                ws.conditional_formatting.add(alvo, FormulaRule(
                    formula=[d.formula], fill=_fill(d.cor_fundo), font=Font(color=d.cor_texto, bold=d.negrito),
                    stopIfTrue=True))
            ws.conditional_formatting.add(dados, FormulaRule(formula=["MOD(ROW(),2)=0"], fill=_fill(SUAVE)))
            if escala_cor:
                col, mn, meio, mx = escala_cor
                letra = get_column_letter(col)
                ws.conditional_formatting.add(f"{letra}2:{letra}{ultima}", ColorScaleRule(
                    start_type="num", start_value=mn, start_color="FFF8B4B4",
                    mid_type="num", mid_value=meio, mid_color="FFFFE58F",
                    end_type="num", end_value=mx, end_color="FFA7E3BC"))
            self._totais(ws, colunas, ultima)
        else:
            ws.cell(2, 1, "Nenhum registro com esses filtros.").font = Font(name=FONTE, italic=True, color=MUTED)
        if legenda:
            r = ultima + (3 if linhas and any(c.total for c in colunas) else 2)
            ws.cell(r, 1, legenda).font = Font(name=FONTE, size=9, italic=True, color=MUTED)
        # impressão: paisagem, cabe na largura, cabeçalho repetido, rodapé com a marca
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_title_rows = "1:1"
        ws.oddFooter.left.text = f"BenCrivo · {self.titulo}"
        ws.oddFooter.right.text = "Página &P de &N"
        return ws

    def _totais(self, ws: Worksheet, colunas: list[Coluna], ultima: int) -> None:
        if not any(c.total for c in colunas):
            return
        r = ultima + 1
        for j, c in enumerate(colunas, start=1):
            letra = get_column_letter(j)
            cel = ws.cell(r, j)
            if j == 1:
                cel.value = "Total / média"
            elif c.total == "soma":
                cel.value = f"=SUBTOTAL(109,{letra}2:{letra}{ultima})"
            elif c.total == "media":
                cel.value = f"=IFERROR(SUBTOTAL(101,{letra}2:{letra}{ultima}),\"\")"
            cel.font = Font(name=FONTE, size=10, bold=True, color=AZUL_ESCURO)
            cel.fill = _fill("FFE8F1FB")
            cel.border = Border(top=Side(style="medium", color=AZUL))
            if c.formato:
                cel.number_format = c.formato
            cel.alignment = Alignment(horizontal=c.alinhar)

    def bytes(self) -> bytes:
        self.wb.active = 0
        buf = io.BytesIO()
        self.wb.save(buf)
        return buf.getvalue()


def nome_arquivo(base: str, quando: datetime | date | None = None) -> str:
    q = quando or agora()
    return f"BenCrivo_{base}_{q.strftime('%Y-%m-%d')}.xlsx"


def sim_nao(v: Any) -> str:
    return "Sim" if v else "Não"


def hora_do_dia(dt: datetime | None) -> time | None:
    return dt.time() if dt else None


Linhas = list[list[Any]]
Gerador = Callable[[], bytes]
