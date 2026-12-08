# Sobe uma CÓPIA DE TESTE do BenCrivo, separada da de verdade (para validar antes de usar):
#   - painel em http://localhost:3100 e API em http://localhost:8100 (a de verdade continua em 3000/8000);
#   - banco próprio (data\teste.db) com 600 ligações fictícias; sem login e SEM falar com o Argus.
# Uso: dois cliques em TESTE.bat (na pasta do projeto). Para parar: feche as duas janelas que abrirem.
# Para começar do zero: apague data\teste.db e rode de novo.
$ErrorActionPreference = "Stop"
$raiz = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $raiz
$py = Join-Path $raiz "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Rode primeiro o ATUALIZAR.bat (ele instala o ambiente Python)." }
if (-not (Test-Path "frontend\node_modules")) { Push-Location frontend; npm install; Pop-Location }

$banco = (Join-Path $raiz "data\teste.db") -replace "\\", "/"
# o que vem daqui vale mais que o .env: banco de teste, sem login e sem token do Argus
$env:DATABASE_URL = "sqlite:///$banco"
$env:AUTH_ATIVO = "false"
$env:ARGUS_TOKEN = ""
$env:ARGUS_CAMPAIGN_IDS = ""
$env:ARGUS_DOWNLOAD_DIR = (Join-Path $raiz "data\teste_argus")

if (-not (Test-Path (Join-Path $raiz "data\teste.db"))) {
  Write-Host "-> criando o banco de teste com ligações fictícias"
  Push-Location backend
  & $py -m scripts.seed_demo
  Pop-Location
}

Write-Host "-> API de teste em http://localhost:8100"
Start-Process powershell -WorkingDirectory (Join-Path $raiz "backend") -ArgumentList "-NoExit", "-Command",
  "`$env:DATABASE_URL='$($env:DATABASE_URL)'; `$env:AUTH_ATIVO='false'; `$env:ARGUS_TOKEN=''; `$env:ARGUS_CAMPAIGN_IDS=''; `$env:ARGUS_DOWNLOAD_DIR='$($env:ARGUS_DOWNLOAD_DIR)'; & '$py' -m uvicorn app.main:app --port 8100"

Write-Host "-> painel de teste em http://localhost:3100 (a primeira página demora alguns segundos para compilar)"
Start-Process powershell -WorkingDirectory (Join-Path $raiz "frontend") -ArgumentList "-NoExit", "-Command",
  "`$env:BACKEND_URL='http://127.0.0.1:8100'; `$env:NEXT_DIST_DIR='.next-teste'; npx next dev -p 3100"

Start-Sleep -Seconds 12
Start-Process "http://localhost:3100"
Write-Host ""
Write-Host "Cópia de teste no ar: http://localhost:3100  (feche as duas janelas para parar)"
