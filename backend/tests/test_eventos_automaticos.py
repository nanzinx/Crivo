"""L6b: apontamentos automáticos (atraso, TMA, nota baixa...) gerados a partir do ponto, das ligações e das avaliações."""
import itertools
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import (Avaliacao, Call, EventoTipo, Meta, Operador, OperadorEvento, PontoGrupo, PontoImportacao,
                        PontoJornada, PontoPausa, agora)
from app.services import eventos, metas
from app.services.ponto import chave
from helpers import criar, login

_ids = itertools.count(9_300_000)
D0 = date(2025, 3, 3)  # os dias de 2025-03-01 a 2025-03-31 são só destes testes (a fixture limpa tudo no intervalo)
G1, G2 = "AUTO EQUIPE 1", "AUTO EQUIPE 2"
HORA = lambda h, m=0: h * 3600 + m * 60  # noqa: E731


def _limpar():
    ini, fim = datetime(2025, 3, 1), datetime(2025, 4, 1)
    with SessionLocal() as db:
        db.execute(delete(OperadorEvento).where(OperadorEvento.data >= date(2025, 3, 1), OperadorEvento.data < date(2025, 4, 1)))
        ids = list(db.scalars(select(Call.id).where(Call.data_ligacao >= ini, Call.data_ligacao < fim)))
        if ids:
            db.execute(delete(Avaliacao).where(Avaliacao.call_id.in_(ids)))
            db.execute(delete(Call).where(Call.id.in_(ids)))
        imps = list(db.scalars(select(PontoImportacao.id).where(PontoImportacao.data_ref >= date(2025, 3, 1),
                                                                PontoImportacao.data_ref < date(2025, 4, 1))))
        if imps:
            db.execute(delete(PontoJornada).where(PontoJornada.importacao_id.in_(imps)))
            db.execute(delete(PontoPausa).where(PontoPausa.importacao_id.in_(imps)))
            db.execute(delete(PontoImportacao).where(PontoImportacao.id.in_(imps)))
        db.execute(delete(Meta).where(Meta.grupo.in_([G1, G2])))
        db.execute(delete(Operador).where(Operador.grupo.in_([G1, G2])))
        db.execute(delete(PontoGrupo).where(PontoGrupo.grupo.in_([G1, G2])))
        for t in db.scalars(select(EventoTipo).where(EventoTipo.origem == "automatico")):
            t.ativo = t.codigo != "falta"
        db.commit()


@pytest.fixture(autouse=True)
def limpo():
    _limpar()
    with SessionLocal() as db:
        for g in (G1, G2):
            db.add(PontoGrupo(grupo=g, incluir=True, entrada_prevista="08:00", tolerancia_min=10))
        db.commit()
    yield
    _limpar()


def _op(nome, grupo=G1, ativo=True):
    with SessionLocal() as db:
        if not db.get(Operador, chave(nome)):
            db.add(Operador(chave=chave(nome), nome=nome, grupo=grupo, ativo=ativo))
            db.commit()


def _jornada(dia, nome, entrada, grupo=G1, saida=HORA(17)):
    """Substitui a jornada do operador no dia (como reimportar o CSV do ponto)."""
    with SessionLocal() as db:
        imp = db.scalars(select(PontoImportacao).where(PontoImportacao.tipo == "ponto", PontoImportacao.data_ref == dia)).first()
        if imp is None:
            imp = PontoImportacao(tipo="ponto", data_ref=dia, arquivo="t.csv")
            db.add(imp)
            db.flush()
        db.execute(delete(PontoJornada).where(PontoJornada.importacao_id == imp.id, PontoJornada.operador == nome))
        if entrada is not None:
            db.add(PontoJornada(importacao_id=imp.id, data=dia, grupo=grupo, operador=nome, entrada_seg=entrada, saida_seg=saida))
        db.commit()


def _pausa(dia, nome, descricao, minutos, grupo=G1):
    with SessionLocal() as db:
        imp = db.scalars(select(PontoImportacao).where(PontoImportacao.tipo == "pausas", PontoImportacao.data_ref == dia)).first()
        if imp is None:
            imp = PontoImportacao(tipo="pausas", data_ref=dia, arquivo="p.csv")
            db.add(imp)
            db.flush()
        ini = datetime(dia.year, dia.month, dia.day, 12, 0)
        db.add(PontoPausa(importacao_id=imp.id, data=dia, grupo=grupo, operador=nome, descricao=descricao, inicio=ini,
                          fim=ini + timedelta(minutes=minutos), segundos=minutos * 60))
        db.commit()


def _meta(grupo, **kw):
    with SessionLocal() as db:
        for k, v in kw.items():
            metas.definir(db, k, v, grupo)
        db.commit()


def _ligacoes(dia, nome, duracoes, grupo=G1, reacao=None, hora=10):
    ids = []
    with SessionLocal() as db:
        for i, d in enumerate(duracoes):
            c = Call(id_ligacao=next(_ids), status="pendente_avaliacao", operador_nome=nome, grupo_origem=grupo,
                     data_ligacao=datetime(dia.year, dia.month, dia.day, hora, i % 60), duracao_segundos=d,
                     tempo_reacao_operador=reacao)
            db.add(c)
            db.flush()
            ids.append(c.id)
        db.commit()
    return ids


def _avaliar(dia, call_id, nota, falha=False):
    with SessionLocal() as db:
        c = db.get(Call, call_id)
        a = Avaliacao(call_id=call_id, status="finalizada", nota=nota, falha_critica=falha, categoria="EM_NEGOCIACAO",
                      finalizada_em=datetime(dia.year, dia.month, dia.day, 15, 0))
        db.add(a)
        db.flush()
        c.avaliacao_id, c.status = a.id, "avaliada"
        db.commit()


def _gerar(dia, parcial=False) -> dict:
    with SessionLocal() as db:
        r = eventos.gerar_automaticos(db, dia, parcial=parcial)
        db.commit()
    return r


def _evs(tipo=None, dia=None, operador=None):
    with SessionLocal() as db:
        q = select(OperadorEvento).where(OperadorEvento.origem == "automatico", OperadorEvento.data >= date(2025, 3, 1),
                                         OperadorEvento.data < date(2025, 4, 1))
        if tipo:
            q = q.where(OperadorEvento.tipo == tipo)
        if dia:
            q = q.where(OperadorEvento.data == dia)
        if operador:
            q = q.where(OperadorEvento.operador_chave == chave(operador))
        return list(db.scalars(q.order_by(OperadorEvento.id)))


def _tipo_ativo(codigo, ativo):
    with SessionLocal() as db:
        db.get(EventoTipo, codigo).ativo = ativo
        db.commit()


def test_seed_cria_tipos_automaticos_e_nao_mexe_no_que_o_admin_editou():
    with SessionLocal() as db:
        tipos = {t.codigo: t for t in db.scalars(select(EventoTipo).where(EventoTipo.origem == "automatico"))}
        assert {"atraso", "falta", "pausa_excedida", "tma_acima", "tempo_reacao_alto", "nota_baixa", "falha_critica",
                "divergencia_tabulacao", "nao_ligar_ignorado", "ligacoes_curtas", "mudas_excesso",
                "baixo_volume"} <= set(tipos)
        assert "tmo_acima" not in tipos, "sem dado de pós-atendimento, não há TMO"
        assert eventos.seed_tipos(db) is False
        assert tipos["falha_critica"].gravidade_padrao == "critico" and tipos["nao_ligar_ignorado"].gravidade_padrao == "critico"


def test_atraso_gera_um_evento_por_dia_idempotente():
    _op("Ana Atraso")
    _jornada(D0, "Ana Atraso", HORA(8, 25))
    _jornada(D0 + timedelta(days=1), "Ana Atraso", HORA(8, 5))  # dentro da tolerância
    _jornada(D0 + timedelta(days=2), "Ana Atraso", HORA(9, 0))
    r1 = _gerar(D0)
    assert r1["criados"] == 1
    r2 = _gerar(D0)
    assert (r2["criados"], r2["atualizados"], r2["anulados"], r2["reabertos"]) == (0, 0, 0, 0)
    assert _gerar(D0 + timedelta(days=1))["criados"] == 0
    assert _gerar(D0 + timedelta(days=2))["criados"] == 1
    assert len(_evs("atraso")) == 2
    e = _evs("atraso", D0)[0]
    assert (e.origem, e.dedup, e.valor, e.meta, e.gravidade, e.grupo) == (
        "automatico", f"atraso:{chave('Ana Atraso')}:{D0.isoformat()}", 25.0, 10.0, "atencao", G1)
    assert "25 min" in e.titulo and e.anulado_em is None
    assert _evs("atraso", D0 + timedelta(days=2))[0].gravidade == "critico", "mais de 30 min de atraso"


@pytest.mark.parametrize("tolerancia,entrada,gravidade", [(0, HORA(8, 10), "info"), (10, HORA(8, 11), "atencao"),
                                                           (10, HORA(8, 30), "atencao"), (10, HORA(8, 31), "critico")])
def test_gravidade_do_atraso_pelos_minutos(tolerancia, entrada, gravidade):
    with SessionLocal() as db:
        db.get(PontoGrupo, G1).tolerancia_min = tolerancia
        db.commit()
    _op("Bia Gravidade")
    _jornada(D0, "Bia Gravidade", entrada)
    _gerar(D0)
    assert _evs("atraso")[0].gravidade == gravidade


def test_reimportar_ponto_sem_atraso_anula():
    _op("Caio Reimporta")
    _jornada(D0, "Caio Reimporta", HORA(8, 30))
    _gerar(D0)
    assert _evs("atraso")[0].anulado_em is None
    _jornada(D0, "Caio Reimporta", HORA(8, 2))  # reimportou com o horário corrigido
    r = _gerar(D0)
    e = _evs("atraso")[0]
    assert r["anulados"] == 1 and e.anulado_em and e.anulado_por == eventos.SISTEMA
    assert e.anulado_motivo == "condição deixou de existir"
    assert _gerar(D0)["anulados"] == 0, "já anulado: não anula de novo"
    _jornada(D0, "Caio Reimporta", HORA(8, 45))  # a condição voltou: reabre o mesmo evento
    r = _gerar(D0)
    e = _evs("atraso")[0]
    assert r["reabertos"] == 1 and len(_evs("atraso")) == 1
    assert e.anulado_em is None and e.anulado_por is None and e.valor == 45.0


def test_anulado_manual_nao_volta():
    _op("Davi Manual")
    _jornada(D0, "Davi Manual", HORA(8, 30))
    _gerar(D0)
    with SessionLocal() as db:
        ev = db.scalars(select(OperadorEvento).where(OperadorEvento.tipo == "atraso", OperadorEvento.data == D0)).first()
        eventos.anular(db, ev, "Atraso justificado (consulta médica)", "Supervisora Lia")
        db.commit()
    r = _gerar(D0)
    assert (r["criados"], r["reabertos"], r["atualizados"]) == (0, 0, 0) and r["ignorados"] == 1
    _jornada(D0, "Davi Manual", HORA(9, 30))  # a condição piorou: continua anulado
    _gerar(D0)
    evs = _evs("atraso")
    assert len(evs) == 1 and evs[0].anulado_por == "Supervisora Lia" and evs[0].valor == 30.0
    _jornada(D0, "Davi Manual", HORA(8, 0))  # sumiu: não vira "sistema" por cima do manual
    _gerar(D0)
    assert _evs("atraso")[0].anulado_por == "Supervisora Lia"


def test_tma_respeita_amostra_minima():
    _op("Eva Tma")
    _meta(G1, tma_max_seg=300, amostra_minima=10, curta_seg=10)
    _ligacoes(D0, "Eva Tma", [400] * 9 + [3, 4])  # 9 longas (as curtas não entram no TMA): amostra insuficiente
    assert _gerar(D0)["criados"] == 0
    _ligacoes(D0, "Eva Tma", [400])
    assert _gerar(D0)["criados"] == 1
    e = _evs("tma_acima")[0]
    assert (e.valor, e.meta, e.grupo, e.gravidade) == (400.0, 300.0, G1, "atencao") and e.detalhe == {"ligacoes": 10}
    _meta(G1, tma_max_seg=450)  # a meta subiu: a condição deixa de existir
    assert _gerar(D0)["anulados"] == 1


def test_meta_da_equipe_vale_no_evento():
    _op("Fabio Equipe", G1)
    _op("Gina Equipe", G2)
    _meta(G1, tma_max_seg=200, amostra_minima=3)
    _meta(G2, tma_max_seg=500, amostra_minima=3)
    _ligacoes(D0, "Fabio Equipe", [300] * 3, G1)
    _ligacoes(D0, "Gina Equipe", [300] * 3, G2)
    _gerar(D0)
    evs = _evs("tma_acima")
    assert [(e.operador_nome, e.meta, e.grupo) for e in evs] == [("Fabio Equipe", 200.0, G1)]


def test_nota_baixa_vincula_pior_ligacao():
    _op("Hugo Nota")
    _meta(G1, nota_minima=70)
    ids = _ligacoes(D0, "Hugo Nota", [200, 200, 200])
    for cid, nota in zip(ids, (50, 30, 90)):
        _avaliar(D0, cid, nota)
    _gerar(D0)
    e = _evs("nota_baixa")[0]
    assert (e.valor, e.meta, e.call_id) == (30.0, 70.0, ids[1])
    assert e.detalhe["quantidade"] == 2 and e.detalhe["avaliadas"] == 3 and set(e.detalhe["calls"]) == {ids[0], ids[1]}
    assert not _evs("falha_critica")


def test_falha_critica_e_critica():
    _op("Iara Falha")
    ids = _ligacoes(D0, "Iara Falha", [200])
    _avaliar(D0, ids[0], 95, falha=True)
    _gerar(D0)
    e = _evs("falha_critica")[0]
    assert e.gravidade == "critico" and e.call_id == ids[0] and not _evs("nota_baixa")


def test_tipo_desativado_nao_gera():
    _op("Joao Desativado")
    _jornada(D0, "Joao Desativado", HORA(9, 0))
    _tipo_ativo("atraso", False)
    assert _gerar(D0)["criados"] == 0 and not _evs("atraso")
    _tipo_ativo("atraso", True)
    assert _gerar(D0)["criados"] == 1


def test_falta_desativada_por_padrao():
    with SessionLocal() as db:
        assert db.get(EventoTipo, "falta").ativo is False, "nasce desligado"
    _op("Kleber Falta")
    _op("Lia Presente")
    anterior = D0 - timedelta(days=3)
    _jornada(anterior, "Kleber Falta", HORA(8, 0))
    _jornada(D0, "Lia Presente", HORA(8, 0))  # há ponto no dia, mas o Kleber não aparece
    assert _gerar(D0)["criados"] == 0 and not _evs("falta")
    _tipo_ativo("falta", True)
    _gerar(D0)
    evs = _evs("falta")
    assert [e.operador_nome for e in evs] == ["Kleber Falta"] and evs[0].grupo == G1
    _jornada(D0, "Kleber Falta", HORA(8, 0))  # reimportou com o Kleber presente
    assert _gerar(D0)["anulados"] == 1


def test_baixo_volume_so_com_jornada():
    _op("Marta Volume")
    _op("Nuno Sem Jornada")
    _op("Olga Zero")
    _meta(G1, ligacoes_min_dia=10)
    _jornada(D0, "Marta Volume", HORA(8, 0))
    _jornada(D0, "Olga Zero", HORA(8, 0))
    _ligacoes(D0, "Marta Volume", [60] * 3)
    _ligacoes(D0, "Nuno Sem Jornada", [60] * 2)  # ligou, mas não há jornada no ponto
    _gerar(D0)
    assert sorted(e.operador_nome for e in _evs("baixo_volume")) == ["Marta Volume", "Olga Zero"]
    e = _evs("baixo_volume", operador="Marta Volume")[0]
    assert (e.valor, e.meta) == (3.0, 10.0)
    _meta(G1, ligacoes_min_dia=0)  # meta desligada
    assert _gerar(D0)["anulados"] == 2


def test_pausa_excedida_so_com_pausas_importadas():
    _op("Paulo Pausa")
    _meta(G1, pausa_max_min=30, almoco_max_min=60)
    _jornada(D0, "Paulo Pausa", HORA(8, 0))
    assert _gerar(D0)["criados"] == 0, "sem pausas importadas no dia não dá para afirmar nada"
    _pausa(D0, "Paulo Pausa", "Banheiro", 45)
    _pausa(D0, "Paulo Pausa", "Almoço", 80)
    _gerar(D0)
    e = _evs("pausa_excedida")[0]
    assert (e.valor, e.meta) == (45.0, 30.0) and e.detalhe["almoco_seg"] == 80 * 60 and "almoço" in e.descricao


def test_dia_em_andamento_so_gera_ponto_e_avaliacao():
    _op("Rita Parcial")
    _meta(G1, tma_max_seg=100, amostra_minima=2)
    _jornada(D0, "Rita Parcial", HORA(9, 0))
    _ligacoes(D0, "Rita Parcial", [300, 300])
    r = _gerar(D0, parcial=True)
    assert r["criados"] == 1 and _evs("atraso") and not _evs("tma_acima")
    _gerar(D0)  # dia fechado: gera o TMA
    assert _evs("tma_acima")
    assert _gerar(D0, parcial=True)["anulados"] == 0, "o parcial não anula o que não avaliou"


def test_gerar_periodo_so_admin(monkeypatch):
    monkeypatch.setattr(settings, "auth_ativo", True)
    _op("Sara Periodo")
    _jornada(D0, "Sara Periodo", HORA(9, 0))
    _jornada(D0 + timedelta(days=1), "Sara Periodo", HORA(9, 0))
    fim = (D0 + timedelta(days=1)).isoformat()
    with TestClient(app) as c:
        for email, papel, esperado in (("sup.auto@x.com", "supervisor", 403), ("mon.auto@x.com", "monitora", 403),
                                       ("adm.auto@x.com", "admin", 200)):
            criar(email, papel, grupos=[G1] if papel == "supervisor" else None)
            c.cookies.clear()
            assert login(c, email).status_code == 200
            r = c.post("/api/v1/eventos/gerar", params={"data_inicio": D0.isoformat(), "data_fim": fim})
            assert r.status_code == esperado, (papel, r.text)
        corpo = r.json()
        assert corpo["criados"] == 2 and len(corpo["dias"]) == 2
        r = c.post("/api/v1/eventos/gerar", params={"data_inicio": D0.isoformat(), "data_fim": (D0 + timedelta(days=31)).isoformat()})
        assert r.status_code == 422, "máximo de 31 dias"
        r = c.post("/api/v1/eventos/gerar", params={"data_inicio": (agora().date() + timedelta(days=1)).isoformat()})
        assert r.status_code == 422
        lista = c.get("/api/v1/eventos", params={"origem": "automatico", "tipo": "atraso", "operador": "Sara Periodo"}).json()
        assert lista["total"] == 2 and all(i["origem"] == "automatico" for i in lista["itens"])


def test_notificacoes_trazem_apontamentos_criticos_recentes():
    _op("Tais Notifica")
    hoje = agora().date()
    k = chave("Tais Notifica")

    def ev(tipo, grav, titulo, dia):
        return OperadorEvento(operador_chave=k, operador_nome="Tais Notifica", grupo=G1, tipo=tipo, origem="automatico",
                              gravidade=grav, titulo=titulo, data=dia, dedup=f"{tipo}:{k}:{dia.isoformat()}")

    with SessionLocal() as db:
        db.add_all([ev("falha_critica", "critico", "Falha crítica na avaliação", hoje),
                    ev("atraso", "atencao", "Atraso", hoje),
                    ev("falha_critica", "critico", "Antiga", hoje - timedelta(days=5))])
        db.commit()
    try:
        with TestClient(app) as c:
            r = c.get("/api/v1/notificacoes").json()
        titulos = [a["titulo"] for a in r["apontamentos"] if a["operador"] == "Tais Notifica"]
        assert titulos == ["Falha crítica na avaliação"] and "itens" in r and "total" in r
    finally:
        with SessionLocal() as db:
            db.execute(delete(OperadorEvento).where(OperadorEvento.operador_chave == k))
            db.commit()
