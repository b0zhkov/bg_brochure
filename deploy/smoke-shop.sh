#!/usr/bin/env bash
# End-to-end free smoke: status → single product → multi list confirm → rank.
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

MEMORY_ROOT="${TMPDIR:-/tmp}/grocery-smoke-memory"
USER_MD="${TMPDIR:-/tmp}/grocery-smoke-user.md"
rm -rf "${MEMORY_ROOT}"
mkdir -p "${MEMORY_ROOT}"
printf '%s\n' '# smoke' '- **Default city:** _(none — use profile)_' > "${USER_MD}"

SMOKE_USER="smoke-user"
SMOKE_TECH="smoke-tech"

echo "== status =="
bg-brochure-status --format text

echo "== single product (grocery) =="
bg-brochure-shop \
  --user-id "${SMOKE_USER}" \
  --memory-root "${MEMORY_ROOT}" \
  --message "най-евтиното мляко" \
  --city Plovdiv \
  --user-md "${USER_MD}" \
  --no-rate-limit \
  --format text

echo "== tech typo (should normalize + rank) =="
bg-brochure-shop \
  --user-id "${SMOKE_TECH}" \
  --memory-root "${MEMORY_ROOT}" \
  --message "най-евтния телевизор" \
  --city Sofia \
  --user-md "${USER_MD}" \
  --no-rate-limit \
  --format text

echo "== tech filters (budget + min size) =="
bg-brochure-shop \
  --user-id "${SMOKE_TECH}" \
  --memory-root "${MEMORY_ROOT}" \
  --message "телевизор над 43 до 900" \
  --city Sofia \
  --user-md "${USER_MD}" \
  --no-rate-limit \
  --format text

echo "== multi list (confirm stage) =="
bg-brochure-shop \
  --user-id "${SMOKE_USER}" \
  --memory-root "${MEMORY_ROOT}" \
  --message "2 л мляко, 10 яйца, 1 кг ориз" \
  --city Plovdiv \
  --user-md "${USER_MD}" \
  --no-rate-limit \
  --format text

echo "== confirm rank =="
bg-brochure-shop \
  --user-id "${SMOKE_USER}" \
  --memory-root "${MEMORY_ROOT}" \
  --callback grocery:confirm \
  --city Plovdiv \
  --user-md "${USER_MD}" \
  --lat 42.1354 \
  --lon 24.7453 \
  --no-rate-limit \
  --format text

echo "== add item flow =="
bg-brochure-shop \
  --user-id "${SMOKE_USER}" \
  --memory-root "${MEMORY_ROOT}" \
  --callback grocery:add \
  --user-md "${USER_MD}" \
  --no-rate-limit \
  --format text
bg-brochure-shop \
  --user-id "${SMOKE_USER}" \
  --memory-root "${MEMORY_ROOT}" \
  --message "1 кг брашно" \
  --user-md "${USER_MD}" \
  --no-rate-limit \
  --format text

echo "== multi-user isolation (second peer must not see first list) =="
bg-brochure-shop \
  --user-id "smoke-other" \
  --memory-root "${MEMORY_ROOT}" \
  --message "ориз" \
  --city Varna \
  --user-md "${USER_MD}" \
  --no-rate-limit \
  --format json | python3 -c "
import json,sys
p=json.load(sys.stdin)
names=' '.join(i.get('name','') for i in p.get('shopping_list') or [])
assert 'ориз' in names, names
assert 'яйца' not in names, names
print('isolation ok', p.get('user_id'), names)
"

echo "Smoke shop OK."
