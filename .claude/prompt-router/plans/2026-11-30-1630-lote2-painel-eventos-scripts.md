# Plano — Lote 2: painel, eventos, perfis, registro rápido, paginação, admin, scripts (URA/PDF)

## Resumo de Roteamento

```text
Routing: S3 Feature multi-arquivo | C=3 R=1 T=4 → L=high | quota não verificada
Optimizer: inline (escopo e decisões coletados na conversa)
Planner:   opus@high  (chain #2 — fable sem créditos)
Execution: sonnet@high (chain #1) por lote; opus@high para L2 (permissões) e L8 (migração de scripts)
Fallback:  opus@high  (chain #2)
Changed after optimization: Yes — tabulação vira config do admin; L11 (pasta CSV) já foi feito no branch csv-pasta
```

## Decisões confirmadas pelo usuário

- **URA:** o script é aplicado pela campanha ou grupo do Argus, configurado pelo admin.
- **Eventos automáticos:** atraso/falta, TMA/TMO acima da meta, pausa excedida, avaliação ruim, e outras métricas sugeridas (curtas, mudas, baixo volume, não ligar ignorado, tempo de reação).
- **Registro rápido:** só para ligação sem conversa (muda, caixa postal, não avaliável), com motivo obrigatório.
- **Importação por PDF:** leitura por títulos e perguntas, com tela de revisão antes de publicar. Sem IA.
- **Aba "Modelo de tabulação":** sai do menu e vai para Configuração (só admin). As sugestões automáticas valem sem confirmação.
- **Quem desligou:** solução temporária com pasta vigiada para o CSV, já feita. O usuário vai pedir o campo ao suporte do Argus.

## Lotes, na ordem (um PR por lote)

| Lote | Conteúdo | Depende de |
|---|---|---|
| L1 | Paginação: primeira/última, ±5, ir para a página N, mais recentes/antigas | — |
| L2 | Supervisor e monitora sem Alertas/Saúde, bloqueado também no backend; sino de "Notificações" da equipe | — |
| (Áudio) | Plano 2026-11-30-1500-audio-sob-demanda | — |
| L3 | Registro rápido só sem conversa e com motivo; não sobrescreve avaliação do script | Áudio |
| L4 | Configuração do admin: metas (global e por equipe), aba Tabulações (só admin), parâmetros | — |
| L5 | Equipes: criar, editar e desativar, agrupar grupos do Argus, vincular supervisores | L4 |
| L6a | Apontamentos manuais (título, descrição, tipo, gravidade, ligação) e timeline do operador | — |
| L6b | Apontamentos automáticos idempotentes (1 por operador, tipo e dia), anuláveis com motivo | L4 |
| L7 | Painel "Desempenho" estilo planilha com cores por meta, por operador ou equipe, e Excel com a marca | L4 (+L5, L6) |
| L8 | Scripts por campanha/grupo: modelos, regras, versões por modelo | — |
| L9 | Script de Vendas da URA, com seções de objeção "só se ocorreu" | L8 |
| L10 | Importar script por PDF: pdfplumber + heurística, rascunho para revisão, versionamento | L8 |
| L11 | Pasta vigiada do CSV da discadora | **feito** (branch csv-pasta) |

O detalhamento por lote (arquivos, modelos, rotas, permissões, casos de borda e nomes dos testes) é o relatório do planner, resumido abaixo.

### L1
- `list_calls` aceita `ordenar=recentes|antigas` e devolve `paginas`.
- Componente `ui/paginacao.tsx`, reutilizado na Monitoria.
- Testes em `test_paginacao_ligacoes.py`.

### L2
- `exigir_sistema` (admin e leitura) nos routers `saude` e `monitoramento`.
- `GET /notificacoes`: alertas não-sistema da equipe.
- Menu filtrado por perfil; páginas protegidas.
- Testes em `test_perfis_sistema.py`.

### L3
- `ResultadoIn` aceita só LIGACAO_MUDA, CAIXA_POSTAL ou não avaliável, com motivo.
- Grava `desfecho=sem_conversa`.
- Mudam o helper de testes e cerca de 10 testes que usam `/resultado` como atalho.

### L4
- **Metas:** tabela `Meta(chave, grupo)`, `services/metas.py` (valor, classificar), `/config/metas`.
- **Tabulações (só admin):**
  - remove o alerta de "sem revisão" e o badge;
  - novo filtro "Fora da comparação";
  - ação "reaplicar sugestões";
  - `/tabulacoes` passa a redirecionar.
- Os padrões (TMA 300 s, TMO 360 s, pausa 30 min...) são palpites e precisam ser calibrados.

### L5
- Modelos `Equipe`, `EquipeGrupo` e `SupervisorEquipe`.
- `equipes.escopo` soma os grupos das equipes.

### L6a/L6b
- Modelos `EventoTipo` e `OperadorEvento` (com dedup).
- `eventos.gerar_automaticos(dia)` chamado no ciclo de monitoramento.
- Backfill por `POST /eventos/gerar`.
- A falta automática vem desligada até o ponto ser validado.

### L7
- `services/desempenho.tabela` e `GET /desempenho`.
- Exportação `/desempenho/exportar.xlsx` com formatação condicional.
- Tela `/desempenho`.

### L8
- Modelos `ScriptModelo` e `ScriptRegra`; `ScriptVersao.modelo_id`.
- Migração `003`.
- `resolver_modelo(call)` decide nesta ordem: campanha, grupo, tipo de discagem, padrão.

### L9
- Aplicabilidade `se_ocorrer`.
- Migração `004` cria o modelo "ura" v1 sem regras; o admin escolhe as campanhas.
- **Críticos propostos:**
  - em "Parece golpe", não pedir senha, código ou pagamento;
  - em "Valor baixo", não prometer valor não aprovado.

### L10
- `services/script_pdf.py`.
- `POST /scripts/importar-pdf` cria o rascunho e o admin revisa no editor `/script`.
- `pdfplumber` entra no `requirements.txt`.

## Verificação (todo lote)

```bash
cd backend && python -m pytest -q
TEST_DATABASE_URL=postgresql+psycopg://crivo@127.0.0.1:5433/crivo_teste python -m pytest -q
cd frontend && npx tsc --noEmit && npm run build
```

## Riscos e dados que faltam

- **Permissões:** tabulações passam a ser só do admin, e o supervisor deixa de ver Alertas (passa a ver Notificações).
- **Metas e eventos automáticos:** podem gerar ruído até a calibração; a amostra mínima e os tipos desativáveis reduzem isso.
- **TMO:** o Argus não manda tempo de pós-atendimento, então o TMO fica "—" até haver esse campo.
- **Faltas:** dependem do ponto funcionar e de escala, folgas e feriados.
- **URA:** faltam as campanhas e grupos reais.
- **PDF:** a heurística depende do layout; PDF escaneado não funciona (sem OCR).
- **Merge com o plano de áudio:** gera conflito, por isso a ordem acima.
