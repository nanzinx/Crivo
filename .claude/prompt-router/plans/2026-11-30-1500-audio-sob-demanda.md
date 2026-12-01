# Plano — Áudio sob demanda com retenção de 48 h (BenCrivo)

## Resumo de Roteamento

```text
Routing: S6 Concorrência / perda de dados | C=3 R=2 T=5 → L=xhigh | quota não verificada
Optimizer: opus@high   (chain #1)
Planner:   opus@xhigh  (chain #2 — fable@xhigh recusado: conta sem créditos de Fable)
Execution: opus@xhigh  (chain #1)
Fallback:  sonnet@xhigh (chain #3 — fable indisponível)
Changed after optimization: Yes — Planner e Fallback trocados por indisponibilidade do fable; S/C/R mantidos (≈30 arquivos, concorrência, apagar arquivos)
```

| Papel | ID | Quota | Posição | Por que esse effort |
|---|---|---|---|---|
| Otimizador | opus@high | não verificada | #1 | fixo |
| Planner | opus@xhigh | não verificada | #2 | C=3 (backend+front+migração), R=2 (concorrência, apagar arquivos) |
| Execução | opus@xhigh | não verificada | #1 | idem |
| Fallback | sonnet@xhigh | não verificada | #3 | fable indisponível |

Provisório (Fase 1) = S6, C3, R2, xhigh; Planner fable@xhigh, Fallback fable@xhigh. Final: Planner opus@xhigh, Fallback sonnet@xhigh.

## Prompt otimizado (essência) + Decisões Confirmadas

Ingestão (webhook / polling / backfill) cria as ligações sem baixar a gravação. O download acontece quando alguém ouve ou avalia, ou quando o .zip precisa. O arquivo é apagado 48 h após o último acesso.

Decisões confirmadas:
1. A retenção conta a partir do último acesso (janela deslizante).
2. Se a gravação expirou, baixa de novo do Argus. Se o Argus não tiver mais, mostra mensagem clara.
3. A análise roda no primeiro download e fica salva. A fila da monitora recebe ligações sem áudio.
4. O .zip baixa as que faltam com concorrência limitada. As falhas aparecem na planilha.

## Achados que moldam o desenho

- **Um processo só (uvicorn sem `--workers`).** A fila em memória funciona, e a trava no banco cobre as threads.
- **O proxy do Next corta em 30 s.** O download precisa ser assíncrono (202 + polling), e o .zip vira job.
- **O perfil `leitura` não faz POST.** Por isso o download é disparado por GET idempotente.
- **"Tem gravação"** = `caminho_audio` ou baixável (`id_campanha` + `id_ligacao`). Os testes com `/tmp/x.mp3` continuam valendo.
- **A limpeza só apaga dentro de `ARGUS_DOWNLOAD_DIR`.** O acervo local em `RECORDINGS_DIR` nunca é apagado.

## Estados

`Call.audio_status`: `nao_baixado | baixando | disponivel | falhou | indisponivel | expirado`

Campos novos:
- `audio_baixado_em`
- `audio_ultimo_acesso_em`
- `audio_baixando_ate` (trava que expira sozinha)
- `audio_erro`
- `audio_erro_em`
- `audio_expirado_em`

Tabela nova `audio_downloads`: log LGPD + medição (segundos, bytes, ok, motivo, usuário).

Ciclo:
```
ingestão → nao_baixado → (ouvir / avaliar / zip) → baixando
baixando → disponivel        (ok)
baixando → falhou            (erro passageiro)
baixando → indisponivel      (Argus não tem a gravação)
disponivel → expirado        (48 h sem acesso)
expirado / falhou / indisponivel → pedido → baixando
```

Na ingestão, a ligação encerrada vai direto para `pendente_avaliacao`. `pendente` passa a significar "sem gravação conhecida".

## Fases (cada uma termina com pytest verde)

1. **Config, modelo e migração.**
   - `config.py`: `audio_retencao_horas=48`, `audio_limpeza_minutos=60`, `zip_download_concorrencia=4`, `zip_download_prazo_minutos=30`, `alerta_download_p95_s=60`.
   - `models.py`.
   - Migração `database._002_audio_sob_demanda`:
     - índices `IF NOT EXISTS`;
     - arquivo existente → `disponivel` com 48 h de carência;
     - arquivo sumido → `nao_baixado`;
     - `erro download:` → `pendente_avaliacao` + `falhou`;
     - `pendente` com campanha → `pendente_avaliacao`.
2. **`services/audio.py` (novo).**
   - Funções: `baixavel`, `tem_gravacao`, `pode_ouvir`, `estado`, `descrever`, `reservar`, `solicitar`, `baixar`, `classificar_erro`, `aguardar`, `tocar_acesso`, `limpar`.
   - Trava por `UPDATE` condicional.
   - Timing e log de quem pediu.
   - `argus_client.download_gravacao` grava em `.part` e faz `os.replace`.
   - `worker.py` com motivo e usuário.
   - Sai `pipeline.preparar_call`.
3. **Ingestão sem download.**
   - `webhooks.upsert_from_argus` / `argus_webhook` (o tipo 1 fica `pendente`).
   - `sincronizador.sincronizar` sem worker.
   - `local_ingestor` marca `disponivel`.
   - `avaliacoes.iniciar` só bloqueia quando não há gravação.
4. **Rotas.**
   - `GET /calls/{id}/audio/estado?preparar=…`.
   - `GET /calls/{id}/audio` responde 200 (arquivo), 202 (`Retry-After`), 404, 410 ou 502.
   - `analisar` pede para ouvir antes.
   - `registrar_resultado` só dá 409 sem gravação.
   - A fila mostra `audio_estado`.
   - `reprocess` = baixar de novo forçado.
   - `/sync/process` = tentar de novo as falhas das últimas 24 h.
5. **Limpeza.**
   - `audio.limpar` faz `UPDATE` condicional → commit → `unlink`.
   - Pula: na fila, rascunho com trava, mtime < 10 min.
   - Órfãos e `.part` > 1 h.
   - Proteção quando as pastas se sobrepõem.
   - Roda num laço no `main.py` a cada 60 min e registra na Saúde.
6. **Saúde e alertas.**
   - Bloco `audio`: por estado, disco, downloads com p50/p95/máx, falhas em 24 h, últimos 10 com quem pediu.
   - Alertas "Downloads do Argus falhando" (crítico) e "Download lento" (atenção).
7. **Zip.**
   - `exportar_zip.baixar_faltantes` com ThreadPool(4), prazo de 30 min e disjuntor depois de 10 erros.
   - Job assíncrono `POST /gravacoes-zip` → polling → arquivo (só o dono ou admin).
   - Planilha com o motivo da falha.
8. **Frontend.**
   - `use-audio.ts` (polling de 1,5 s).
   - `player-context` / `player-bar` ("Buscando a gravação no Argus… 12 s", "Tentar de novo").
   - `call-drawer`: linha de estado com a data de expiração.
   - `avaliacao-view` dispara ao abrir; `AnalisePainel` espera ficar pronto.
   - `ligacoes`: zip com progresso.
   - `saude`: card "Download sob demanda".
   - `utils`: rótulos.
9. **Documentação e seed.** `.env.example`, `README.md`, `seed_demo.py`.

## Testes

**Ajustar:**
- `test_monitoria`: webhook não baixa; falha → `audio falhou`; tentar de novo as falhas.
- `test_analise_audio`: via `audio.baixar`.
- `test_migracao`: inclui `002`.
- `test_tabulacao_argus`: sem o mock de `worker`.

**Novos:**
- `test_audio_sob_demanda.py`, cerca de 19 casos:
  - um download para duas requisições;
  - trava expira;
  - 410 indisponível;
  - expirado baixa de novo e a análise sobrevive;
  - limpeza (último acesso, local, trava, órfãos);
  - acesso renova;
  - p50/p95 na Saúde;
  - leitura ouve mas não reprocessa;
  - log LGPD.
- `test_002_audio_sob_demanda`.
- Zip: baixa as que faltam, concorrência ≤ 4, lista falhas, disjuntor, job com dono.

## Verificação

```bash
cd backend && python -m pytest -q
TEST_DATABASE_URL=postgresql+psycopg://crivo@127.0.0.1:5433/crivo_teste python -m pytest -q
cd frontend && npx tsc --noEmit && npm run lint && npm run build
git check-ignore -v data/argus/x.mp3
```

Manual com Argus real:
- Play mostra "Buscando…" e depois toca.
- Duas abas → um só download.
- Token inválido → erro e "Tentar de novo".
- Zip com progresso.
- p50/p95 aparecem na Saúde.

## Riscos remanescentes

1. O tempo real do Argus é desconhecido; a Saúde vai medir. Uma melhoria futura é pré-buscar a próxima ligação da fila.
2. A resposta do Argus para "gravação inexistente" é heurística. Validar com uma ligação antiga.
3. A migração pode encher a fila com ligações antigas. Conferir `SELECT status, COUNT(*)` em produção antes do deploy.
4. Pico de disco depois de zips grandes (48 h sem exceção).
5. No Windows, arquivo aberto não é apagado; fica para o próximo ciclo.
6. Jobs de zip em memória se perdem ao reiniciar.
7. SQLite com várias threads pode dar "database is locked" → `timeout=15`.
8. Um GET com efeito colateral pode ser disparado por prefetch.
9. `audio_downloads` guarda nomes; sugestão de reter 180 dias.
10. O Safari pode exigir um segundo clique para tocar depois da espera.
11. Conflito com o branch `filtro-horario` → juntar ele antes.
