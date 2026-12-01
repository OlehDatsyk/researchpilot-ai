#!/bin/sh
# Container entrypoint. ROLE=web (default) runs the API (+ embedded worker unless EMBEDDED_WORKER=false);
# ROLE=worker runs only the background research worker.
set -eu
cd /app/backend

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
  echo "Running database migrations..."
  alembic upgrade head
fi

if [ "${ROLE:-web}" = "worker" ]; then
  exec python -m app.worker
fi

exec uvicorn app.main:get_app --factory \
  --host 0.0.0.0 --port "${PORT:-8000}" \
  --proxy-headers --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1}" \
  --timeout-keep-alive 30 --no-server-header
