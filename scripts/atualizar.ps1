# Atualiza o BenCrivo e sobe a API e o painel SÓ NA MÁQUINA (http://localhost:3000), num comando só:
#   powershell -ExecutionPolicy Bypass -File scripts\atualizar.ps1            -> localhost (fecha o ngrok, se estiver aberto)
#   powershell -ExecutionPolicy Bypass -File scripts\atualizar.ps1 -Ngrok     -> também publica na internet pelo ngrok
# ou dê dois cliques em ATUALIZAR.bat (localhost) / PUBLICAR.bat (com ngrok), na pasta do projeto.
# Faz: baixa a versão nova do GitHub -> instala o que faltar -> compila o painel -> reinicia pelo pm2
#      -> (se o ngrok estiver instalado) publica o painel na internet, na porta certa (3000).
param([switch]$Ngrok)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

Write-Host "-> baixando a versão nova (git pull)"
# arquivos que o próprio Next regrava ao compilar (painel e cópia de teste): não são mudança de verdade
$antes = $ErrorActionPreference; $ErrorActionPreference = "Continue"
git checkout -- frontend/tsconfig.json frontend/next-env.d.ts 2>&1 | Out-Null
$ErrorActionPreference = $antes
git pull --ff-only
if ($LASTEXITCODE -ne 0) { throw "git pull falhou: há mudanças locais? Rode 'git status' e me mande o resultado." }

# instala, compila e sobe a API (:8000) e o painel (:3000) pelo pm2
& (Join-Path $PSScriptRoot "dev.ps1")

# ngrok: sempre para a porta 3000 (o painel); a API vai junto pelo painel (/api)
$antes = $ErrorActionPreference; $ErrorActionPreference = "Continue"
Get-Process ngrok -ErrorAction SilentlyContinue | Stop-Process -Force  # sem -Ngrok: fica só no localhost
$ErrorActionPreference = $antes
if (-not $Ngrok) {
  Write-Host "Painel só nesta máquina: http://localhost:3000  (para publicar na internet: PUBLICAR.bat)"
} elseif (Get-Command ngrok -ErrorAction SilentlyContinue) {
  Write-Host "-> publicando o painel no ngrok (porta 3000)"
  Start-Process ngrok -ArgumentList "http", "3000" -WindowStyle Minimized
  Start-Sleep -Seconds 4
  try {
    $t = Invoke-RestMethod "http://127.0.0.1:4040/api/tunnels"
    Write-Host ("Endereço público: " + ($t.tunnels | Select-Object -First 1).public_url)
  } catch { Write-Host "ngrok aberto (minimizado). O endereço aparece na janela dele." }
} else {
  Write-Host "ngrok não encontrado: o painel está só em http://localhost:3000"
}
Write-Host ""
Write-Host "Pronto. Para ver se está tudo no ar: pm2 status"
