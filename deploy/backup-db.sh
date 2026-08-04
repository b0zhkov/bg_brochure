#!/usr/bin/env bash
# Daily Postgres backup for bg-brochure (keep 7 days).
# Prefer TCP pg_dump via DATABASE_URL so OpenClaw isolated crons work
# without docker.sock access.
set -euo pipefail

ENV_FILE="${HOME}/.openclaw/bg-brochure.env"
if [[ -f "${ENV_FILE}" ]]; then
  # shellcheck disable=SC1090
  set -a
  source "${ENV_FILE}"
  set +a
fi

BACKUP_DIR="${BG_BROCHURE_BACKUP_DIR:-${HOME}/backups/bg-brochure}"
KEEP_DAYS="${BG_BROCHURE_BACKUP_KEEP_DAYS:-7}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
CONTAINER="${BG_BROCHURE_DB_CONTAINER:-bg-brochure-db}"
mkdir -p "${BACKUP_DIR}"

OUT="${BACKUP_DIR}/bgbrochure-${STAMP}.sql.gz"

dump_via_tcp() {
  if [[ -z "${DATABASE_URL:-}" ]]; then
    return 1
  fi
  if ! command -v pg_dump >/dev/null 2>&1; then
    return 1
  fi
  # Explicit TCP path — never requires docker.sock
  pg_dump --no-owner --no-acl "${DATABASE_URL}"
}

dump_via_docker() {
  local cid
  if ! command -v docker >/dev/null 2>&1; then
    return 1
  fi
  if [[ ! -S /var/run/docker.sock ]]; then
    return 1
  fi
  # May fail in isolated crons without docker group
  # Exact name match — "name=bg-brochure-db" also hits bg-brochure-db-test.
  cid="$(docker ps -q --filter "name=^/${CONTAINER}$" 2>/dev/null | head -1)" || return 1
  if [[ -z "${cid}" ]]; then
    cid="$(docker ps --format '{{.ID}} {{.Names}}' 2>/dev/null \
      | awk -v n="${CONTAINER}" '$2 == n { print $1; exit }')" || true
  fi
  if [[ -z "${cid}" ]]; then
    return 1
  fi
  docker exec -i "${cid}" pg_dump -U bgbrochure bgbrochure
}

if dump_via_tcp | gzip -c > "${OUT}"; then
  :
elif dump_via_docker | gzip -c > "${OUT}"; then
  :
else
  rm -f "${OUT}" 2>/dev/null || true
  echo "{\"error\":\"backup failed: need pg_dump+DATABASE_URL or docker access\",\"type\":\"BackupError\"}" >&2
  exit 1
fi

SIZE="$(wc -c < "${OUT}" | tr -d ' ')"
if [[ "${SIZE}" -lt 1000 ]]; then
  echo "{\"error\":\"backup too small (${SIZE} bytes)\",\"path\":\"${OUT}\",\"type\":\"BackupError\"}" >&2
  exit 1
fi

find "${BACKUP_DIR}" -type f -name 'bgbrochure-*.sql.gz' -mtime "+${KEEP_DAYS}" -delete 2>/dev/null || true
echo "{\"ok\":true,\"path\":\"${OUT}\",\"bytes\":${SIZE},\"keep_days\":${KEEP_DAYS}}"
