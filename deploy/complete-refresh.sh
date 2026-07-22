#!/usr/bin/env bash
# One-shot free-tier refresh: inbox → broshura (all + grocery) → status gate → smoke.
set -euo pipefail

ENV_FILE="${HOME}/.openclaw/bg-brochure.env"
if [[ -f "${ENV_FILE}" ]]; then
  # shellcheck disable=SC1090
  set -a
  source "${ENV_FILE}"
  set +a
fi

PROJECT_ROOT="${BG_BROCHURE_ROOT:-${HOME}/bg-brochure}"
export PATH="${HOME}/.local/bin:${PROJECT_ROOT}/.venv/bin:${PATH}"
export BG_BROCHURE_EMBED_BACKEND="${BG_BROCHURE_EMBED_BACKEND:-local}"
export BG_BROCHURE_EMBED_URL="${BG_BROCHURE_EMBED_URL:-http://127.0.0.1:8765}"

cd "${PROJECT_ROOT}"

echo "==> broshura dual-pass ingest"
"${PROJECT_ROOT}/deploy/run-broshura-ingest.sh"

echo "==> catalog status (strict live check)"
if ! bg-brochure-status --format text --strict; then
  echo "WARNING: catalog failed --strict (fixture-only or unhealthy)." >&2
  bg-brochure-status --format text || true
  # Soft fail: still run smoke so operators see ranking with fixtures
fi

echo "==> smoke shop"
"${PROJECT_ROOT}/deploy/smoke-shop.sh" || true

echo "==> done"
bg-brochure-status --format text
