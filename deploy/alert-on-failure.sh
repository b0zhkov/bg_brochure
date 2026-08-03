#!/usr/bin/env bash
# Telegram alert for a failed systemd --user unit, invoked via OnFailure=.
# Usage: alert-on-failure.sh <failed-unit-name>
# Env:
#   BG_BROCHURE_ALERT_TELEGRAM_TARGET   Telegram user/chat id for openclaw message send
set -uo pipefail

UNIT="${1:-unknown-unit}"

ENV_FILE="${HOME}/.openclaw/bg-brochure.env"
if [[ -f "${ENV_FILE}" ]]; then
  # shellcheck disable=SC1090
  set -a
  source "${ENV_FILE}"
  set +a
fi

PROJECT_ROOT="${BG_BROCHURE_ROOT:-${HOME}/bg-brochure}"
export PATH="${HOME}/.local/bin:${PROJECT_ROOT}/.venv/bin:${PATH}"

RAW_DIR="${PROJECT_ROOT}/data/raw"
mkdir -p "${RAW_DIR}"

MSG="bg-brochure unit FAILED: ${UNIT}
Check: journalctl --user -u ${UNIT} -n 50"

echo "$(date -u +%FT%TZ) ${MSG}" >> "${RAW_DIR}/unit-failure-alerts.log"

TARGET="${BG_BROCHURE_ALERT_TELEGRAM_TARGET:-}"
if [[ -n "${TARGET}" ]] && command -v openclaw >/dev/null 2>&1; then
  openclaw message send \
    --channel telegram \
    --target "${TARGET}" \
    --message "${MSG}" \
    2>>"${RAW_DIR}/unit-failure-alerts.log" || true
else
  echo "alert: no BG_BROCHURE_ALERT_TELEGRAM_TARGET or openclaw; logged only" \
    >> "${RAW_DIR}/unit-failure-alerts.log"
fi

exit 0
