#!/usr/bin/env bash
# Free-tier catalog growth:
#   1) unmatched queries → extra broshura seeds + admin drafts
#   2) drain data/inbox/*.json (incl. admin paste packs)
#   3) load curated food + electronics peer fixtures
#   4) embed + status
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

echo "== seeds from unmatched =="
bg-brochure-seeds --format text || true

echo "== brochure PDFs (if any under data/brochures/raw) =="
if [[ "${BG_BROCHURE_BROCHURE_PDFS:-1}" == "1" ]]; then
  bg-brochure-brochures --ingest --embed --move-processed --format text || true
fi

echo "== drain inbox =="
bg-brochure-ingest --from-inbox-dir --embed --format json || true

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
