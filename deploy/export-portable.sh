#!/usr/bin/env bash
# Build an encrypted, portable extract of bg-brochure + OpenClaw agent state.
#
# Package (inside the gpg archive):
#   meta/MANIFEST.txt
#   db/bgbrochure-*.sql.gz          (fresh pg_dump via backup-db.sh)
#   data/                           (project brochure/raw/inbox fixtures)
#   openclaw/                       (selected ~/.openclaw paths; no tools/)
#   secrets/bg-brochure.env         (project .env)
#
# Usage:
#   ./deploy/export-portable.sh              # interactive gpg passphrase
#   EXPORT_PORTABLE_DRY_RUN=1 ./deploy/export-portable.sh   # stage only
#   GPG_PASSPHRASE='…' ./deploy/export-portable.sh          # non-interactive
#
# Never commit the resulting .gpg or real secrets. Copy the archive OFF this VM.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

ENV_FILE="${HOME}/.openclaw/bg-brochure.env"
if [[ -f "${ENV_FILE}" ]]; then
  # shellcheck disable=SC1090
  set -a
  source "${ENV_FILE}"
  set +a
fi

PROJECT_ROOT="${BG_BROCHURE_ROOT:-${PROJECT_ROOT}}"
OPENCLAW_HOME="${OPENCLAW_HOME:-${HOME}/.openclaw}"
BACKUP_DIR="${BG_BROCHURE_BACKUP_DIR:-${HOME}/backups/bg-brochure}"
OUT_DIR="${BG_BROCHURE_PORTABLE_DIR:-${HOME}/backups}"
DRY_RUN="${EXPORT_PORTABLE_DRY_RUN:-0}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
STAGE="${TMPDIR:-/tmp}/bg-portable-${STAMP}-$$"
ARCHIVE_NAME="bg-brochure-portable-${STAMP}.tar.gz.gpg"
ARCHIVE_PATH="${OUT_DIR}/${ARCHIVE_NAME}"

cleanup() {
  if [[ -d "${STAGE}" ]]; then
    rm -rf "${STAGE}"
  fi
}
trap cleanup EXIT

log() { printf '%s\n' "$*" >&2; }
die() { log "ERROR: $*"; exit 1; }

need_cmd() {
  command -v "$1" >/dev/null 2>&1 || die "missing required command: $1"
}

need_cmd tar
need_cmd gzip
need_cmd rsync
need_cmd gpg
need_cmd date

mkdir -p "${OUT_DIR}" "${BACKUP_DIR}"
mkdir -p "${STAGE}"/{meta,db,data,openclaw,secrets}

# --- 1. Fresh DB dump -------------------------------------------------------
log "== fresh database dump =="
DUMP_OK=0
if [[ -x "${SCRIPT_DIR}/backup-db.sh" ]]; then
  if "${SCRIPT_DIR}/backup-db.sh" >&2; then
    DUMP_OK=1
  else
    log "  WARN: backup-db.sh failed; trying docker exec fallback"
  fi
fi

if [[ "${DUMP_OK}" -ne 1 ]]; then
  # Direct docker path (exact container name) so export still works when
  # DATABASE_URL password is stale relative to the running Postgres.
  CONTAINER="${BG_BROCHURE_DB_CONTAINER:-bg-brochure-db}"
  FALLBACK_OUT="${BACKUP_DIR}/bgbrochure-${STAMP}.sql.gz"
  mkdir -p "${BACKUP_DIR}"
  if docker exec "${CONTAINER}" pg_dump -U bgbrochure bgbrochure 2>/dev/null \
      | gzip -c > "${FALLBACK_OUT}"; then
    DUMP_OK=1
    log "  docker fallback dump: ${FALLBACK_OUT}"
  else
    rm -f "${FALLBACK_OUT}" 2>/dev/null || true
    die "could not create a fresh database dump"
  fi
fi

LATEST_DUMP="$(ls -1t "${BACKUP_DIR}"/bgbrochure-*.sql.gz 2>/dev/null | head -1 || true)"
[[ -n "${LATEST_DUMP}" && -f "${LATEST_DUMP}" ]] || die "no dump found under ${BACKUP_DIR}"
DUMP_BYTES="$(wc -c < "${LATEST_DUMP}" | tr -d ' ')"
[[ "${DUMP_BYTES}" -ge 1000 ]] || die "dump too small (${DUMP_BYTES} bytes): ${LATEST_DUMP}"
cp -a "${LATEST_DUMP}" "${STAGE}/db/"
log "  dump: ${LATEST_DUMP} (${DUMP_BYTES} bytes)"

# --- 2. Project data/ -------------------------------------------------------
log "== project data/ =="
if [[ -d "${PROJECT_ROOT}/data" ]]; then
  rsync -a \
    --exclude '.DS_Store' \
    --exclude '__pycache__/' \
    --exclude '*.pyc' \
    --exclude '.pytest_cache/' \
    "${PROJECT_ROOT}/data/" "${STAGE}/data/"
else
  log "  WARN: ${PROJECT_ROOT}/data missing — continuing without it"
fi

# --- 3. OpenClaw state (exclude reinstallable bulk) -------------------------
log "== openclaw state =="
[[ -d "${OPENCLAW_HOME}" ]] || die "OPENCLAW_HOME not found: ${OPENCLAW_HOME}"

# Checkpoint sqlite if possible (WAL-safe). Falls back to plain copy.
copy_sqlite_state() {
  local src_dir="${OPENCLAW_HOME}/state"
  local dst_dir="${STAGE}/openclaw/state"
  mkdir -p "${dst_dir}"
  if [[ ! -d "${src_dir}" ]]; then
    log "  WARN: no openclaw state/ dir"
    return 0
  fi
  local db="${src_dir}/openclaw.sqlite"
  if [[ -f "${db}" ]] && command -v sqlite3 >/dev/null 2>&1; then
    # Online backup into the stage (consistent snapshot even with WAL).
    if sqlite3 "${db}" ".backup ${dst_dir}/openclaw.sqlite" 2>/dev/null; then
      log "  state: sqlite3 .backup ok"
      return 0
    fi
    log "  WARN: sqlite3 .backup failed; copying files instead"
  fi
  # Include wal/shm so a hot copy still opens if we couldn't checkpoint.
  rsync -a \
    --include 'openclaw.sqlite' \
    --include 'openclaw.sqlite-wal' \
    --include 'openclaw.sqlite-shm' \
    --exclude '*' \
    "${src_dir}/" "${dst_dir}/" || true
}

# Config + env living at openclaw root
for f in openclaw.json bg-brochure.env openclaw.json.last-good; do
  if [[ -e "${OPENCLAW_HOME}/${f}" ]]; then
    cp -a "${OPENCLAW_HOME}/${f}" "${STAGE}/openclaw/"
  fi
done

# Directories that carry identity, memory, sessions, plugins
for d in identity state workspace agents extensions devices nodes \
         plugin-skills skill-workshop workspace-attestations sandboxes tui logs; do
  if [[ -d "${OPENCLAW_HOME}/${d}" ]]; then
    if [[ "${d}" == "state" ]]; then
      copy_sqlite_state
    else
      rsync -a \
        --exclude '.git/' \
        --exclude '__pycache__/' \
        "${OPENCLAW_HOME}/${d}/" "${STAGE}/openclaw/${d}/"
    fi
  fi
done
# Intentionally NOT copied: tools/ (~276MB reinstallable node cache), completions/

# --- 4. Project secrets -----------------------------------------------------
log "== secrets =="
if [[ -f "${PROJECT_ROOT}/.env" ]]; then
  cp -a "${PROJECT_ROOT}/.env" "${STAGE}/secrets/bg-brochure.env"
  chmod 600 "${STAGE}/secrets/bg-brochure.env"
else
  log "  WARN: ${PROJECT_ROOT}/.env missing"
fi
# Also keep a copy of openclaw bg-brochure.env under secrets for discoverability
if [[ -f "${OPENCLAW_HOME}/bg-brochure.env" ]]; then
  cp -a "${OPENCLAW_HOME}/bg-brochure.env" "${STAGE}/secrets/openclaw-bg-brochure.env"
  chmod 600 "${STAGE}/secrets/openclaw-bg-brochure.env"
fi

# --- 5. Manifest ------------------------------------------------------------
log "== manifest =="
GIT_SHA="unknown"
GIT_BRANCH="unknown"
GIT_DIRTY="unknown"
if command -v git >/dev/null 2>&1 && [[ -d "${PROJECT_ROOT}/.git" ]]; then
  GIT_SHA="$(git -C "${PROJECT_ROOT}" rev-parse HEAD 2>/dev/null || echo unknown)"
  GIT_BRANCH="$(git -C "${PROJECT_ROOT}" rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)"
  if git -C "${PROJECT_ROOT}" status --porcelain 2>/dev/null | grep -q .; then
    GIT_DIRTY="yes"
  else
    GIT_DIRTY="no"
  fi
fi

OPENCLAW_VER="unknown"
if [[ -f /usr/lib/node_modules/openclaw/package.json ]]; then
  OPENCLAW_VER="$(python3 -c "import json;print(json.load(open('/usr/lib/node_modules/openclaw/package.json')).get('version','unknown'))" 2>/dev/null || echo unknown)"
elif command -v openclaw >/dev/null 2>&1; then
  OPENCLAW_VER="$(openclaw --version 2>/dev/null | head -1 || echo unknown)"
fi

HOST_UNAME="$(uname -a 2>/dev/null || true)"
DATA_BYTES="$(du -sb "${STAGE}/data" 2>/dev/null | awk '{print $1}' || echo 0)"
OC_BYTES="$(du -sb "${STAGE}/openclaw" 2>/dev/null | awk '{print $1}' || echo 0)"
STAGE_BYTES="$(du -sb "${STAGE}" 2>/dev/null | awk '{print $1}' || echo 0)"

cat > "${STAGE}/meta/MANIFEST.txt" <<EOF
bg-brochure portable extract
============================
created_utc:     ${STAMP}
hostname:        $(hostname 2>/dev/null || echo unknown)
user:            $(whoami 2>/dev/null || echo unknown)
home:            ${HOME}
uname:           ${HOST_UNAME}

project_root:    ${PROJECT_ROOT}
git_branch:      ${GIT_BRANCH}
git_sha:         ${GIT_SHA}
git_dirty:       ${GIT_DIRTY}

openclaw_home:   ${OPENCLAW_HOME}
openclaw_version:${OPENCLAW_VER}

db_dump:         $(basename "${LATEST_DUMP}")
db_dump_bytes:   ${DUMP_BYTES}
data_bytes:      ${DATA_BYTES}
openclaw_bytes:  ${OC_BYTES}
stage_bytes:     ${STAGE_BYTES}

included:
  - db/                 fresh pg_dump (no-owner, no-acl)
  - data/               ${PROJECT_ROOT}/data
  - openclaw/           selected ~/.openclaw (no tools/, no completions/)
  - secrets/            project .env + openclaw bg-brochure.env
  - meta/MANIFEST.txt   this file

excluded_on_purpose:
  - bg-brochure/.venv (recreate with pip)
  - openclaw/tools (reinstallable host tooling cache)
  - openclaw/completions
  - docker named volumes (use db dump instead)
  - openclaw.json.bak* clobber backups

restore: see docs/PORTABLE-RESTORE.md in the bg-brochure repo
security: archive is gpg-symmetric (AES256). Store passphrase offline.
          Rotate Telegram bot token + gateway token after final migrate
          if the source VM may be reclaimed.
EOF

log "  stage size: $(du -sh "${STAGE}" | awk '{print $1}')"

# --- 6. Encrypt or dry-run --------------------------------------------------
if [[ "${DRY_RUN}" == "1" ]]; then
  # Keep stage for inspection by disabling cleanup of a marked dry-run path
  KEEP="${OUT_DIR}/bg-brochure-portable-${STAMP}.dry-run"
  rm -rf "${KEEP}"
  mkdir -p "$(dirname "${KEEP}")"
  # Move stage out from under trap cleanup
  mv "${STAGE}" "${KEEP}"
  STAGE=""  # prevent cleanup from removing KEEP
  log "== DRY RUN complete =="
  log "  staged at: ${KEEP}"
  log "  manifest:"
  sed 's/^/    /' "${KEEP}/meta/MANIFEST.txt"
  exit 0
fi

log "== encrypt archive =="
mkdir -p "${OUT_DIR}"
# Build tar from inside STAGE so archive paths are meta/, db/, data/, …
pushd "${STAGE}" >/dev/null

# Prefer pinentry/interactive when no passphrase provided.
# Passphrase must NOT share stdin with the tar pipe — use fd 3.
if [[ -n "${GPG_PASSPHRASE:-}" ]]; then
  tar -czf - meta db data openclaw secrets \
    | gpg --symmetric --cipher-algo AES256 --batch --yes \
        --pinentry-mode loopback --passphrase-fd 3 \
        -o "${ARCHIVE_PATH}" 3<<<"${GPG_PASSPHRASE}"
elif [[ -t 0 ]]; then
  # Interactive: gpg/pinentry prompts for passphrase
  tar -czf - meta db data openclaw secrets \
    | gpg --symmetric --cipher-algo AES256 -o "${ARCHIVE_PATH}"
else
  popd >/dev/null
  die "non-interactive shell: set GPG_PASSPHRASE or run from a TTY (or EXPORT_PORTABLE_DRY_RUN=1)"
fi

popd >/dev/null

[[ -f "${ARCHIVE_PATH}" ]] || die "archive not written: ${ARCHIVE_PATH}"
ARCH_BYTES="$(wc -c < "${ARCHIVE_PATH}" | tr -d ' ')"
[[ "${ARCH_BYTES}" -ge 1000 ]] || die "archive too small (${ARCH_BYTES} bytes)"

# Write a sibling plaintext note (no secrets) for inventory
cat > "${ARCHIVE_PATH%.tar.gz.gpg}.MANIFEST.txt" <<EOF
archive: ${ARCHIVE_PATH}
bytes:   ${ARCH_BYTES}
created: ${STAMP}
git_sha: ${GIT_SHA}
dump:    $(basename "${LATEST_DUMP}")
openclaw_version: ${OPENCLAW_VER}

Copy this .gpg OFF the trial VM. Passphrase is NOT stored here.
Restore: docs/PORTABLE-RESTORE.md
EOF

log "== done =="
log "  archive: ${ARCHIVE_PATH}"
log "  size:    $(du -h "${ARCHIVE_PATH}" | awk '{print $1}') (${ARCH_BYTES} bytes)"
log "  note:    ${ARCHIVE_PATH%.tar.gz.gpg}.MANIFEST.txt"
log ""
log "NEXT:"
log "  1. Store the gpg passphrase offline (password manager / paper)."
log "  2. Copy the .gpg off this VM, e.g.:"
log "       scp '${ARCHIVE_PATH}' you@laptop:~/backups/"
log "  3. Verify listing:"
log "       gpg -d '${ARCHIVE_PATH}' | tar -tzf - | head"
log "  4. On a new host follow docs/PORTABLE-RESTORE.md"
log ""
log "Do NOT leave the only copy of this archive on the trial disk."
