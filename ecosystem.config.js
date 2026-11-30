// BenCrivo no pm2 (alternativa ao Docker). Funciona no Windows e no Linux.
//
//   Produção:      npm --prefix frontend run build   (uma vez, e a cada atualização)
//                  pm2 start ecosystem.config.js
//   Desenvolvimento (recarrega ao salvar; no Windows o painel roda em produção, ver abaixo):
//                  pm2 start ecosystem.config.js --env dev
//
//   pm2 status · pm2 logs · pm2 restart all · pm2 stop all
//   Subir junto com o computador/servidor: pm2 save && pm2 startup (no Windows: pm2-windows-startup)
//
// O backend usa o Python do ambiente virtual em backend/.venv (criado por scripts/dev.ps1 ou scripts/dev.sh).
const path = require("path");
const fs = require("fs");

const raiz = __dirname;
const win = process.platform === "win32";
const venv = path.join(raiz, "backend", ".venv", win ? "Scripts/python.exe" : "bin/python");
const python = fs.existsSync(venv) ? venv : win ? "python" : "python3";
const next = path.join(raiz, "frontend", "node_modules", "next", "dist", "bin", "next");

module.exports = {
  apps: [
    {
      name: "bencrivo-api",
      cwd: path.join(raiz, "backend"),
      script: python,
      interpreter: "none",
      args: "-m uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers",
      env: { PYTHONUNBUFFERED: "1" },
      env_dev: { PYTHONUNBUFFERED: "1", PM2_DEV: "1" },
      autorestart: true,
      windowsHide: true, // no Windows, sem janela de console piscando
      min_uptime: "10s", // caiu antes de 10 s = falha de inicialização (porta ocupada, .env...)
      max_restarts: 10,
      exp_backoff_restart_delay: 2000, // se falhar, espera cada vez mais antes de tentar de novo
    },
    {
      name: "bencrivo-web",
      cwd: path.join(raiz, "frontend"),
      script: next,
      args: "start -p 3000",
      env: { NODE_ENV: "production", BACKEND_URL: "http://127.0.0.1:8000" },
      env_dev: { NODE_ENV: "development", BACKEND_URL: "http://127.0.0.1:8000" },
      autorestart: true,
      windowsHide: true,
      min_uptime: "10s",
      max_restarts: 10,
      exp_backoff_restart_delay: 2000,
    },
  ],
};

// Em modo dev o Next roda "next dev" (recarrega ao salvar). No Windows, não: o "next dev" abre processos
// auxiliares com janela própria e, por baixo do pm2, fecha e reabre sem parar. Lá o painel roda sempre em
// produção (rode "npm --prefix frontend run build" depois de atualizar o código). Para forçar: BENCRIVO_NEXT_DEV=1.
const querDev = process.argv.includes("dev") || process.env.BENCRIVO_DEV === "1";
if (querDev && (!win || process.env.BENCRIVO_NEXT_DEV === "1")) {
  module.exports.apps[1].args = "dev -p 3000";
}
