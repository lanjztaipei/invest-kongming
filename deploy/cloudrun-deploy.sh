#!/usr/bin/env bash
set -euo pipefail

# Deploy Invest Kongming single-container public Demo to GCP Cloud Run + Cloud SQL.
#
# Required environment variables:
#   PROJECT_ID          GCP project ID
#   CLOUD_SQL_INSTANCE  Cloud SQL connection name (PROJECT:REGION:INSTANCE)
#
# Optional environment variables (with defaults):
#   REGION                 GCP region (default: asia-east1)
#   AR_REPO                Artifact Registry Docker repo name (default: invest-kongming)
#   SERVICE_NAME           Cloud Run service name (default: invest-kongming)
#   DATABASE_URL_SECRET    Secret Manager secret name holding DATABASE_URL (default: invest-kongming-database-url)
#   SERVICE_ACCOUNT        Dedicated Cloud Run runtime service account email (recommended)
#   CORS_ORIGINS           Optional comma-separated allowed origins without trailing slash (default: empty / same-origin only in prod)
#   FORWARDED_ALLOW_IPS    Trusted reverse proxy IPs for X-Forwarded-* headers (default: * behind Cloud Run GFE)
#   IMAGE_TAG              Docker image tag (default: git short SHA or UTC timestamp)
#   MIN_INSTANCES          Cloud Run min instances (default: 1 for zero cold start)
#   MAX_INSTANCES          Cloud Run max instances (default: 2)
#   MEMORY                 Cloud Run memory limit (default: 1Gi)
#   CPU                    Cloud Run vCPU limit (default: 1)
#   DB_POOL_SIZE           SQLAlchemy pool size per instance (default: 3)
#   DB_MAX_OVERFLOW        SQLAlchemy max overflow per instance (default: 4)
#   DEMO_SESSION_TTL_HOURS Demo visitor session TTL in hours (default: 24)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

require_cmd() {
    if ! command -v "$1" >/dev/null 2>&1; then
        echo "[error] Required command not found: $1" >&2
        exit 1
    fi
}

require_env() {
    local var_name="$1"
    if [[ -z "${!var_name:-}" ]]; then
        echo "[error] Required environment variable is not set: ${var_name}" >&2
        exit 1
    fi
}

require_cmd gcloud
require_env PROJECT_ID
require_env CLOUD_SQL_INSTANCE

if [[ "${CLOUD_SQL_INSTANCE}" != *:*:* ]]; then
    echo "[error] CLOUD_SQL_INSTANCE must use 'PROJECT:REGION:INSTANCE' format (got: ${CLOUD_SQL_INSTANCE})" >&2
    exit 1
fi

REGION="${REGION:-asia-east1}"
AR_REPO="${AR_REPO:-invest-kongming}"
SERVICE_NAME="${SERVICE_NAME:-invest-kongming}"
DATABASE_URL_SECRET="${DATABASE_URL_SECRET:-invest-kongming-database-url}"
SERVICE_ACCOUNT="${SERVICE_ACCOUNT:-}"
CORS_ORIGINS="${CORS_ORIGINS:-}"
FORWARDED_ALLOW_IPS="${FORWARDED_ALLOW_IPS:-*}"
MIN_INSTANCES="${MIN_INSTANCES:-1}"
MAX_INSTANCES="${MAX_INSTANCES:-2}"
MEMORY="${MEMORY:-1Gi}"
CPU="${CPU:-1}"
DB_POOL_SIZE="${DB_POOL_SIZE:-3}"
DB_MAX_OVERFLOW="${DB_MAX_OVERFLOW:-4}"
DEMO_SESSION_TTL_HOURS="${DEMO_SESSION_TTL_HOURS:-24}"

if [[ -z "${IMAGE_TAG:-}" ]]; then
    if git -C "${REPO_ROOT}" rev-parse --short HEAD >/dev/null 2>&1; then
        IMAGE_TAG="$(git -C "${REPO_ROOT}" rev-parse --short HEAD)"
    else
        IMAGE_TAG="$(date -u +%Y%m%d%H%M%S)"
    fi
fi

IMAGE_URI="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/${SERVICE_NAME}:${IMAGE_TAG}"

echo "[deploy] Project:            ${PROJECT_ID}"
echo "[deploy] Region:             ${REGION}"
echo "[deploy] Service:            ${SERVICE_NAME}"
echo "[deploy] Image URI:          ${IMAGE_URI}"
echo "[deploy] Cloud SQL Instance: ${CLOUD_SQL_INSTANCE}"
echo "[deploy] Secret Name:        ${DATABASE_URL_SECRET}"

echo "[deploy] Building and pushing container image via Cloud Build..."
gcloud builds submit \
    --project "${PROJECT_ID}" \
    --tag "${IMAGE_URI}" \
    "${REPO_ROOT}"

# Use '@' as gcloud env-var delimiter so comma-separated CORS_ORIGINS / FORWARDED_ALLOW_IPS values are preserved intact.
ENV_VARS="ENV=prod@APP_MODE=demo@LOG_LEVEL=INFO@RUN_MIGRATIONS=true@FORWARDED_ALLOW_IPS=${FORWARDED_ALLOW_IPS}@DB_POOL_SIZE=${DB_POOL_SIZE}@DB_MAX_OVERFLOW=${DB_MAX_OVERFLOW}@DEMO_SESSION_TTL_HOURS=${DEMO_SESSION_TTL_HOURS}"
if [[ -n "${CORS_ORIGINS}" ]]; then
    ENV_VARS="${ENV_VARS}@CORS_ORIGINS=${CORS_ORIGINS}"
fi

DEPLOY_ARGS=(
    run deploy "${SERVICE_NAME}"
    --project "${PROJECT_ID}"
    --region "${REGION}"
    --image "${IMAGE_URI}"
    --platform managed
    --port 8080
    --min-instances "${MIN_INSTANCES}"
    --max-instances "${MAX_INSTANCES}"
    --memory "${MEMORY}"
    --cpu "${CPU}"
    --add-cloudsql-instances "${CLOUD_SQL_INSTANCE}"
    --set-env-vars "^@^${ENV_VARS}"
    --set-secrets "DATABASE_URL=${DATABASE_URL_SECRET}:latest"
    --allow-unauthenticated
)

if [[ -n "${SERVICE_ACCOUNT}" ]]; then
    DEPLOY_ARGS+=(--service-account "${SERVICE_ACCOUNT}")
fi

echo "[deploy] Deploying to Cloud Run..."
gcloud "${DEPLOY_ARGS[@]}"

SERVICE_URL="$(gcloud run services describe "${SERVICE_NAME}" \
    --project "${PROJECT_ID}" \
    --region "${REGION}" \
    --format='value(status.url)')"

echo "[deploy] Deployed successfully: ${SERVICE_URL}"

if [[ -z "${CORS_ORIGINS}" ]]; then
    echo "[note] CORS_ORIGINS is unset: ENV=prod defaults to same-origin only (cross-origin CORS disabled)."
    echo "       Only set CORS_ORIGINS if an external frontend domain needs cross-origin access."
fi

if command -v curl >/dev/null 2>&1; then
    echo "[deploy] Verifying ${SERVICE_URL}/health ..."
    curl -fsS "${SERVICE_URL}/health"
    echo ""
fi
