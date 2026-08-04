#!/usr/bin/env bash
# Verify a portable .tar.gz.gpg archive has required paths (decrypt listing only).
#
# Usage:
#   ./deploy/verify-portable.sh ~/backups/bg-brochure-portable-….tar.gz.gpg
#   GPG_PASSPHRASE='…' ./deploy/verify-portable.sh archive.gpg
set -euo pipefail

ARCHIVE="${1:-}"
[[ -n "${ARCHIVE}" && -f "${ARCHIVE}" ]] || {
  echo "Usage: $0 /path/to/bg-brochure-portable-….tar.gz.gpg" >&2
  exit 2
}

need() { command -v "$1" >/dev/null 2>&1 || { echo "missing: $1" >&2; exit 1; }; }
need gpg
need tar

list_archive() {
  if [[ -n "${GPG_PASSPHRASE:-}" ]]; then
    gpg --batch --yes --pinentry-mode loopback --passphrase-fd 3 \
      -d "${ARCHIVE}" 3<<<"${GPG_PASSPHRASE}" | tar -tzf -
  elif [[ -t 0 ]]; then
    gpg -d "${ARCHIVE}" | tar -tzf -
  else
    echo "non-interactive: set GPG_PASSPHRASE" >&2
    exit 1
  fi
}

LIST_FILE="$(mktemp)"
trap 'rm -f "${LIST_FILE}"' EXIT

echo "== listing ${ARCHIVE} ==" >&2
# gpg status on stderr; file list on stdout only
list_archive >"${LIST_FILE}"
head -40 "${LIST_FILE}" || true
TOTAL="$(wc -l < "${LIST_FILE}" | tr -d ' ')"
echo "… (${TOTAL} entries)" >&2

REQUIRED=(
  "meta/MANIFEST.txt"
  "openclaw/openclaw.json"
  "openclaw/state/openclaw.sqlite"
  "secrets/bg-brochure.env"
)

missing=0
for path in "${REQUIRED[@]}"; do
  if grep -Fqx "${path}" "${LIST_FILE}" || grep -Fq "${path}" "${LIST_FILE}"; then
    echo "OK  ${path}"
  else
    echo "MISSING  ${path}" >&2
    missing=1
  fi
done

if grep -Eq '(^|/)db/bgbrochure-.*\.sql\.gz$' "${LIST_FILE}"; then
  echo "OK  db/bgbrochure-*.sql.gz"
else
  echo "MISSING  db/bgbrochure-*.sql.gz" >&2
  missing=1
fi

if grep -Eq '(^|/)data/' "${LIST_FILE}"; then
  echo "OK  data/"
else
  echo "WARN  no data/ entries" >&2
fi

if [[ "${missing}" -ne 0 ]]; then
  echo "VERIFY FAILED" >&2
  exit 1
fi
echo "VERIFY OK"
