#!/usr/bin/env bash
# Production broshura.bg ingest (OpenClaw cron entrypoint).
# Three passes:
#   1) all retail (food + tech + DIY + home) — hubs/RSS/sitemap
#   2) grocery-only + staple search seeds (мляко, яйца, …)
#   3) electronics-only + tech search seeds (телевизор, лаптоп, …)
#      so Technopolis / Zora / Technomarket / Maxxmart / TeMax compete
# VM-safe: HTTP only. Writes data/raw/ingest-last.json (last pass wins).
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

MAX_PRODUCTS="${BG_BROCHURE_INGEST_MAX_PRODUCTS:-140}"
GROCERY_MAX="${BG_BROCHURE_INGEST_GROCERY_MAX:-150}"
ELECTRONICS_MAX="${BG_BROCHURE_INGEST_ELECTRONICS_MAX:-200}"
DELAY_MS="${BG_BROCHURE_INGEST_DELAY_MS:-800}"
OVERSAMPLE="${BG_BROCHURE_INGEST_OVERSAMPLE:-5}"
ELECTRONICS_OVERSAMPLE="${BG_BROCHURE_INGEST_ELECTRONICS_OVERSAMPLE:-6}"
GROCERY_OVERSAMPLE="${BG_BROCHURE_INGEST_GROCERY_OVERSAMPLE:-6}"

# Optional: also drain data/inbox/*.json first (non-fatal)
if [[ "${BG_BROCHURE_INGEST_INBOX_FIRST:-1}" == "1" ]]; then
  bg-brochure-ingest --from-inbox-dir --format json 2>/dev/null || true
fi

# Download any new direct-link chain flyer PDFs (writes
# data/raw/brochure-download-last.json), then extract + ingest them.
# Non-fatal — most chains are still manual-drop; see constants.py
# BROCHURE_DOWNLOAD_SOURCES for current per-chain coverage.
bg-brochure-download-brochures --format text || true
bg-brochure-brochures --ingest --embed --move-processed --format text || true

# Pass 1: all retail domains
bg-brochure-ingest \
  --source broshura \
  --max-products "${MAX_PRODUCTS}" \
  --delay-ms "${DELAY_MS}" \
  --oversample "${OVERSAMPLE}" \
  --no-grocery-only \
  --no-electronics-only \
  --use-sitemap \
  --use-rss \
  --no-use-search-seeds \
  --embed \
  --write-report \
  --format json \
  "$@"
status_all=$?

# Pass 2: supermarket staples (Kaufland/Billa/Lidl/… via hubs + seeds)
bg-brochure-ingest \
  --source broshura \
  --max-products "${GROCERY_MAX}" \
  --delay-ms "${DELAY_MS}" \
  --oversample "${GROCERY_OVERSAMPLE}" \
  --grocery-only \
  --no-electronics-only \
  --use-sitemap \
  --use-rss \
  --use-search-seeds \
  --embed \
  --write-report \
  --format json \
  "$@"
status_grocery=$?

# Pass 3: electronics specialists (Technopolis, Zora, Technomarket, …)
# Hubs + search seeds only (skip RSS/sitemap — they flood non-electronics IDs
# and waste fetch budget; last electronics run was Zora-heavy with thin peers).
bg-brochure-ingest \
  --source broshura \
  --max-products "${ELECTRONICS_MAX}" \
  --delay-ms "${DELAY_MS}" \
  --oversample "${ELECTRONICS_OVERSAMPLE}" \
  --electronics-only \
  --no-grocery-only \
  --no-use-sitemap \
  --no-use-rss \
  --use-search-seeds \
  --embed \
  --write-report \
  --format json \
  "$@"
status_electronics=$?

# Soft-expire absurd package prices left in catalog (non-fatal)
bg-brochure-gc --quarantine-uncredible --format json 2>/dev/null \
  | tee "${PROJECT_ROOT}/data/raw/gc-last.json" >/dev/null || true

# Health snapshot + optional Telegram alert on SLO fail (non-fatal for ingest exit)
if [[ -x "${PROJECT_ROOT}/deploy/run-catalog-health.sh" ]]; then
  "${PROJECT_ROOT}/deploy/run-catalog-health.sh" --strict --alert \
    >/dev/null 2>>"${PROJECT_ROOT}/data/raw/catalog-alerts.log" || true
else
  bg-brochure-status --format json 2>/dev/null \
    | tee "${PROJECT_ROOT}/data/raw/catalog-status-last.json" >/dev/null || true
fi

# Prefer non-zero if any pass failed
if [[ "${status_all}" -ne 0 ]]; then
  exit "${status_all}"
fi
if [[ "${status_grocery}" -ne 0 ]]; then
  exit "${status_grocery}"
fi
exit "${status_electronics}"
