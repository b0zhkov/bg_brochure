#!/usr/bin/env bash
# Nightly golden-query suite. Alerts Telegram on failure.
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
export BG_BROCHURE_USE_VECTOR="${BG_BROCHURE_USE_VECTOR:-0}"

RAW_DIR="${PROJECT_ROOT}/data/raw"
mkdir -p "${RAW_DIR}"
REPORT="${RAW_DIR}/golden-eval-last.json"
LOG="${RAW_DIR}/golden-eval.log"

set +e
OUT="$(bg-brochure-eval --format json --pretty 2>&1)"
CODE=$?
set -e

echo "${OUT}" | tee "${REPORT}"
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) exit=${CODE}" >> "${LOG}"

if [[ "${CODE}" -ne 0 ]]; then
  TARGET="${BG_BROCHURE_ALERT_TELEGRAM_TARGET:-}"
  SUMMARY="$(echo "${OUT}" | python3 -c "
import json,sys
try:
  p=json.load(sys.stdin)
  print(f\"golden eval FAIL {p.get('passed')}/{p.get('total')}\")
  for c in p.get('cases') or []:
    if not c.get('ok'):
      print('-', c.get('id'), ';'.join(c.get('failures') or [])[:120])
except Exception as e:
  print('golden eval FAIL (parse error)', e)
" 2>/dev/null || echo "golden eval FAIL exit=${CODE}")"
  echo "${SUMMARY}" >> "${LOG}"
  if [[ -n "${TARGET}" ]] && command -v openclaw >/dev/null 2>&1; then
    openclaw message send \
      --channel telegram \
      --target "${TARGET}" \
      --message "${SUMMARY}" \
      2>>"${LOG}" || true
  fi
  exit "${CODE}"
fi

exit 0
