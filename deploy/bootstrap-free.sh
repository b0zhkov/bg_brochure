#!/usr/bin/env bash
# Free-tier project bootstrap: DB up, city-wide staple seed, multi-city stores,
# optional inbox pack + broshura (best-effort), embed, status.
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
export BG_BROCHURE_USE_VECTOR="${BG_BROCHURE_USE_VECTOR:-0}"

cd "${PROJECT_ROOT}"

echo "== docker db =="
docker compose up -d
sleep 2

echo "== migrate =="
bg-brochure-migrate --format json

echo "== seed city-wide staples (Lidl/Kaufland/Billa) =="
# Full refresh of fixture staples (demo foundation)
bg-brochure-seed --format json

echo "== multi-city store coords (fixture, free) =="
bg-brochure-stores-seed \
  --from-json data/fixtures/sample_store_locations_multi_city.json \
  --format json

echo "== inbox free pack (merge) =="
bg-brochure-ingest \
  --from-json data/fixtures/sample_ingest_offers.json \
  --format json || true

echo "== broshura live (best-effort, free; may upsert 0 grocery) =="
bg-brochure-ingest \
  --source broshura \
  --max-products 40 \
  --delay-ms 500 \
  --oversample 3 \
  --grocery-only \
  --no-use-search-seeds \
  --write-report \
  --format json || true

echo "== embed missing vectors =="
bg-brochure-embed --missing-only --backend auto --format json || true

echo "== gc expired =="
bg-brochure-gc --format json || true

echo "== catalog status =="
bg-brochure-status --format text

echo "Bootstrap free done. Try: bg-brochure-shop --message 'мляко' --city Plovdiv --format text"
