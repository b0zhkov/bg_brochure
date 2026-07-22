#!/usr/bin/env bash
# One-shot denser electronics catalog fill (Technopolis / Technomarket / …).
# Prefer hubs + search seeds; skip RSS/sitemap noise.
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

MAX_PRODUCTS="${BG_BROCHURE_ELECTRONICS_BOOST_MAX:-280}"
DELAY_MS="${BG_BROCHURE_INGEST_DELAY_MS:-700}"
OVERSAMPLE="${BG_BROCHURE_ELECTRONICS_BOOST_OVERSAMPLE:-8}"

echo "== electronics boost: max=${MAX_PRODUCTS} oversample=${OVERSAMPLE} =="
bg-brochure-ingest \
  --source broshura \
  --max-products "${MAX_PRODUCTS}" \
  --delay-ms "${DELAY_MS}" \
  --oversample "${OVERSAMPLE}" \
  --electronics-only \
  --no-grocery-only \
  --no-use-sitemap \
  --no-use-rss \
  --use-search-seeds \
  --embed \
  --write-report \
  --format json \
  --pretty \
  "$@"

echo "== quarantine uncredible =="
bg-brochure-gc --quarantine-uncredible --format json || true

echo "== embed missing =="
bg-brochure-embed --missing-only --backend auto --format json || true

echo "== status =="
bg-brochure-status --format text --strict || true
