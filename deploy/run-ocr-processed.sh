#!/usr/bin/env bash
# OCR reprocess archived image PDFs under data/brochures/processed/.
# Tunable for B2s RAM: lower DPI / fewer pages if OOM.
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
export BG_BROCHURE_OCR_MAX_PAGES="${BG_BROCHURE_OCR_MAX_PAGES:-20}"
export BG_BROCHURE_OCR_DPI="${BG_BROCHURE_OCR_DPI:-120}"

echo "== OCR processed brochures (max_pages=${BG_BROCHURE_OCR_MAX_PAGES} dpi=${BG_BROCHURE_OCR_DPI}) =="
bg-brochure-brochures --from-processed --ocr --ingest --embed --format text "$@"

echo "== status =="
bg-brochure-status --format text || true
