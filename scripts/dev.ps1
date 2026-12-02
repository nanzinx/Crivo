# Sobe o BenCrivo em modo desenvolvimento no Windows: backend em :8000 e painel em :3000.
#   powershell -ExecutionPolicy Bypass -File scripts\dev.ps1           -> instala o que faltar, compila o painel e sobe pelo pm2
#   powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 -Demo     -> idem, com 600 ligações fictícias
#   powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 -Parar    -> para tudo
# Precisa: Python 3.11+ e Node.js 20+ instalados (python e npm no PATH).
param([switch]$Demo, [switch]$Parar)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

# "pm2 delete" de um processo que não existe escreve erro: no Windows PowerShell isso parava o script (Stop)
function Remover-Processos {
  $antes = $ErrorActionPreference
  $ErrorActionPreference = "Continue"
  try { pm2 delete bencrivo-api bencrivo-web 2>&1 | Out-Null } catch { }
  $ErrorActionPreference = $antes
}

if ($Parar) { Remover-Processos; exit 0 }

if (-not (Test-Path ".env")) {
  Copy-Item ".env.example" ".env"
  Write-Host ".env criado a partir do .env.example"
}
if (-not (Test-Path "backend\.venv\Scripts\python.exe")) {
  Write-Host "-> criando o ambiente Python (backend\.venv)"
  python -m venv backend\.venv
}
& backend\.venv\Scripts\python.exe -m pip install -q -r backend\requirements.txt
if (-not (Test-Path "frontend\node_modules")) { Push-Location frontend; npm install; Pop-Location }
if (-not (Get-Command pm2 -ErrorAction SilentlyContinue)) { npm install -g pm2 }

if ($Demo) {
  Push-Location backend
  & .venv\Scripts\python.exe -m scripts.seed_demo --limpar 2>$null
  & .venv\Scripts\python.exe -m scripts.seed_demo
  Pop-Location
}

# No Windows o painel roda em modo produção sob o pm2 ("next dev" fica fechando e reabrindo janelas):
# compila o painel e sobe. Depois de atualizar o código (git pull), rode este script de novo.
Write-Host "-> compilando o painel (1 a 2 minutos)"
Push-Location frontend; npm run build; Pop-Location
Remover-Processos
pm2 start ecosystem.config.js
pm2 status
Write-Host ""
Write-Host "Painel: http://localhost:3000   API: http://localhost:8000/docs"
Write-Host "Logs: pm2 logs   ·   Parar: powershell -File scripts\dev.ps1 -Parar"
Start-Process "http://localhost:3000"
