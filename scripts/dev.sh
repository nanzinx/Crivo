#!/usr/bin/env bash
# Sobe o BenCrivo em modo desenvolvimento (Linux/Mac): backend em :8000 e painel em :3000.
#   ./scripts/dev.sh           -> instala o que faltar e sobe (Ctrl+C encerra)
#   ./scripts/dev.sh --demo    -> idem, com 600 ligações fictícias para testar
#   ./scripts/dev.sh --pm2     -> sobe pelo pm2, em segundo plano
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -f .env ]] || { cp .env.example .env; echo ".env criado a partir do .env.example"; }

if [[ ! -x backend/.venv/bin/python ]]; then
  echo "→ criando o ambiente Python (backend/.venv)"
  python3 -m venv backend/.venv
fi
backend/.venv/bin/pip install -q -r backend/requirements.txt
[[ -d frontend/node_modules ]] || (cd frontend && npm install)

if [[ " $* " == *" --demo "* ]]; then
  (cd backend && .venv/bin/python -m scripts.seed_demo --limpar >/dev/null 2>&1 || true; .venv/bin/python -m scripts.seed_demo)
fi

if [[ " $* " == *" --pm2 "* ]]; then
  command -v pm2 >/dev/null || npm install -g pm2
  BENCRIVO_DEV=1 pm2 start ecosystem.config.js --env dev
  pm2 status
  echo "Painel: http://localhost:3000   ·   logs: pm2 logs"
  exit 0
fi

echo "Painel: http://localhost:3000   ·   API: http://localhost:8000/docs   (Ctrl+C encerra)"
(cd backend && .venv/bin/python -m uvicorn app.main:app --reload --port 8000) &
API=$!
trap 'kill $API 2>/dev/null' EXIT
cd frontend && BACKEND_URL=http://127.0.0.1:8000 npx next dev -p 3000
