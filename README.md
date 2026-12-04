<div align="center">

<img src="frontend/public/benconsig-logo.png" width="84" alt="Logo da BenConsig" />

# BenCrivo

**Monitoria de qualidade das ligações da BenConsig: o que o operador tabulou × o que a monitora ouviu na gravação.**

Cruza os dados da discadora **Argus** com a avaliação da **monitoria de qualidade** sobre cada gravação para dar<br/>
uma visão clara do panorama das ligações, medir a qualidade da tabulação e acompanhar a operação.

<p>
  <img alt="Python" src="https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white" />
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-0.16x-009688?logo=fastapi&logoColor=white" />
  <img alt="Next.js" src="https://img.shields.io/badge/Next.js-15-000000?logo=nextdotjs&logoColor=white" />
  <img alt="React" src="https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black" />
  <img alt="Tailwind CSS" src="https://img.shields.io/badge/Tailwind-3-06B6D4?logo=tailwindcss&logoColor=white" />
  <img alt="CI" src="https://github.com/nanzinx/crivo/actions/workflows/ci.yml/badge.svg" />
  <img alt="Testes" src="https://img.shields.io/badge/testes-177%20passando-0ca30c" />
</p>

<a href="#-começando">Começando</a> ·
<a href="#-como-funciona">Como funciona</a> ·
<a href="#%EF%B8%8F-configuração">Configuração</a> ·
<a href="#%EF%B8%8F-modelo-de-tabulação">Modelo de tabulação</a> ·
<a href="#-monitoria-de-qualidade">Monitoria</a> ·
<a href="#-alertas-e-relatório-diário">Alertas</a> ·
<a href="#-api">API</a> ·
<a href="#%EF%B8%8F-roadmap">Roadmap</a>

<br/><br/>

<img src="docs/img/visao-geral.png" alt="Visão geral do BenCrivo" width="100%" />

<sub>Telas com <b>dados fictícios</b> gerados por <code>scripts/seed_demo.py</code>. Identidade visual da <b>BenConsig</b> (azul <code>#0756a8</code>, azul-escuro <code>#063f7c</code>, amarelo <code>#ffd32a</code>, fonte Plus Jakarta Sans).</sub>

</div>

---

## ✨ O que o BenCrivo entrega

<table>
<tr>
<td width="50%" valign="top">

### 🎯 Matriz de contraste
Para cada tabulação feita no Argus, mostra como a monitoria avaliou a gravação. Células com **contorno vermelho** são divergências: o operador marcou uma coisa e a ligação foi outra.

</td>
<td width="50%" valign="top">

### 👥 Ranking de operadores
Taxa de divergência **sobre ligações avaliadas**, com faixas baixa/média/alta. Um clique filtra o painel inteiro pelo operador.

</td>
</tr>
<tr>
<td valign="top">

### 🎧 Escuta rápida
Player fixo com fila, velocidade de 1× a 2× e atalhos (`espaço`, `←` `→`, `Shift+←/→`). Na lista, `j`/`k` navega e `Enter` abre o detalhe para registrar o resultado.

</td>
<td valign="top">

### 🩺 Saúde do sistema
Último webhook, polling e downloads de gravação, com **alertas acionáveis** (webhook silencioso, token inválido, fila acumulada, erros). Upload do relatório da discadora com arrastar e soltar.

</td>
</tr>
<tr>
<td valign="top">

### 🔗 Links compartilháveis
Todos os filtros e a ligação aberta ficam na URL. Mande `…/ligacoes?operador=Ana&divergencia=true&ligacao=123` para alguém e a pessoa vê exatamente a mesma coisa.

</td>
<td valign="top">

### 📱 Responsivo e com tema
Funciona do celular ao monitor ultrawide. Tema claro, escuro ou do sistema. Paleta de categorias **validada para daltonismo**, e toda cor vem acompanhada de rótulo ou ícone.

</td>
</tr>
<tr>
<td valign="top">

### 🎧 Avaliação humana
Cada gravação baixada entra na **fila da monitoria**. A monitora ouve e registra o resultado (ou marca *não avaliável*, com o motivo). Só ligações avaliadas entram na divergência: o sistema nunca acusa o operador sem alguém ter ouvido.

</td>
<td valign="top">

### 👥 Perfis
A **monitora de qualidade** registra os resultados; o **supervisor** acompanha a equipe dele e confirma tabulações; o perfil **só leitura** consulta. **Alertas e relatórios** e **Saúde do sistema** são só do administrador (e do só leitura, para consultar); supervisor e monitora recebem os alertas de negócio pelo sino de **Notificações** (o supervisor, só os das equipes dele). Cada avaliação fica no nome de quem avaliou.

</td>
</tr>
<tr>
<td valign="top">

### 🗂️ Modelo de tabulação
Cada tabulação do Argus entra num catálogo com um significado **sugerido**; a equipe confirma ou corrige na tela (ou por planilha), e as ligações são recalculadas na hora.

</td>
<td valign="top">

### 🚦 Gravidade e LGPD
Toda divergência tem gravidade **alta, média ou baixa**. O pedido de "não ligar mais" é marcado pela monitora e, se não for tabulado, vira divergência alta.

</td>
</tr>
<tr>
<td valign="top">

### 🔔 Alertas automáticos
Operador com muita divergência, pico de ligações mudas num tronco e pedido de "não ligar" sem registro. Os alertas abrem e se resolvem sozinhos e chegam por webhook (Slack, Teams, Google Chat) ou e-mail.

</td>
<td valign="top">

### 📨 Relatório diário
No fim do expediente, um resumo do dia: divergência por gravidade, operadores, mudas, LGPD e fila da monitoria, em texto e em e-mail HTML.

</td>
</tr>
</table>

<div align="center">
<img src="docs/img/monitoria-avaliacao.png" alt="Avaliação do script pela monitora" width="100%" />
<br/><br/>
<img src="docs/img/supervisao.png" alt="Supervisão" width="49%" />
<img src="docs/img/ponto.png" alt="Controle de ponto" width="49%" />
<br/><br/>
<img src="docs/img/modelo-tabulacao.png" alt="Modelo de tabulação" width="100%" />
<br/><br/>
<img src="docs/img/alertas.png" alt="Alertas e relatórios" width="100%" />
<br/><br/>
<img src="docs/img/matriz-operadores.png" alt="Matriz de contraste e ranking de operadores" width="100%" />
<br/><br/>
<img src="docs/img/ligacao-detalhe.png" alt="Detalhe de uma ligação divergente" width="49%" />
<img src="docs/img/visao-geral-escuro.png" alt="Tema escuro" width="49%" />
<br/>
<img src="docs/img/celular.png" alt="Versão para celular" width="23%" />
</div>

---

## 🧭 Como funciona

```mermaid
flowchart LR
    subgraph Argus["☎️ Discadora Argus"]
        WH[Webhook de tabulação]
        REP["/report/ligacoesdetalhadas"]
        REC[(Gravações)]
        CSV[Relatório detalhado CSV]
    end

    subgraph Backend["⚙️ Backend · FastAPI"]
        IN[Ingestão<br/>webhook · polling · backfill · pasta local]
        Q[[Download das gravações]]
        MON[Fila da monitoria<br/>avaliação humana]
        DIV[Divergência<br/>tabulação × monitoria]
        ID[Identidade<br/>é o cliente?]
        DB[(SQLite / PostgreSQL)]
        ST[Saúde<br/>eventos + alertas]
    end

    UI["🖥️ Frontend · Next.js"]

    WH --> IN
    REP --> IN
    CSV -->|upload ou pasta| DIV
    IN --> Q --> MON --> DIV --> ID --> DB
    REC -->|download| Q
    IN -.registra.-> ST
    Q -.registra.-> ST
    DB --> UI
    ST --> UI
```

1. **Ingestão.** A ligação chega pelo webhook de tabulação do Argus (tempo real). O polling a cada 5 min cobre webhooks perdidos, o backfill recupera períodos e a importação local lê o acervo de gravações.
2. **Gravação.** O áudio é baixado do Argus. Se o download falhar, a ligação fica com **erro** e pode ser baixada de novo pela tela.
3. **Avaliação.** A ligação entra na fila da monitoria (*Aguardando avaliação*). A monitora ouve e registra o resultado na [taxonomia oficial](#-taxonomia), marca se o cliente pediu para não ligar, ou indica que a ligação **não é avaliável** (áudio cortado, sem som...).
4. **Cruzamento.** O relatório detalhado da discadora traz operador, tronco, sinalização SIP e tabulação. O BenCrivo compara a tabulação do operador com o resultado da monitoria usando o [modelo de tabulação](#%EF%B8%8F-modelo-de-tabulação): **coerente** ou **divergente** (com gravidade). Ligações ainda não avaliadas não contam.
5. **Identidade.** Se alguém nega ser o titular mas o mesmo telefone e nome já se confirmaram antes, a ligação vira *"É o cliente (identificou-se em outras ligações)"*.
6. **Monitoramento.** Cada etapa registra sucesso ou falha. O painel de saúde transforma isso em alertas.

---

## 🚀 Começando

### Com Docker (recomendado para o servidor)

Sobe PostgreSQL, backend e frontend juntos:

```bash
cp .env.example .env
```

```bash
mkdir -p data && sudo chown -R 10001 data
```

```bash
docker compose up -d --build
```

- **Painel:** http://localhost:3000. No primeiro acesso, a tela pede para criar o administrador.
- **Webhook do Argus:** `http://<servidor>:8000/api/v1/webhooks/argus`.
- **Pasta `./data`:** guarda gravações, relatórios e downloads do Argus, e é montada dentro do container. O `chown` dá acesso de escrita ao usuário sem privilégios do container.
- **Senha do banco:** defina `POSTGRES_PASSWORD` no ambiente ou no `.env` antes de subir (o padrão é só para teste).
- **HTTPS:** coloque o painel atrás de um proxy com HTTPS e use `COOKIE_SEGURO=true`.

### Publicar na internet (HTTPS) e ligar o Argus

O webhook do Argus precisa alcançar o BenCrivo por HTTPS. No servidor (Linux com Docker), com um domínio apontando para ele:

```bash
./scripts/preparar_servidor.sh crivo.suaempresa.com.br
```

O script prepara o `.env` do servidor:
- gera ali mesmo a senha do banco e o segredo do webhook (nada passa por chat nem pelo repositório);
- liga o cookie seguro;
- mostra a URL exata para cadastrar no Argus.

Depois:

```bash
docker compose --profile https up -d --build
```

O perfil `https` sobe o [Caddy](https://caddyserver.com), que pede e renova o certificado sozinho. Libere as portas 80 e 443.

No Argus, cadastre o webhook **"Tabulação Efetuada pelo Operador"** (`idTipoWebhook=2`) com a URL que o script mostrou. A API do Argus não tem comando para cadastrar webhooks: isso é feito no Argus. Por fim, preencha `ARGUS_TOKEN` e `ARGUS_CAMPAIGN_IDS` no `.env` e confira com:

```bash
docker compose exec backend python -m scripts.argus_diagnostico
```

O diagnóstico testa o token e mostra o formato das respostas (só nomes de campo, sem dados pessoais).

**O que a API do Argus alimenta sozinha** (com o token):

| O quê | Endpoint | Frequência |
|---|---|---|
| Ligações | webhook + `/report/ligacoesdetalhadas` | na hora + a cada `ARGUS_POLL_MINUTOS` |
| Operadores, ramal, equipe e supervisor | `/cmd/listarusuarios` | a cada `ARGUS_PONTO_MINUTOS` |
| Ponto: entrada/saída e pausas | `/report/entradasaida`, `/report/pausasdetalhadas` | hoje a cada `ARGUS_PONTO_MINUTOS`; ontem fechado, uma vez depois da meia-noite |

**Tabulação do operador.** O BenCrivo lê a tabulação do webhook de tabulação e do relatório de ligações, aceitando os nomes de campo do manual (`tabulacaoDesc`, `tabulado`) e variações. Se ela não vier no relatório de ligações, o BenCrivo completa pelo `/report/tabulacoesdetalhadas`, casando pela ligação ou pelo lead. Ligações que continuarem sem tabulação aparecem na Saúde do sistema, com os nomes dos campos recebidos (sem dados pessoais). Para preencher as ligações antigas, use *Recuperar período* na Saúde do sistema.

A equipe da ligação vem do ramal do operador (`codUsuarioIntegracao` do webhook). O supervisor de cada equipe segundo o Argus aparece em *Usuários → Equipes dos supervisores*. O manual da API não lista os campos de cada linha dos relatórios de ponto. Se o Argus mandar nomes diferentes dos esperados, a tela Saúde mostra o erro com os campos recebidos, e a importação dos CSVs continua funcionando.

### Rodar na sua máquina (teste) ou no servidor com pm2

Precisa de **Python 3.11+** e **Node.js 20+**. Um comando instala o que falta e sobe o backend (porta 8000) e o painel (porta 3000) pelo [pm2](https://pm2.keymetrics.io/):

**Windows (PowerShell, na pasta do projeto):**
```powershell
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 -Demo
```

**Linux/Mac:**
```bash
./scripts/dev.sh --demo --pm2
```

**Cópia de teste (Windows):** dois cliques em `TESTE.bat` sobem uma cópia separada em `http://localhost:3100`, com ligações fictícias, sem login e sem falar com o Argus. A de verdade (porta 3000) não é tocada.

**Atualizar e subir de novo (Windows):** dê dois cliques em `ATUALIZAR.bat`, na pasta do projeto. Ele baixa a versão nova do GitHub, compila o painel e reinicia pelo pm2, só nesta máquina (`http://localhost:3000`; fecha o ngrok se estiver aberto). Para também publicar na internet pelo ngrok, use `PUBLICAR.bat`.

`-Demo`/`--demo` cria 600 ligações fictícias para testar; sem ele, o banco começa vazio. Abra `http://localhost:3000`. No primeiro acesso, o BenCrivo pede para criar o administrador.

O pm2 usa o arquivo `ecosystem.config.js` da raiz. No servidor, sem Docker:

```bash
npm --prefix frontend run build
```
```bash
pm2 start ecosystem.config.js
```
```bash
pm2 save && pm2 startup
```

O último comando faz o BenCrivo voltar sozinho depois de reiniciar o servidor. No Windows, use `pm2-windows-startup`. No dia a dia: `pm2 status`, `pm2 logs` e `pm2 restart all`. Para modo desenvolvimento, que recarrega ao salvar: `pm2 start ecosystem.config.js --env dev`. Para HTTPS sem Docker, coloque um proxy reverso (Caddy, Nginx ou IIS) na frente da porta 3000 e mande `/api/*` para a 8000. Veja o `Caddyfile`.

### Sem Docker (desenvolvimento)

### Pré-requisitos
- **Python 3.11+**
- **Node.js 20+**
- Opcional: token da **API Argus**. Sem eles o painel funciona com dados importados ou de demonstração.

### 1. Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.example ../.env         # Windows: copy ..\.env.example ..\.env
uvicorn app.main:app --reload --port 8000
```

A documentação interativa da API fica em **http://127.0.0.1:8000/docs**.

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

Abra **http://localhost:3000**. O Next repassa `/api/*` para o backend (variável `BACKEND_URL`, padrão `http://127.0.0.1:8000`), então não é preciso configurar CORS em desenvolvimento.

### 3. Dados de demonstração (opcional)

Para ver o painel funcionando sem dados reais (nenhum dado pessoal):

```bash
cd backend
python -m scripts.seed_demo            # cria ~600 ligações fictícias dos últimos 14 dias
python -m scripts.seed_demo --limpar   # remove só as ligações de demonstração
```

---

## ⚙️ Configuração

Tudo fica no arquivo **`.env` na raiz** do repositório (modelo em [`.env.example`](.env.example)). Caminhos relativos valem a partir da raiz.

| Variável | Para quê | Padrão |
|---|---|---|
| `ARGUS_TOKEN` | Header `Token-Signature` da API Argus | — |
| `ARGUS_CAMPAIGN_IDS` | Campanhas do polling/backfill (`12,15`) | — |
| `ARGUS_POLL_MINUTOS` | Intervalo do polling de segurança | `5` |
| `ARGUS_WEBHOOK_SECRET` | Segredo do webhook (`X-Webhook-Secret` ou `?secret=`) | — |
| `DATABASE_URL` | SQLite ou `postgresql+psycopg://…` | `sqlite:///./data/crivo.db` |
| `RECORDINGS_DIR` | Pasta com as gravações locais | `./data/gravacoes` |
| `ZIP_MAX_GRAVACOES` | Máximo de gravações num .zip exportado | `1000` |
| `ARGUS_AUDIO_CHANNELS` | `1` mono · `2` estéreo · `3` estéreo com operador e cliente separados | `3` |
| `ARGUS_CANAL_OPERADOR` | No estéreo separado, canal do operador (`0` esquerdo, `1` direito) | `0` |
| `ARGUS_PONTO_AUTOMATICO` / `ARGUS_PONTO_MINUTOS` | Operadores e ponto pela API do Argus, e de quanto em quanto tempo | `true` / `30` |
| `CRIVO_DOMINIO` | Domínio público do HTTPS automático (`--profile https`) | — |
| `DISCADORA_CSV_DIR` / `DISCADORA_CSV_MINUTOS` | Pasta vigiada do relatório da discadora e intervalo de leitura | `./data/discadora` / `5` |
| `CRUZAR_CSV` | Relatório detalhado da discadora | `./data/cruzar_dados.csv` |
| `LEGACY_CSV` / `LEGACY_HTML` | Escuta manual anterior | `./data/…` |
| `CORS_ORIGINS` | Origens liberadas no CORS | `http://localhost:3000,…` |
| `AUTH_ATIVO` | Exige login no painel e na API | `true` |
| `SESSAO_HORAS` | Duração da sessão | `12` |
| `COOKIE_SEGURO` | Cookie só por HTTPS (use `true` em produção com HTTPS) | `false` |
| `POSTGRES_PASSWORD` | Senha do PostgreSQL do `docker compose` | — |
| `ALERTA_WEBHOOK_MINUTOS` | Silêncio de webhook que gera alerta | `30` |
| `HORARIO_COMERCIAL` | Janela dos alertas de webhook (seg–sáb) | `8-20` |

> [!IMPORTANT]
> **LGPD.** Gravações, avaliações e relatórios contêm dados pessoais.
> - A pasta `data/` e o `.env` estão no `.gitignore`: nunca versione esses arquivos.
> - Nas listas, o telefone aparece mascarado.
> - Com `AUTH_ATIVO=true` (padrão), todo acesso ao painel e à API exige login.

### Fontes de dados

| Fluxo | Como ativar |
|---|---|
| **Tempo real** | No Argus, configure o webhook **Tabulação** (`idTipoWebhook=2`) para `POST /api/v1/webhooks/argus`. A gravação é baixada e entra na fila da monitoria. |
| **Polling de segurança** | Defina `ARGUS_TOKEN` e `ARGUS_CAMPAIGN_IDS`. A cada `ARGUS_POLL_MINUTOS`, busca as ligações recentes. |
| **Recuperar período** | Tela *Saúde do sistema* → *Recuperar período*, ou `POST /api/v1/sync/argus?data_inicio=…&data_fim=…` (janelas de 7 dias). |
| **Acervo local** | Grave em `RECORDINGS_DIR` arquivos no padrão `YYYY-MM-DD_HHMMSS_nr{lead}_id{idLigacao}_{telefone}_{nome}.mp3` e clique em *Importar acervo local*. |
| **Relatório da discadora** | Arraste o CSV em *Saúde do sistema* → *Cruzar relatório da discadora*. O arquivo é lido **pelo nome das colunas**, em UTF-8 ou Windows-1252. |

---

## 🔐 Acesso

O painel exige login (`AUTH_ATIVO=true`, padrão).

**Primeiro acesso.** Com o banco vazio, a tela de login pede para criar o administrador. Depois, ele cadastra a equipe em *Usuários* (menu da conta).

| Perfil | Pode |
|---|---|
| **Administrador** | Tudo, inclusive gerenciar usuários e registrar o resultado das ligações |
| **Monitora de qualidade** | Ouvir as ligações e registrar o resultado, além do que o supervisor faz |
| **Supervisor** | Consultar **só as equipes vinculadas a ele**, dar ciência das avaliações, confirmar tabulações, importar, sincronizar e cuidar dos alertas |
| **Só leitura** | Apenas consultar |

**Como funciona:**
- **Senhas:** guardadas com scrypt e sal.
- **Sessão:** cookie `HttpOnly`, válido por `SESSAO_HORAS` (12). O banco guarda só o hash do token.
- **Bloqueio:** 5 senhas erradas seguidas bloqueiam o login por 5 minutos.
- **Assinatura das ações:** a avaliação das ligações e o "assumir alerta" ficam no nome de quem está logado.
- **Esqueceu a senha:** um administrador redefine em *Usuários*.

**Sem login:**
- O `/health` fica aberto, para monitoramento.
- O webhook do Argus é protegido só pelo `ARGUS_WEBHOOK_SECRET`.

**Scripts e integrações** podem usar o token devolvido por `POST /api/v1/auth/login` no cabeçalho `Authorization: Bearer <token>`.

> [!WARNING]
> `AUTH_ATIVO=false` desliga o login e todos entram como administrador. Use só no computador de desenvolvimento.

---

## 🗂️ Modelo de tabulação

A tabulação do Argus é texto livre e, muitas vezes, mais genérica que a taxonomia (ex.: "Muda / Caixa postal"). O modelo de tabulação diz, para cada tabulação, o que ela significa:

| Campo | Significado |
|---|---|
| **Tipo** | `resultado` (afirma o que aconteceu), `nao_tabulado` (ex.: tempo pós-atendimento: diverge se a monitoria ouviu conversa) ou `ignorar` (tabulação de sistema: nunca diverge) |
| **Categorias** | Os resultados da monitoria que **confirmam** a tabulação. Pode ser mais de uma |
| **Subcategoria** | Opcional. Se definida, subcategoria diferente vira divergência baixa |
| **Registra "não ligar"** | É a tabulação que o operador deve usar quando o cliente pede para não receber mais ligações |

**Como alimentar:**
- **Automático:** toda tabulação nova (webhook, polling, relatório da discadora) entra com um significado *sugerido* pelo texto, e o menu mostra quantas faltam confirmar. Quando o Argus envia o código da tabulação (`idTabulacao`), ele é guardado e passa a ter prioridade sobre o texto.
- **Pela tela:** *Modelo de tabulação* → confirmar ou corrigir. Ao salvar, as ligações daquela tabulação são recalculadas.
- **Por planilha:** exporte, edite e importe. Colunas: `tabulacao`, `tipo`, `categorias` (separadas por `|`, pelo nome ou pelo código), `subcategoria`, `nao_ligar` (sim/não) e, opcionalmente, `id_argus`.

> [!IMPORTANT]
> Enquanto uma tabulação estiver só *sugerida*, as divergências dela usam um palpite do sistema. A matriz e o detalhe da ligação avisam quando é o caso. Confirme as tabulações mais usadas primeiro.

### Gravidade da divergência

| Gravidade | Quando |
|---|---|
| 🔴 **Alta** | Envolve negociação (oportunidade perdida ou negociação que não existiu); houve conversa, mas foi tabulada como muda/caixa postal; ou o cliente pediu para não ligar e a tabulação não registra o pedido |
| 🟠 **Média** | Resultado de conversa trocado (ex.: "sem interesse" × "não é o cliente"); tabulou conversa e não houve; ou não tabulou uma conversa |
| ⚪ **Baixa** | Confusão entre muda e caixa postal, ou só a subcategoria diferente |

### Pedido de não ligar (LGPD)

A monitora marca quando quem atendeu **pede para não receber mais ligações** (recusa simples não conta). Isso vale para qualquer categoria e aparece com o selo *não ligar*, no filtro e na aba própria de "Para olhar agora".

O pedido só conta contra o operador se existir no Argus uma tabulação marcada como *Registra "não ligar"*. Sem ela, o operador não teria como registrar.

---

## 🎧 Monitoria de qualidade

Toda ligação com gravação entra na **fila da monitoria** (`/ligacoes?revisao=true`, ou o card *Aguardando avaliação* na visão geral). No detalhe da ligação, a monitora ouve e preenche o painel **Resultado da ligação**:
- categoria e subcategoria da [taxonomia](#-taxonomia);
- se quem atendeu pediu para não receber mais ligações;
- ou **Não dá para avaliar**, com o motivo (áudio cortado, sem som, gravação trocada...).

### Avaliação do script

Na **Monitoria** (fila de avaliação, com a meta do dia), *Avaliar* abre a tela de avaliação da ligação:

- **Player com linha do tempo.** Velocidade de 1× a 2×. Cada marcação vira um ponto colorido no áudio; clicar no ponto volta àquele momento.
- **Checklist do script** (o *Script de vendas*, transcrito do PDF). Cada trecho é marcado como **acertou**, **errou**, **divergência** (falou diferente) ou **não se aplica**. Errou e divergência pedem comentário.
- **Marcar agora.** Enquanto ouve, a monitora aperta *Acertou*, *Errou* ou *Diverg.* no momento em que o operador fala o trecho. O item é marcado e o momento fica gravado no áudio.
- **Desfecho.** *Venda* inclui a efetivação; *Recusa* inclui o tratamento da recusa; *Sem conversa* não pontua o script.
- **Nota em tempo real.** Soma dos pesos × valor (acertou 1, divergência 0,5, errou 0), dividida pelos pesos aplicáveis. *Não se aplica* e blocos fora do desfecho não contam. Errar um item **crítico** (documento, anuência, texto de confirmação) marca **falha crítica**, sem zerar a nota.
- **Resultado da ligação, observação e feedback** (pontos fortes e a melhorar). O feedback chega ao operador pelo supervisor.
- **Rascunho salvo sozinho e trava.** Só uma monitora avalia a ligação por vez. A trava vence em 15 minutos sem atividade.
- **Reabrir.** Pede o motivo e guarda no histórico como a avaliação estava antes.
- **Atalhos:** `espaço` toca/pausa, `←`/`→` 5 s, `j`/`k` muda de item, `1`–`4` marca o item, `m` cria um marcador.

### Análise do áudio: o cliente estava na linha?

O BenCrivo baixa a gravação em **estéreo com as pontas separadas**, operador num canal e cliente no outro (`ARGUS_AUDIO_CHANNELS=3`). A análise acontece no próprio servidor, sem IA e sem custo, logo depois do download. Gravações antigas são analisadas ao abrir a avaliação. Para cada lado, a análise mede:

- **fala:** quanto tempo e quando começou;
- **som de linha:** ruído de ambiente (alguém na linha, mesmo calado) ou zero digital (ninguém do outro lado);
- **bip de caixa postal:** tom puro de 600 Hz a 2,5 kHz. O tom de chamada (425 Hz) não conta.

Na tela de avaliação:
- **Duas faixas de onda:** operador e cliente, com o bip marcado em amarelo.
- **Seletor de escuta:** *Os dois*, *Só operador* ou *Só cliente*, este com o volume reforçado para pegar voz baixa.
- **Sugestão:** *muda total*, *cliente na linha mas calado*, *nenhum som do lado do cliente*, *caixa postal (bip aos X s)*, *conversa* ou *só o cliente falou*. O botão "Usar sugestão" só preenche os campos; quem decide é a monitora.
- **Aviso de tabulação contraditória:** por exemplo, "tabulou muda, mas o cliente falou 8 s" ou "tabulou conversa, mas o cliente não falou". O mesmo aviso aparece no detalhe da ligação.

Qual canal é o operador depende da configuração do Argus: confira em 2 ou 3 ligações e ajuste `ARGUS_CANAL_OPERADOR` (0 = esquerdo, 1 = direito). Gravações em mono continuam funcionando, só que sem separar os lados.

O **Script de vendas** fica numa página própria, para consulta. O administrador cria uma nova versão, edita blocos, itens, pesos, itens críticos e o valor da divergência, e publica. A avaliação guarda a versão com que foi feita, então mudar o script não altera as notas antigas.

O resultado vira o resultado oficial da ligação e entra na comparação com a tabulação do operador na hora.

### Exportar em Excel

As listas que a monitoria manda no BenHub saem em **Excel (.xlsx)** com a identidade da BenConsig. São quatro: ligações, avaliações (Supervisão), controle de ponto e a lista que vai dentro do .zip. Cada planilha tem:

- **Aba Resumo:** logo, título, quem gerou e quando, filtros usados, indicadores em cartões e gráfico, tudo pronto para imprimir em uma página.
- **Abas de dados:**
  - cabeçalho no azul da marca e filtro em cada coluna;
  - cabeçalho e primeira coluna fixos e linhas intercaladas;
  - linha de total e média que acompanha o filtro;
  - colunas com hora, data e duração de verdade, que dá para somar e ordenar.
- **Destaques automáticos:** atraso e falha crítica em vermelho; almoço acima de 1h e "sem ciência" em amarelo; escala de cor na nota do script.
- **Links:** "Abrir no BenCrivo" em cada linha, quando `PAINEL_URL` estiver configurado. No .zip, "Ouvir" toca a gravação depois de extrair.
- **Abas extras:** por resultado, por operador, por equipe, trechos do script mais errados e nota por semana.

O CSV continua disponível, para outros sistemas.

### Gravações sob demanda (retenção de 48 h)

O BenCrivo recebe a lista de ligações do Argus a cada poucos minutos, mas **não baixa as gravações na hora**. A gravação é buscada no Argus só quando alguém aperta **Ouvir**, abre a **avaliação** ou exporta o **.zip**. Enquanto isso, a tela mostra "Buscando a gravação no Argus… Ns".

- A análise do áudio (fala de cada lado, bip de caixa postal) roda no primeiro download e fica salva.
- O arquivo é apagado do servidor `AUDIO_RETENCAO_HORAS` (48) depois do **último acesso**; cada vez que alguém ouve, o prazo renova. Se for preciso de novo, é baixado outra vez do Argus.
- Gravações do acervo local (`RECORDINGS_DIR`) nunca são apagadas.
- Duas pessoas pedindo a mesma gravação geram um só download. Quem pediu cada download fica registrado (LGPD).
- A **Saúde do sistema** mostra quanto o Argus demora (tempo típico, p95, máximo), falhas e espaço em disco.

### Baixar as gravações (.zip)

Em **Ligações**, o botão **Baixar gravações (.zip)** junta as gravações da lista filtrada num único arquivo, pronto para mandar no BenHub. As pastas seguem esta ordem:

```
Equipe/Operador/Cliente/Tabulação/2026-11-20_170917_lig900000073.mp3
```

- Use os filtros da tela para escolher o que vai no arquivo: período, operador, resultado, só avaliadas etc.
- Junto vai `lista_gravacoes.xlsx` (com a identidade da BenConsig). Ela traz os dados de cada ligação e um link **Ouvir** que toca a gravação depois de extrair o .zip. As que ainda não estão no servidor são buscadas no Argus na hora (4 por vez, com o progresso na tela); as que falharem aparecem na planilha com o motivo.
- Limite de `ZIP_MAX_GRAVACOES` (1000) gravações por arquivo. Acima disso, filtre um período menor.
- Monitora, administrador e supervisor (só a própria equipe) podem baixar. O perfil só leitura, não.

### Supervisão

A página **Supervisão** mostra o levantamento da monitoria:
- nota média, % de avaliações com falha crítica e avaliações aguardando ciência;
- nota média por semana;
- trechos do script mais errados (e com divergência);
- operadores, da menor nota para a maior;
- a lista de avaliações com o feedback.

Ao abrir uma avaliação, o supervisor ouve os trechos marcados, lê as observações e o feedback e registra a **ciência**, com a devolutiva dada ao operador. O operador não acessa o sistema: o feedback chega a ele pelo supervisor. Se a monitora reabrir a avaliação, a ciência volta a ficar pendente (a anterior fica no histórico). Tudo exporta em CSV.

> [!IMPORTANT]
> **Cada supervisor vê só a própria equipe.** O administrador vincula as equipes (o grupo do Argus de cada ligação) em *Usuários → Equipes dos supervisores*. O filtro vale para tudo o que o supervisor acessa: ligações, áudio, painéis, exportações, avaliações e ciência. Supervisor sem equipe vinculada não vê nada. Admin, monitora e só leitura veem todas as equipes. A monitora pode **corrigir** uma avaliação; a ligação guarda quem avaliou e quando. Supervisores e o perfil só leitura veem o resultado, mas não registram.

| Status | Significado |
|---|---|
| Baixando gravação | Chegou do Argus; a gravação ainda não foi baixada |
| Aguardando avaliação | Gravação pronta, na fila da monitoria |
| Avaliada | A monitora registrou o resultado; conta na divergência |
| Não avaliável | A monitora não conseguiu avaliar; não conta na divergência |
| Erro | Falha no download; use *Baixar áudio de novo* |

> [!NOTE]
> **Versão anterior, com IA.** Ao atualizar um banco antigo, o BenCrivo migra sozinho: o que uma pessoa já tinha revisado vira avaliação, e o que só a IA tinha decidido volta para a fila. Os dados de IA (transcrições, custos) ficam ocultos no banco; para apagá-los de vez, faça um backup e rode `python -m scripts.limpar_dados_ia --sim` em `backend/`.

---

## 👤 Painel por operador

A **Visão geral** abre com o resumo da operação:
- **Monitoria:** aguardando avaliação, avaliadas hoje, nota média e falhas críticas em 7 dias, avaliações sem ciência.
- **Ponto do último dia:** presentes, atrasos (com os nomes) e almoço acima de 1h.

Clicar num operador (na Supervisão, no Ponto ou nos atrasados) abre a **página do operador**. Ela junta:
- a nota do script avaliação a avaliação;
- os trechos que ele mais erra;
- a divergência de tabulação;
- o ponto dos últimos dias;
- as avaliações recentes, com o feedback e a ciência.

## 🕘 Controle de ponto

Substitui a planilha *Controle de Ponto - Argus*. Na tela **Controle de ponto**, a monitoria arrasta os CSVs exportados do Argus (entrada/saída e pausas, de um ou mais dias). O BenCrivo reconhece cada arquivo sozinho e, se o dia já tiver sido importado, substitui.

| Aba | Mostra |
|---|---|
| **Dia fechado** | Entrada, saída, jornada, almoço (início, fim e tempo), TMP, QTP e atraso, por colaborador |
| **Entradas de hoje** | Só entrada e atraso, para o dia em andamento |
| **Configuração** | Grupos (entra no relatório, entrada prevista, tolerância), pausas que contam no TMP/QTP, nome do almoço e texto para ignorar operadores de teste |

As regras são as mesmas das macros da planilha, e um teste de paridade compara o resultado célula a célula com as abas *Relatório Ontem* e *Relatório Hoje* (com nomes trocados por pseudônimos):
- **Entrada e saída:** entrada é o horário mais cedo do dia e saída o mais tarde.
- **Atraso:** compara com o turno previsto mais próximo (`08:30;14:00` = dois turnos) e só conta acima da tolerância.
- **Almoço:** início e fim do almoço mais longo, e tempo = soma de todos os almoços.
- **TMP e QTP:** TMP é o tempo total nas pausas que contam e QTP é a quantidade delas. Só entram pausas de quem está no ponto e que começaram no dia.
- **Grupos e pausas novos:** entram sozinhos na configuração. URA PORT e SEM SUPERVISOR entram fora do relatório.

**Equipe dos operadores.** O ponto traz o *Grupo Atual* de cada operador. A cada importação, o BenCrivo atualiza a equipe de cada operador e preenche a equipe das ligações sem equipe, inclusive as que chegam depois pelo Argus. Com isso, a pasta de equipe do .zip e a visão do supervisor funcionam sem subir o relatório da discadora.

O supervisor vê só as equipes dele. Importar e configurar: monitora e administrador.

## 🔔 Alertas e relatório diário

A cada `ALERTA_INTERVALO_MINUTOS` (15), o backend avalia as regras abaixo. Um alerta fica **aberto** enquanto a condição durar e é **resolvido sozinho** quando ela some. A tela *Alertas e relatórios* mostra os abertos, o histórico e quem assumiu cada um.

| Regra | Quando abre (padrões) |
|---|---|
| Operador com divergência alta | 20%+ de divergência em 24h, com no mínimo 20 ligações avaliadas. **Crítico** com 5+ divergências de gravidade alta |
| Pico de mudas num tronco | 40%+ de ligações mudas em 3h (mínimo de 20) e 1,5× acima dos outros troncos. **Crítico** a partir de 70% |
| Pedido de não ligar sem registro | Qualquer caso nas últimas 24h (LGPD) |
| Falha crítica do sistema | Alertas críticos da tela Saúde do sistema (integração falhando, downloads parados) |
| Nota baixa no script | Nota média abaixo de 70 em 7 dias, com no mínimo 3 avaliações. **Crítico** abaixo de 50 |
| Falha crítica no script | Avaliação com item crítico errado (documento, anuência, texto de confirmação) nas últimas 24h |
| Atraso recorrente | 3 ou mais atrasos nos últimos 7 dias de ponto |
| Almoço acima de 1h | Colaboradores com almoço acima de 1h no último dia fechado do ponto (um alerta por equipe) |

Os alertas de operador guardam a equipe dele: o supervisor vê os da própria equipe e os gerais (tronco, LGPD, sistema).

Todos os limites são ajustáveis no `.env` (`ALERTA_*`). A notificação sai quando o alerta abre ou piora para crítico, e não se repete antes de `ALERTA_RENOTIFICAR_HORAS` (6).

**Relatório diário:** traz também a monitoria do dia (avaliações, nota média, falhas críticas, aguardando ciência) e o ponto (presentes, atrasos com os nomes, almoço). É gerado e enviado sozinho a partir de `RELATORIO_HORA` (19h), nos dias de `RELATORIO_DIAS` (`0-5` = segunda a sábado). Também pode ser gerado e enviado pela tela.

**Para onde vai.** Sem nenhum canal configurado, tudo fica só no painel. Os canais:

| Canal | Variáveis |
|---|---|
| Webhook (Slack, Microsoft Teams ou Google Chat) | `NOTIFICAR_WEBHOOK_URL` |
| E-mail (SMTP) | `SMTP_HOST`, `SMTP_PORTA`, `SMTP_USUARIO`, `SMTP_SENHA`, `SMTP_TLS`, `SMTP_REMETENTE`, `NOTIFICAR_EMAILS` |
| Links nas mensagens | `PAINEL_URL` (ex.: `http://crivo.empresa:3000`) |

Use o botão **Testar** da tela para conferir o envio.

> [!CAUTION]
> A URL do webhook e a senha do SMTP são credenciais: ficam só no `.env` do servidor, nunca no repositório.

## 🔌 API

<details>
<summary><b>Ver endpoints</b></summary>

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/v1/calls` | Lista paginada (filtros abaixo + `page`, `page_size`) |
| `GET` | `/api/v1/calls/{id}` | Detalhe com a avaliação da monitoria |
| `POST` | `/api/v1/calls/{id}/analise-audio?refazer=` | Analisa o áudio (fala por lado, bip) e devolve a ligação com a sugestão |
| `GET` | `/api/v1/calls/{id}/audio` | Áudio da gravação |
| `GET` | `/api/v1/calls/export.xlsx` | Ligações em Excel com a identidade da BenConsig (resumo, gráficos, filtros, destaques) |
| `GET` | `/api/v1/calls/export` | CSV pronto para Excel (`;` + BOM) |
| `GET` | `/api/v1/calls/gravacoes.zip` | Gravações filtradas (ou `ids=`) num .zip: Equipe / Operador / Cliente / Tabulação |
| `GET` | `/api/v1/analytics/summary` | KPIs, categorias, matriz de contraste, ranking, distribuições |
| `GET` | `/api/v1/analytics/timeline` | Volume diário por categoria |
| `GET` | `/api/v1/analytics/horas` | Hora do dia × categoria |
| `GET` | `/api/v1/analyst/filters-options` | Opções reais de filtro (vindas do banco) |
| `GET` | `/api/v1/taxonomy` | Taxonomia oficial |
| `GET` | `/api/v1/saude` | Integrações, fila, erros recentes e alertas |
| `POST` | `/api/v1/webhooks/argus` | Recebe webhooks do Argus |
| `POST` | `/api/v1/sync/local` | Importa o acervo local e cruza com a discadora |
| `POST` | `/api/v1/sync/discadora-pasta` | Importa agora os CSVs da pasta vigiada (`DISCADORA_CSV_DIR`) |
| `POST` | `/api/v1/sync/cruzar` | Cruza o relatório da discadora (upload `multipart` ou `CRUZAR_CSV`) |
| `POST` | `/api/v1/sync/argus` | Polling/backfill manual |
| `POST` | `/api/v1/sync/process` | Baixa as gravações pendentes ou com erro |
| `POST` | `/api/v1/sync/operadores` | Atualiza operadores, ramais, equipes e supervisores pela API do Argus |
| `POST` | `/api/v1/sync/ponto?data=` | Busca o ponto e as pausas do dia pela API do Argus |
| `POST` | `/api/v1/sync/reprocess/{id}` | Baixa a gravação de uma ligação de novo |
| `GET` | `/api/v1/tabulacoes` | Modelo de tabulação com uso e divergência por tabulação |
| `PUT` | `/api/v1/tabulacoes/{id}` | Confirma/corrige uma tabulação e recalcula as ligações |
| `GET` | `/api/v1/tabulacoes/exportar` | Modelo em CSV |
| `POST` | `/api/v1/tabulacoes/importar` | Importa o modelo de uma planilha CSV |
| `POST` | `/api/v1/calls/{id}/resultado` | Registro rápido do resultado da ligação: monitora ou administrador |
| `GET` | `/api/v1/avaliacoes/fila` | Fila da monitoria, com a meta do dia |
| `POST` | `/api/v1/calls/{id}/avaliacao` | Abre (ou retoma) a avaliação do script, com trava |
| `GET` / `PUT` | `/api/v1/avaliacoes/{id}` | Lê / salva o rascunho (itens, marcadores, desfecho, feedback) |
| `POST` | `/api/v1/avaliacoes/{id}/finalizar` · `/nao-avaliavel` · `/reabrir` | Conclui, marca como não avaliável, reabre com motivo |
| `DELETE` | `/api/v1/avaliacoes/{id}/trava` | Libera a ligação para outra monitora |
| `GET` | `/api/v1/scripts/ativo` · `/api/v1/scripts/versoes` | Script em uso e versões |
| `POST` / `PUT` | `/api/v1/scripts/versoes` · `/{id}` · `/{id}/publicar` | Nova versão, edição do rascunho e publicação (admin) |
| `GET` / `PUT` | `/api/v1/parametros` | Meta diária de avaliações (admin edita) |
| `GET` | `/api/v1/supervisao/resumo` · `/avaliacoes` · `/exportar` · `/exportar.xlsx` | Levantamento, lista e CSV das avaliações (só as equipes do supervisor) |
| `POST` | `/api/v1/avaliacoes/{id}/ciencia` | Supervisor registra a ciência e a devolutiva |
| `GET` / `PUT` | `/api/v1/equipes` · `/api/v1/usuarios/{id}/grupos` | Equipes conhecidas e vínculo dos supervisores (admin) |
| `POST` | `/api/v1/ponto/importar` | CSVs do Argus (entrada/saída e pausas); reconhece o tipo e a data sozinho |
| `GET` | `/api/v1/ponto/relatorio?data=&modo=completo\|entrada` · `/exportar` · `/exportar.xlsx` | Relatório do dia (e CSV) |
| `GET` / `PUT` | `/api/v1/ponto/config` | Grupos, pausas, nome do almoço e texto para ignorar |
| `GET` | `/api/v1/operadores/{nome}/resumo?dias=30` | Página do operador: ligações, monitoria e ponto |
| `GET` | `/api/v1/painel` | Resumo de monitoria e ponto da Visão geral |
| `GET` | `/api/v1/alertas` | Alertas abertos, resolvidos, regras e canais |
| `POST` | `/api/v1/alertas/avaliar` | Avalia as regras agora |
| `POST` | `/api/v1/alertas/{id}/reconhecer` | Marca quem está cuidando do alerta |
| `GET` / `POST` | `/api/v1/relatorios` · `/api/v1/relatorios/gerar?enviar=true` | Lista / gera (e envia) o relatório do dia |
| `GET` | `/api/v1/relatorios/{id}/html` | Versão de e-mail do relatório |
| `POST` | `/api/v1/notificacoes/teste` | Envia uma mensagem de teste pelos canais configurados |
| `GET` | `/api/v1/notificacoes` | Alertas abertos sem os de sistema, no escopo da equipe de quem está logado (o sino) |

**Filtros** (os mesmos em listagem, exportação e analytics, então cards, gráficos e tabela sempre batem): `data_inicio`, `data_fim`, `categoria`, `subcategoria`, `operador`, `tronco`, `campanha`, `telefone`, `tipo_agente`, `tipo_discagem`, `desligado_por`, `divergencia`, `gravidade`, `nao_ligar`, `revisao` (fila da monitoria), `revisado` (já avaliada), `status`, `q`. A listagem aceita `ordenar=gravidade`.

</details>

---

## 🏷️ Taxonomia

| Categoria | Subcategorias |
|---|---|
| 🔵 **Em negociação** | Proposta em andamento · Aceite verbal · Agendamento de retorno · Migração para WhatsApp |
| 🟠 **Não é o cliente** | É o cliente (histórico) · Engano direto · Terceiro/família · Chip novo · Titular falecido · Reclamação recorrente |
| 🟢 **Sem interesse** | Cliente revoltado · Cliente calmo · Já possui / sem margem · Já é cliente |
| 🟡 **Ligação muda** | Atendente solitário · Cliente solitário · Falha de comunicação · Mudo total · Desligou na abertura · Ligação caiu |
| 🩷 **Caixa postal** | URA da operadora · Pós-bip · Fax/modem · Número inexistente |
| ⚪ **Indeterminado** | Sem dados suficientes · Áudio inaudível |

Fonte única: [`backend/app/taxonomy.py`](backend/app/taxonomy.py). Esta é a **versão 2**; cada ligação guarda a versão com que foi avaliada. O pedido de "não ligar" é uma marcação à parte, não uma categoria.

---

## 🗂️ Estrutura

```
crivo/
├── backend/
│   ├── app/
│   │   ├── api/            # rotas: auth, calls, saude, sync, tabulacoes, monitoramento, webhooks
│   │   ├── services/       # argus_client, avaliacoes, pipeline, tabulacoes, alertas, relatorio, …
│   │   ├── models.py       # Call, Avaliacao, Tabulacao, Usuario, Alerta, …
│   │   ├── taxonomy.py     # categorias oficiais
│   │   └── worker.py       # fila em thread (trocar por RQ/Celery ao escalar)
│   ├── scripts/            # seed_demo, limpar_dados_ia
│   └── tests/
├── frontend/
│   └── src/
│       ├── app/            # páginas: visão geral, ligações, tabulação, alertas, saúde, usuários
│       ├── components/     # gráficos, player, filtros, shell, ui
│       └── lib/            # cliente da API e utilitários
└── docs/img/               # capturas do README
```

## 🧪 Testes

```bash
cd backend && python -m pytest
```

Para rodar a mesma suíte num PostgreSQL (o banco indicado é zerado):

```bash
cd backend && TEST_DATABASE_URL=postgresql+psycopg://usuario:senha@localhost/crivo_teste python -m pytest
```

O CI (GitHub Actions) roda os testes em SQLite e PostgreSQL, o build do frontend e o build das imagens Docker a cada envio.

```bash
cd frontend && npm run lint && npm run build
```

---

## 🛣️ Roadmap

- [x] **Semana 1: dados confiáveis.**
  - O cruzamento com a discadora está ligado e lê pelo cabeçalho.
  - A importação não quebra com ligações que já vieram do Argus.
  - O polling registra as falhas, e foi criado o painel de saúde.
  - As métricas usam os mesmos filtros e as bases certas.
  - Novo frontend.
- [x] **Custo de IA, etapas 1 e 2** (versão com IA, substituída pela monitoria humana).
- [x] **Semana 2: modelo de tabulação.**
  - Catálogo de tabulações (por código do Argus ou texto), editável na tela e por planilha.
  - Taxonomia v2: desligou na abertura, ligação caiu, já é cliente; pedido de não ligar (LGPD).
  - Divergência por gravidade.
  - Pendente: confirmar as tabulações reais com a lista oficial do Argus.
- [x] **Semana 3: medir a IA** (versão com IA, substituída pela monitoria humana).
- [x] **Semana 4: escuta precisa e alertas.**
  - Áudio estéreo com as pontas A/B separadas (feito na etapa 2 de custo).
  - Alertas automáticos e relatório diário por webhook/e-mail.
- [x] **Segurança e operação.**
  - Login com perfis, bloqueio por tentativas e gestão de usuários.
  - PostgreSQL testado (suíte inteira) e `docker compose` com banco, backend e frontend.
  - CI no GitHub Actions.
- [x] **Identidade BenConsig.**
  - Renomeado para BenCrivo, com as cores, a fonte e a logo da BenConsig (claro e escuro).
  - Exportações em Excel com a marca: resumo, gráficos, filtros, destaques e links.
- [x] **Análise do áudio por lado.**
  - Estéreo separado, fala por lado, linha aberta × zero digital, bip de caixa postal, sugestão e aviso de tabulação contraditória.
- [ ] **Próximos.**
  - Política de retenção de áudio (LGPD).
  - Alembic, quando houver a primeira mudança de banco que não seja só "adicionar coluna" (hoje as colunas novas são criadas sozinhas, em SQLite e PostgreSQL).
  - Registro de auditoria de quem alterou o quê.
- [x] **Monitoria humana, fase 1.**
  - Sai a IA: o resultado da ligação vem da monitora de qualidade (perfil próprio).
  - Fila da monitoria, *não avaliável* com motivo, migração automática do banco antigo.
- [x] **Monitoria humana, fase 2.**
  - Script de vendas versionado (transcrito do PDF) e avaliação item a item com marcações no áudio, nota e falha crítica.
- [x] **Monitoria humana, fase 3.**
  - Supervisão por equipe (só a própria), levantamento, ciência com devolutiva e exportação.
- [x] **Monitoria humana, fase 4.**
  - Controle de ponto no lugar da planilha, com paridade testada; equipe dos operadores vinda do ponto.
- [x] **Monitoria humana, fase 5.**
  - Alertas de nota baixa, falha crítica, atraso recorrente e almoço longo (por equipe); relatório diário com monitoria e ponto; painel da operação e página do operador.

<div align="center"><sub>Feito para enxergar o que cada ligação realmente foi.</sub></div>


## Quem desligou: pasta da discadora (temporário)

A API do Argus ainda não informa quem desligou a ligação. Enquanto isso: exporte o relatório detalhado de ligações
no painel do Argus (CSV) e salve na pasta `DISCADORA_CSV_DIR` (padrão `data/discadora`). O BenCrivo importa sozinho a
cada `DISCADORA_CSV_MINUTOS` minutos (arquivos com mais de 30 s) e move o arquivo para `importados/` (ou `com_erro/`).
Quando o Argus expuser esse campo na API, esta pasta deixa de ser necessária.
