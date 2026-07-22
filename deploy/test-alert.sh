#!/usr/bin/env bash
# Send a one-shot Telegram test alert (or a forced SLO-fail health alert).
# Requires BG_BROCHURE_ALERT_TELEGRAM_TARGET in ~/.openclaw/bg-brochure.env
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

TARGET="${BG_BROCHURE_ALERT_TELEGRAM_TARGET:-}"
if [[ -z "${TARGET}" ]]; then
  echo "ERROR: BG_BROCHURE_ALERT_TELEGRAM_TARGET is not set in ${ENV_FILE}" >&2
  echo "Add: BG_BROCHURE_ALERT_TELEGRAM_TARGET=<your_numeric_telegram_id>" >&2
  exit 2
fi

MODE="${1:-ping}"

if [[ "${MODE}" == "ping" ]]; then
  MSG="bg-brochure alert test OK ($(date -u +%Y-%m-%dT%H:%MZ))"
  openclaw message send \
    --channel telegram \
    --target "${TARGET}" \
    --message "${MSG}"
  echo "sent ping to target (len=${#TARGET})"
  exit 0
fi

if [[ "${MODE}" == "slo-fail" ]]; then
  # Force a temporary SLO failure so run-catalog-health --alert fires
  export BG_BROCHURE_SLO_MIN_LIVE_PROMOS=999999
  "${PROJECT_ROOT}/deploy/run-catalog-health.sh" --strict --alert || true
  echo "forced SLO-fail health alert attempted"
  exit 0
fi

echo "Usage: $0 [ping|slo-fail]" >&2
exit 1
