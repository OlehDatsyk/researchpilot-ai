#!/bin/bash
# ResearchPilot AI - one-click local start for macOS (double-click in Finder).
# Requires Python 3.12+ and Node.js 20+. Uses SQLite; no API keys needed to start.
set -e
cd "$(dirname "$0")"

PY=$(command -v python3.12 || command -v python3 || true)
if [ -z "$PY" ]; then echo "Python 3.12+ is required: https://www.python.org/downloads/"; read -r -p "Press Enter to close"; exit 1; fi
if ! command -v npm >/dev/null 2>&1; then echo "Node.js 20+ is required: https://nodejs.org/"; read -r -p "Press Enter to close"; exit 1; fi
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' || { echo "Python 3.12+ is required (found $("$PY" --version))"; read -r -p "Press Enter to close"; exit 1; }

if [ ! -f .env ]; then
  echo "Creating .env from .env.example with a random JWT secret..."
  SECRET=$("$PY" -c 'import secrets; print(secrets.token_urlsafe(48))')
  sed "s|JWT_SECRET_KEY=replace-with-a-long-random-value|JWT_SECRET_KEY=${SECRET}|" .env.example > .env
fi

cd backend
[ -x .venv/bin/python ] || "$PY" -m venv .venv
echo "Installing backend dependencies..."
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -e .

cd ../frontend
[ -d node_modules ] || npm ci --no-audit --no-fund
echo "Building frontend..."
npm run build

cd ../backend
echo "Applying database migrations..."
.venv/bin/alembic upgrade head

echo
echo "ResearchPilot AI is starting at http://127.0.0.1:8000  (press Ctrl+C to stop)"
(sleep 2 && open "http://127.0.0.1:8000") &
exec .venv/bin/python -m uvicorn app.main:get_app --factory --host 127.0.0.1 --port 8000
