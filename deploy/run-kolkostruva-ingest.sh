#!/usr/bin/env bash
# Daily kolkostruva.bg official price feed ingest (OpenClaw cron entrypoint).
# Government open data (КЗП чл. 55б): one small HTTP GET for today's ZIP,
# already-cached days are skipped. See docs/brochure_supply_fix.md.
# Writes data/raw/kolkostruva-last.json.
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

# Daily steady-state only needs the last couple of days (today may not be
# published yet, yesterday sometimes lands late); the timer runs daily so
# this naturally catches up. Run with --days 14 once manually to backfill
# the full rolling archive on a fresh checkout.
DAYS="${BG_BROCHURE_KOLKOSTRUVA_DAYS:-3}"

bg-brochure-kolkostruva --days "${DAYS}" --embed --format json "$@"
