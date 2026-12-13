# syntax=docker/dockerfile:1

# =============================================================================
# Stage 1: Build React + Vite frontend static assets
# =============================================================================
FROM node:22-alpine AS frontend-builder

WORKDIR /frontend

# Install frontend dependencies first for optimal Docker layer caching
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

# Copy frontend source and build production static bundle into /frontend/dist
COPY frontend/ ./
RUN npm run build

# =============================================================================
# Stage 2: Minimal Python 3.12 runtime serving FastAPI + static SPA bundle
# =============================================================================
FROM python:3.12-slim AS runtime

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1 \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH" \
    XDG_CACHE_HOME="/tmp/.cache" \
    STATIC_DIR="/app/static" \
    PORT="8080" \
    RUN_MIGRATIONS="true"

# Install runtime-only Python dependencies (excludes dev & optional ibkr extras)
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
RUN uv sync --frozen --no-dev

# Copy backend application, Alembic migrations, and entrypoint script
COPY backend/alembic.ini ./alembic.ini
COPY backend/alembic ./alembic
COPY backend/app ./app
COPY backend/entrypoint.sh ./entrypoint.sh

# Copy built frontend static assets from Stage 1
COPY --from=frontend-builder /frontend/dist ./static

# Create unprivileged user and ensure entrypoint is executable; keep /app read-only for appuser
RUN groupadd --gid 10001 appgroup \
    && useradd --uid 10001 --gid appgroup --no-create-home --home-dir /app --shell /usr/sbin/nologin appuser \
    && chmod 0755 /app/entrypoint.sh

USER appuser

EXPOSE 8080

ENTRYPOINT ["/app/entrypoint.sh"]
