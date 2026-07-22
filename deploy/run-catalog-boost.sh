#!/usr/bin/env bash
# Load curated multi-chain food + electronics peer offers, embed, status.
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
export BG_BROCHURE_EMBED_URL="${BG_BROCHURE_EMBED_URL:-http://127.0.0.1:8765}"

echo "== food boost =="
bg-brochure-ingest \
  --from-json "${PROJECT_ROOT}/data/fixtures/catalog_boost_food.json" \
  --embed \
  --format json

echo "== electronics peers =="
bg-brochure-ingest \
  --from-json "${PROJECT_ROOT}/data/fixtures/electronics_peers.json" \
  --embed \
  --format json

echo "== sample offers (staples + demo tech) =="
bg-brochure-ingest \
  --from-json "${PROJECT_ROOT}/data/fixtures/sample_ingest_offers.json" \
  --embed \
  --format json || true

echo "== missing vectors =="
bg-brochure-embed --missing-only --backend auto --format json || true

echo "== status =="
bg-brochure-status --format text --strict || true
