#!/usr/bin/env bash
# Ingest all JSON files from data/inbox/ into promotions/baselines.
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

INBOX_DIR="${1:-${PROJECT_ROOT}/data/inbox}"
mkdir -p "${INBOX_DIR}" "${PROJECT_ROOT}/data/inbox/processed"

exec bg-brochure-ingest \
  --from-inbox-dir "${INBOX_DIR}" \
  --format json \
  --pretty \
  "$@"
