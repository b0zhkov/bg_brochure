#!/usr/bin/env bash
# Catalog health check with optional production SLOs + admin alert.
# Usage:
#   ./run-catalog-health.sh              # print JSON status
#   ./run-catalog-health.sh --strict     # exit non-zero on SLO fail
#   ./run-catalog-health.sh --strict --alert
# Env:
#   BG_BROCHURE_ALERT_TELEGRAM_TARGET   Telegram user/chat id for openclaw message send
#   BG_BROCHURE_ALERT_ON_SLO=1          enable alert when --alert is passed (default 1)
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

STRICT=0
ALERT=0
EXTRA=()
for arg in "$@"; do
  case "${arg}" in
    --strict) STRICT=1 ;;
    --alert) ALERT=1 ;;
    *) EXTRA+=("${arg}") ;;
  esac
done

STATUS_ARGS=(--format json --pretty)
if [[ "${STRICT}" -eq 1 ]]; then
  STATUS_ARGS+=(--strict)
fi

set +e
OUT="$(bg-brochure-status "${STATUS_ARGS[@]}" "${EXTRA[@]}" 2>/dev/null)"
CODE=$?
set -e

echo "${OUT}"

# Always write last status for operators
RAW_DIR="${PROJECT_ROOT}/data/raw"
mkdir -p "${RAW_DIR}"
echo "${OUT}" > "${RAW_DIR}/catalog-status-last.json"

if [[ "${CODE}" -ne 0 && "${ALERT}" -eq 1 && "${BG_BROCHURE_ALERT_ON_SLO:-1}" == "1" ]]; then
  TARGET="${BG_BROCHURE_ALERT_TELEGRAM_TARGET:-}"
  MSG="bg-brochure catalog SLO FAIL (exit ${CODE})
$(echo "${OUT}" | python3 -c "
import json,sys
try:
  p=json.load(sys.stdin)
  print('healthy=', p.get('healthy'), 'slo_ok=', p.get('slo_ok'))
  for v in (p.get('slo_violations') or [])[:8]:
    print('-', v)
except Exception as e:
  print('parse error', e)
" 2>/dev/null || true)"
  echo "${MSG}" >> "${RAW_DIR}/catalog-alerts.log"
  if [[ -n "${TARGET}" ]] && command -v openclaw >/dev/null 2>&1; then
    openclaw message send \
      --channel telegram \
      --target "${TARGET}" \
      --message "${MSG}" \
      2>>"${RAW_DIR}/catalog-alerts.log" || true
  else
    echo "alert: no BG_BROCHURE_ALERT_TELEGRAM_TARGET or openclaw; logged only" \
      >> "${RAW_DIR}/catalog-alerts.log"
  fi
fi

exit "${CODE}"
