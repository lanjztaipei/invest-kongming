#!/usr/bin/env sh
set -eu

run_migrations_flag="$(printf '%s' "${RUN_MIGRATIONS:-true}" | tr '[:upper:]' '[:lower:]')"
case "${run_migrations_flag}" in
    true|1|yes)
        echo "[entrypoint] Running Alembic migrations (alembic upgrade head)..."
        alembic upgrade head
        ;;
    *)
        echo "[entrypoint] Skipping Alembic migrations (RUN_MIGRATIONS=${RUN_MIGRATIONS:-false})"
        ;;
esac

port_value="${PORT:-8080}"
echo "[entrypoint] Starting Uvicorn on 0.0.0.0:${port_value}..."
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "${port_value}" \
    --proxy-headers \
    --forwarded-allow-ips="*"
