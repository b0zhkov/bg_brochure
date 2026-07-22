#!/usr/bin/env bash
# Process PDFs in data/brochures/raw/{chain}/ → extract → ingest → embed.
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

# Ensure chain folders exist for convenience
RAW="${PROJECT_ROOT}/data/brochures/raw"
for chain in lidl kaufland billa fantastico t-market technopolis technomarket zora maxxmart temax; do
  mkdir -p "${RAW}/${chain}"
done

echo "== brochure PDFs =="
bg-brochure-brochures --ingest --embed --move-processed --format text "$@"

echo "== status =="
bg-brochure-status --format text || true
