"""Exportações em Excel (.xlsx) com a identidade da BenConsig: ligações, avaliações, ponto e a lista do .zip.

Os links "Abrir no BenCrivo" só aparecem com PAINEL_URL configurado (o endereço público do painel).
"""
from collections import Counter, defaultdict
from datetime import date, time

from sqlalchemy.orm import Session

from ..config import settings
from ..models import Avaliacao, Call
from ..taxonomy import label_cat, label_sub
from . import desempenho as desemp
from . import metas, notificacoes, ponto
from .planilha import (DATAHORA, DECIMAL, DURACAO, HORA, INTEIRO, PCT, AMBAR, AMBAR_SUAVE, AZUL_ESCURO, FONTE, VERMELHO,
                       VERMELHO_SUAVE, Coluna, Destaque, Pasta, seg, sim_nao)

STATUS = {"pendente": "Sem gravação", "pendente_avaliacao": "Aguardando avaliação",
          "em_avaliacao": "Em avaliação", "avaliada": "Avaliada", "nao_avaliavel": "Não avaliável",
          "erro": "Erro no download"}
GRAVIDADE = {"alta": "Alta", "media": "Média", "baixa": "Baixa"}
DESFECHO = {"venda": "Venda", "recusa": "Recusa", "outro": "Outro", "sem_conversa": "Sem conversa"}


def _link(caminho: str) -> tuple[str, str | None]:
    url = notificacoes.link(caminho)
    return ("Abrir", url) if url.startswith("http") else ("", None)


def _filtros_legiveis(kw: dict) -> list[tuple[str, str]]:
    nomes = {"data_inicio": "De", "data_fim": "Até", "hora_inicio": "Das", "hora_fim": "Às", "operador": "Operador", "categoria": "Resultado",
             "subcategoria": "Subcategoria", "tronco": "Tronco", "gravidade": "Gravidade", "status": "Status",
             "divergencia": "Divergência", "nao_ligar": "Pediu p/ não ligar", "revisao": "Fila da monitoria",
             "revisado": "Avaliada", "q": "Busca", "tipo_agente": "Tipo de agente", "grupo": "Equipe"}
    out = []
    for k, v in kw.items():
        if v in (None, "") or k == "grupos":
            continue
        if isinstance(v, date):
            v = v.strftime("%d/%m/%Y")
        elif isinstance(v, time):
            v = v.strftime("%H:%M")
        elif isinstance(v, bool):
            v = "Sim" if v else "Não"
        elif k == "categoria":
            v = label_cat(v)
        out.append((nomes.get(k, k), str(v)))
    return out


# --------------------------------------------------------------------------- ligações
def ligacoes(rows: list[Call], avals: dict[int, Avaliacao], filtros: dict, resumo: dict, autor: str | None,
             truncado: bool = False) -> bytes:
    p = Pasta("Ligações", "Tabulação do operador × resultado da monitoria", autor)
    div = resumo["divergencias"]
    p.indicadores([
        ("Ligações", resumo["total"], INTEIRO), ("Avaliadas", resumo["avaliadas"], INTEIRO),
        ("Aguardando avaliação", resumo["aguardando_avaliacao"], INTEIRO),
        ("Divergência", div["taxa"], PCT), ("Divergências altas", div["por_gravidade"].get("alta", 0), INTEIRO),
        ("Pediu p/ não ligar", resumo["nao_ligar"], INTEIRO),
    ])
    p.filtros(_filtros_legiveis(filtros))
    if truncado:
        p.nota("Arquivo limitado às 50.000 ligações mais recentes: filtre um período menor para ver todas.")
    colunas = [
        Coluna("Data/Hora", 17, DATAHORA, "center"), Coluna("ID Ligação", 13, "0", "center"),
        Coluna("Equipe", 22), Coluna("Operador", 26), Coluna("Cliente", 26), Coluna("Telefone", 15, None, "center"),
        Coluna("Tabulação do operador", 30), Coluna("Resultado (monitoria)", 20), Coluna("Subcategoria", 24),
        Coluna("Divergência", 12, None, "center"), Coluna("Gravidade", 11, None, "center"),
        Coluna("Detalhe da divergência", 44), Coluna("Não ligar", 10, None, "center"),
        Coluna("Duração", 10, DURACAO, "center", total="soma"), Coluna("Status", 20),
        Coluna("Avaliada por", 20), Coluna("Nota do script", 12, DECIMAL, "center", total="media"),
        Coluna("BenCrivo", 10, None, "center", link=True),
    ]
    linhas = []
    for c in rows:
        a = avals.get(c.avaliacao_id) if c.avaliacao_id else None
        linhas.append([
            c.data_ligacao, c.id_ligacao or c.id, c.grupo_origem or "", c.operador_nome or "",
            c.cliente_identificado or c.nome_esperado or "", c.telefone or "", c.tabulacao_operador or "",
            label_cat(c.categoria) if c.categoria else "", label_sub(c.categoria, c.subcategoria) if c.categoria and c.subcategoria else "",
            sim_nao(c.divergencia_tabulacao), GRAVIDADE.get(c.divergencia_gravidade or "", ""),
            c.divergencia_detalhe or "", sim_nao(c.pediu_nao_ligar), seg(c.duracao_segundos),
            STATUS.get(c.status, c.status), (a.monitora_nome if a else "") or "", a.nota if a and a.nota is not None else None,
            _link(f"/ligacoes?ligacao={c.id}"),
        ])
    ws = p.tabela("Ligações", colunas, linhas, destaques=[
        Destaque('$K2="Alta"'), Destaque('$K2="Média"', AMBAR_SUAVE, AMBAR, False), Destaque('$M2="Sim"', AMBAR_SUAVE, AMBAR, coluna="M")],
        escala_cor=(17, 40, 70, 100),
        legenda="Linha vermelha: divergência alta · linha amarela: divergência média · célula amarela: pediu para não ligar. Use os filtros do cabeçalho.")
    # por resultado (gráfico)
    cont = Counter(label_cat(c.categoria) for c in rows if c.status == "avaliada" and c.categoria)
    if cont:
        aba = p.tabela("Por resultado", [Coluna("Resultado", 26), Coluna("Ligações", 12, INTEIRO, "center", total="soma")],
                       [[k, v] for k, v in cont.most_common()])
        p.grafico(aba, "Ligações avaliadas por resultado", 1, 2, len(cont) + 1, eixo="ligações")
    ops = defaultdict(lambda: [0, 0])
    for c in rows:
        if c.status == "avaliada" and c.operador_nome:
            ops[c.operador_nome][0] += 1
            ops[c.operador_nome][1] += int(bool(c.divergencia_tabulacao))
    if ops:
        lin = sorted(([o, n, d, round(100 * d / n, 1)] for o, (n, d) in ops.items()), key=lambda x: -x[3])
        aba = p.tabela("Por operador", [Coluna("Operador", 28), Coluna("Avaliadas", 12, INTEIRO, "center", total="soma"),
                                        Coluna("Divergentes", 12, INTEIRO, "center", total="soma"),
                                        Coluna("Divergência", 12, PCT, "center")], lin,
                       destaques=[Destaque(f"$D2>={settings.alerta_operador_taxa}")])
        p.grafico(aba, "Divergência por operador (%)", 1, 4, min(len(lin), 15) + 1, eixo="%")
    return p.bytes()


# --------------------------------------------------------------------------- avaliações (supervisão)
def avaliacoes(rows: list[tuple], ciencias: dict, resumo: dict, filtros: dict, autor: str | None) -> bytes:
    p = Pasta("Avaliações da monitoria", "Aderência ao script, feedback e ciência do supervisor", autor)
    p.indicadores([
        ("Avaliações", resumo["avaliacoes"], INTEIRO), ("Nota média", resumo["nota_media"], DECIMAL),
        ("Com falha crítica", resumo["falha_critica_pct"], PCT), ("Falhas críticas", resumo["falhas_criticas"], INTEIRO),
        ("Aguardando ciência", resumo["sem_ciencia"], INTEIRO),
    ])
    p.filtros(_filtros_legiveis(filtros))
    colunas = [
        Coluna("Data/Hora", 17, DATAHORA, "center"), Coluna("ID Ligação", 13, "0", "center"), Coluna("Equipe", 22),
        Coluna("Operador", 26), Coluna("Nota", 9, DECIMAL, "center", total="media"),
        Coluna("Falha crítica", 11, None, "center"), Coluna("Desfecho", 13, None, "center"),
        Coluna("Resultado", 18), Coluna("Tabulação do operador", 28), Coluna("Monitora", 20),
        Coluna("Pontos fortes", 36), Coluna("A melhorar", 36), Coluna("Observação", 36),
        Coluna("Ciência", 10, None, "center"), Coluna("Ciência por", 20), Coluna("Devolutiva ao operador", 40),
        Coluna("BenCrivo", 10, None, "center", link=True),
    ]
    linhas = []
    for a, c in rows:
        ci = ciencias.get(a.id)
        linhas.append([c.data_ligacao, c.id_ligacao or c.id, c.grupo_origem or "", c.operador_nome or "", a.nota,
                       sim_nao(a.falha_critica), DESFECHO.get(a.desfecho or "", ""), label_cat(a.categoria) if a.categoria else "",
                       c.tabulacao_operador or "", a.monitora_nome or "", a.feedback_fortes or "", a.feedback_melhorar or "",
                       a.observacao or "", sim_nao(ci), ci.usuario_nome if ci else "", (ci.devolutiva or "") if ci else "",
                       _link(f"/monitoria/avaliar/{c.id}")])
    p.tabela("Avaliações", colunas, linhas, destaques=[Destaque('$F2="Sim"'), Destaque('$N2="Não"', AMBAR_SUAVE, AMBAR, True, coluna="N")],
             escala_cor=(5, 40, 70, 100),
             legenda="Linha vermelha: falha crítica (documento, anuência ou texto de confirmação) · célula amarela: sem ciência do supervisor.")
    ops = resumo["operadores"]
    if ops:
        aba = p.tabela("Por operador", [
            Coluna("Operador", 28), Coluna("Equipe", 22), Coluna("Avaliações", 12, INTEIRO, "center", total="soma"),
            Coluna("Nota média", 12, DECIMAL, "center"), Coluna("Falhas críticas", 13, INTEIRO, "center", total="soma"),
            Coluna("Sem ciência", 12, INTEIRO, "center", total="soma")],
            [[o["operador"], o["grupo"] or "", o["avaliacoes"], o["nota_media"], o["falhas_criticas"], o["sem_ciencia"]] for o in ops],
            destaques=[Destaque("$E2>0")], escala_cor=(4, 40, 70, 100))
        p.grafico(aba, "Nota média por operador (menor primeiro)", 1, 4, min(len(ops), 20) + 1, eixo="nota", maximo=100)
    if resumo["itens"]:
        p.tabela("Trechos mais errados", [
            Coluna("Trecho do script", 70), Coluna("Bloco", 24), Coluna("Crítico", 9, None, "center"),
            Coluna("Avaliados", 11, INTEIRO, "center"), Coluna("Errou", 9, INTEIRO, "center"),
            Coluna("% erro", 9, PCT, "center"), Coluna("Divergência", 12, INTEIRO, "center"), Coluna("% diverg.", 10, PCT, "center")],
            [[i["texto"], i["secao"], sim_nao(i["critico"]), i["avaliados"], i["errou"], i["erro_pct"], i["divergencia"],
              i["divergencia_pct"]] for i in resumo["itens"]], destaques=[Destaque('$C2="Sim"')])
    if resumo["evolucao"]:
        aba = p.tabela("Por semana", [Coluna("Semana de", 13, "dd/mm/yyyy", "center"),
                                      Coluna("Avaliações", 12, INTEIRO, "center", total="soma"),
                                      Coluna("Nota média", 12, DECIMAL, "center"), Coluna("Falhas críticas", 13, INTEIRO, "center", total="soma")],
                       [[date.fromisoformat(e["semana"]), e["avaliacoes"], e["nota_media"], e["falhas_criticas"]] for e in resumo["evolucao"]])
        p.grafico(aba, "Nota média por semana", 1, 3, len(resumo["evolucao"]) + 1, tipo="linha", maximo=100)
    return p.bytes()


# --------------------------------------------------------------------------- ponto
def ponto_dia(linhas: list, dia: date, completo: bool, grupo: str | None, autor: str | None) -> bytes:
    r = ponto.resumo(linhas, completo)
    p = Pasta(f"Controle de ponto · {dia.strftime('%d/%m/%Y')}",
              "Entradas, saídas, almoço e pausas" if completo else "Entradas do dia (dia em andamento)", autor)
    itens = [("Colaboradores", r["operadores"], INTEIRO), ("Presentes", r["presentes"], INTEIRO), ("Atrasos", r["atrasos"], INTEIRO)]
    if completo:
        itens += [("Almoço médio", seg(r["almoco_medio_seg"]), "[h]:mm"), ("Almoço acima de 1h", r["almoco_acima_1h"], INTEIRO),
                  ("TMP médio", seg(r["tmp_medio_seg"]), DURACAO)]
    p.indicadores(itens)
    p.filtros([("Dia", dia.strftime("%d/%m/%Y"))] + ([("Equipe", grupo)] if grupo else []))
    if completo:
        colunas = [Coluna("Colaborador", 34), Coluna("Equipe", 22), Coluna("Entrada", 10, HORA, "center"),
                   Coluna("Saída", 10, HORA, "center"), Coluna("Jornada", 10, HORA, "center"),
                   Coluna("Almoço início", 13, HORA, "center"), Coluna("Almoço fim", 12, HORA, "center"),
                   Coluna("Tempo de almoço", 14, DURACAO, "center", total="media"),
                   Coluna("TMP", 11, DURACAO, "center", total="media"), Coluna("QTP", 8, INTEIRO, "center", total="media"),
                   Coluna("Atraso (min)", 12, INTEIRO, "center", total="soma"), Coluna("Observação", 24)]
        dados = [[v.operador, v.grupo or "", seg(v.entrada), seg(v.saida), seg(v.jornada_seg),
                  v.almoco_inicio.time() if v.almoco_inicio else None, v.almoco_fim.time() if v.almoco_fim else None,
                  seg(v.almoco_seg), seg(v.tmp_seg), v.qtp, v.atraso_min or None,
                  f"Atraso de {v.atraso_min} min" if v.atraso_min else ""] for v in linhas]
        destaques = [Destaque("$K2>0"), Destaque("$H2>1/24", AMBAR_SUAVE, AMBAR, False)]
        legenda = ("Vermelho: atraso (acima da tolerância do turno) · amarelo: almoço acima de 1h. "
                   "TMP = tempo nas pausas que contam; QTP = quantidade dessas pausas.")
    else:
        colunas = [Coluna("Colaborador", 34), Coluna("Equipe", 22), Coluna("Entrada", 10, HORA, "center"),
                   Coluna("Atraso (min)", 12, INTEIRO, "center", total="soma"), Coluna("Observação", 24)]
        dados = [[v.operador, v.grupo or "", seg(v.entrada), v.atraso_min or None,
                  f"Atraso de {v.atraso_min} min" if v.atraso_min else ("Sem entrada" if v.entrada is None else "")] for v in linhas]
        destaques, legenda = [Destaque("$D2>0")], "Vermelho: atraso (acima da tolerância do turno)."
    p.tabela(f"Ponto {dia.strftime('%d-%m')}", colunas, dados, destaques=destaques, legenda=legenda)
    por_equipe: dict[str, list] = defaultdict(lambda: [0, 0, 0])
    for v in linhas:
        e = por_equipe[v.grupo or "Sem equipe"]
        e[0] += int(v.entrada is not None)
        e[1] += int(bool(v.atraso_min))
        e[2] += int((v.almoco_seg or 0) > 3600)
    if por_equipe:
        cols = [Coluna("Equipe", 26), Coluna("Presentes", 11, INTEIRO, "center", total="soma"),
                Coluna("Atrasos", 10, INTEIRO, "center", total="soma")]
        if completo:
            cols.append(Coluna("Almoço > 1h", 12, INTEIRO, "center", total="soma"))
        aba = p.tabela("Por equipe", cols, [[k, *(v if completo else v[:2])] for k, v in sorted(por_equipe.items())],
                       destaques=[Destaque("$C2>0")])
        p.grafico(aba, "Atrasos por equipe", 1, 3, len(por_equipe) + 1, eixo="atrasos")
    return p.bytes()


# --------------------------------------------------------------------------- lista do .zip
def lista_gravacoes(itens: list[tuple], autor: str | None) -> bytes:
    """`itens` = (ligação, avaliação, caminho no .zip, tem gravação[, por que ficou de fora]). Os links abrem o áudio
    na pasta extraída; a que ficou de fora mostra o motivo (sem gravação, o Argus não tem, falha no download...)."""
    itens = [(*i, None)[:5] for i in itens]
    p = Pasta("Gravações exportadas", "Pastas: Equipe / Operador / Cliente / Tabulação", autor)
    incl = sum(1 for *_, ok, _m in itens if ok)
    p.indicadores([("Ligações", len(itens), INTEIRO), ("Gravações no arquivo", incl, INTEIRO),
                   ("Sem gravação", len(itens) - incl, INTEIRO),
                   ("Equipes", len({c.grupo_origem for c, *_ in itens}), INTEIRO),
                   ("Operadores", len({c.operador_nome for c, *_ in itens}), INTEIRO)])
    p.nota("Extraia o .zip e abra esta planilha na pasta extraída: o link de cada linha toca a gravação.")
    colunas = [Coluna("Gravação", 11, None, "center", link=True), Coluna("Data/Hora", 17, DATAHORA, "center"),
               Coluna("ID Ligação", 13, "0", "center"), Coluna("Equipe", 22), Coluna("Operador", 26),
               Coluna("Cliente", 26), Coluna("Telefone", 15, None, "center"), Coluna("Tabulação do operador", 30),
               Coluna("Resultado (monitoria)", 20), Coluna("Nota do script", 12, DECIMAL, "center", total="media"),
               Coluna("Duração", 10, DURACAO, "center", total="soma"), Coluna("Arquivo no .zip", 60)]
    linhas = [[("Ouvir", caminho) if ok else ("—", None), c.data_ligacao, c.id_ligacao or c.id, c.grupo_origem or "",
               c.operador_nome or "", c.cliente_identificado or c.nome_esperado or "", c.telefone or "",
               c.tabulacao_operador or "", label_cat(c.categoria) if c.categoria else "",
               a.nota if a and a.nota is not None else None, seg(c.duracao_segundos),
               caminho if ok else (motivo or "sem gravação no servidor")] for c, a, caminho, ok, motivo in itens]
    p.tabela("Gravações", colunas, linhas, destaques=[Destaque('$A2="—"', AMBAR_SUAVE, AMBAR, False)],
             escala_cor=(10, 40, 70, 100),
             legenda="Amarelo: gravação que não está no .zip; a última coluna diz por quê.")
    por = Counter((c.grupo_origem or "Sem equipe", c.operador_nome or "Sem operador") for c, *_ in itens)
    aba = p.tabela("Por operador", [Coluna("Equipe", 24), Coluna("Operador", 28),
                                    Coluna("Ligações", 11, INTEIRO, "center", total="soma")],
                   [[e, o, n] for (e, o), n in sorted(por.items())])
    p.grafico(aba, "Ligações por operador", 2, 3, min(len(por), 20) + 1, eixo="ligações")
    return p.bytes()


# --------------------------------------------------------------------------- desempenho (L7)
_FORMATOS = {"duracao": DURACAO, "segundos": DECIMAL, "pct": PCT, "decimal": DECIMAL, "inteiro": INTEIRO}
_SENTIDO = {"max": "Não passar de", "min": "No mínimo"}


def _num(col: "desemp.Col", v):
    """Valor da célula na unidade da planilha (durações viram fração de dia, como o Excel guarda)."""
    return seg(v) if col.formato == "duracao" and v is not None else v


def _letra(j: int) -> str:
    from openpyxl.utils import get_column_letter

    return get_column_letter(j)


def _destaques_desempenho(linhas: list[dict], primeira_coluna: int) -> list[Destaque]:
    """Uma regra vermelha e uma âmbar por coluna e por trecho de linhas com a mesma meta (a meta muda de equipe para equipe)."""
    out = []
    for j, col in enumerate(desemp.COLUNAS, start=primeira_coluna):
        letra, i = _letra(j), 0
        while i < len(linhas):
            meta = linhas[i]["celulas"][col.chave]["meta"]
            k = i
            while k + 1 < len(linhas) and linhas[k + 1]["celulas"][col.chave]["meta"] == meta:
                k += 1
            lim = desemp.limiares(col, meta)
            if lim:
                sentido, atencao, ruim = lim
                f = 1 / 86400 if col.formato == "duracao" else 1
                de, ate, ref = i + 2, k + 2, f"{letra}{i + 2}"
                op = ">" if sentido == "max" else "<"
                for alvo, cor_f, cor_t in ((ruim, VERMELHO_SUAVE, VERMELHO), (atencao, AMBAR_SUAVE, AMBAR)):
                    out.append(Destaque(f"AND(ISNUMBER({ref}),{ref}{op}{alvo * f!r})", cor_f, cor_t, alvo is ruim,
                                        coluna=letra, de=de, ate=ate))
            i = k + 1
    return out


def _aba_desempenho(p: Pasta, nome: str, d: dict, equipe: bool, legenda: str):
    primeira = ("Equipe", "Operadores") if equipe else ("Operador", "Equipe")
    colunas = [Coluna(primeira[0], 28), Coluna(primeira[1], 16 if equipe else 22, INTEIRO if equipe else None, "center" if equipe else "left")]
    for c in desemp.COLUNAS:
        colunas.append(Coluna(f"{c.grupo}\n{c.rotulo}", 12 if len(c.rotulo) < 14 else 15, _FORMATOS[c.formato], "center"))
    linhas = d["linhas"] if equipe else sorted(d["linhas"], key=lambda r: ((r["equipe"] or "").casefold(), r["nome"].casefold()))
    dados = [[r["nome"], r["operadores"] if equipe else r["equipe"] or ""] +
             [_num(c, r["celulas"][c.chave]["v"]) for c in desemp.COLUNAS] for r in linhas]
    ws = p.tabela(nome, colunas, dados, destaques=_destaques_desempenho(linhas, 3), legenda=legenda)
    if dados:  # linha de totais ponderados (soma de numeradores e denominadores), fora do filtro
        t, r = d["totais"], len(dados) + 2
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

        valores = ["Total", t["operadores"] if equipe else ""] + [_num(c, t["celulas"][c.chave]["v"]) for c in desemp.COLUNAS]
        for j, (c, v) in enumerate(zip(colunas, valores), start=1):
            cel = ws.cell(r, j, v)
            cel.font = Font(name=FONTE, size=10, bold=True, color=AZUL_ESCURO)
            cel.fill = PatternFill("solid", start_color="FFE8F1FB", end_color="FFE8F1FB")
            cel.border = Border(top=Side(style="medium", color="FF0756A8"))
            cel.alignment = Alignment(horizontal=c.alinhar, vertical="center")
            if c.formato:
                cel.number_format = c.formato
        ws.freeze_panes = "C2"
    return ws


def desempenho(db, dados: "desemp.Dados", autor: str | None) -> bytes:
    """Painel de desempenho em Excel: Resumo, Operadores, Equipes e Metas (legenda das cores)."""
    ops, eqs = desemp.montar(dados, "operador"), desemp.montar(dados, "equipe")
    t = ops["totais"]["celulas"]
    v = lambda k: t[k]["v"]  # noqa: E731
    p = Pasta("Desempenho dos operadores",
              f"{dados.ini.strftime('%d/%m/%Y')} a {dados.fim.strftime('%d/%m/%Y')} · indicadores por operador e por equipe", autor)
    p.indicadores([
        ("Operadores", len(ops["linhas"]), INTEIRO), ("Ligações", v("ligacoes"), INTEIRO),
        ("TMA", seg(v("tma")), DURACAO), ("Nota média", v("nota"), DECIMAL),
        ("% divergência", v("divergencia"), PCT), ("Falhas críticas", v("falhas"), INTEIRO),
        ("Atrasos", v("atrasos"), INTEIRO), ("Vendas", v("vendas"), INTEIRO),
        ("Avaliações", v("avaliacoes"), INTEIRO), ("Tempo de reação (s)", v("reacao"), DECIMAL),
        ("% mudas", v("mudas"), PCT), ("Apontamentos críticos", v("apont_criticos"), INTEIRO),
    ])
    p.filtros([("De", dados.ini.strftime("%d/%m/%Y")), ("Até", dados.fim.strftime("%d/%m/%Y"))]
              + ([("Equipe", dados.grupo_filtro if isinstance(dados.grupo_filtro, str) else ", ".join(dados.grupo_filtro))] if dados.grupo_filtro else []))
    p.nota("Vermelho: fora da meta e da faixa de atenção · âmbar: acima do limite, dentro da faixa de atenção. "
           "Cada operador é comparado com a meta da própria equipe (aba Metas).")
    leg = ("Vermelho: fora da meta · âmbar: atenção (perto da meta) · sem cor: dentro da meta ou sem meta. "
           "Linha Total: soma dos numeradores e denominadores, ponderada pelo volume de cada indicador. TMO ainda não disponível no Argus.")
    _aba_desempenho(p, "Operadores", ops, False, leg)
    aba = _aba_desempenho(p, "Equipes", eqs, True, leg)
    p.grafico(aba, "Ligações por equipe", 1, 3, len(eqs["linhas"]) + 1, eixo="ligações")
    gravadas = metas.definidos(db)
    linhas = []
    for c in desemp.COLUNAS:
        if not (c.meta or c.zero):
            continue
        sentido = "max" if c.zero else metas.METAS[c.meta][2]
        faixa = 0 if c.zero else metas.METAS[c.meta][4]
        por_equipe = "; ".join(f"{g}: {x:g}" for (k, g), x in sorted(gravadas.items()) if k == c.meta and g != metas.GLOBAL)
        meta = dados.m.da_coluna(c, None)  # na unidade da coluna (TMP em segundos)
        linhas.append([f"{c.grupo} · {c.rotulo}", _SENTIDO[sentido], "qualquer valor > 0" if c.zero else "desligada" if meta is None else meta,
                       "ocorrências" if c.zero else c.unidade, faixa, por_equipe or "—"])
    p.tabela("Metas", [Coluna("Indicador", 34), Coluna("Regra", 16), Coluna("Meta global", 16, "General", "center"),
                       Coluna("Unidade", 10, None, "center"), Coluna("Faixa de atenção (%)", 14, INTEIRO, "center"),
                       Coluna("Metas por equipe", 60)], linhas,
             legenda="Metas editáveis em Configuração. A faixa de atenção é quanto além da meta ainda é só atenção (âmbar). "
                     "Ligação curta = abaixo de %s s (TMA considera só as demais)." % f"{dados.m('curta_seg'):g}")
    return p.bytes()
