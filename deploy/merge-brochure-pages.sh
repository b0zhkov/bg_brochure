#!/usr/bin/env bash
# Merge page-by-page PDF downloads into one flyer (e.g. T-Market).
#
# Usage:
#   ~/bg-brochure/deploy/merge-brochure-pages.sh data/brochures/raw/t-market/pages
#   # writes: data/brochures/raw/t-market/t-market-merged-YYYYMMDD.pdf
#
# Or:
#   merge-brochure-pages.sh /path/to/pages-dir /path/to/output.pdf
set -euo pipefail

SOURCE_DIR="${1:-}"
if [[ -z "${SOURCE_DIR}" || ! -d "${SOURCE_DIR}" ]]; then
  echo "Usage: $0 <folder-with-page-pdfs> [output.pdf]" >&2
  exit 1
fi

PROJECT_ROOT="${BG_BROCHURE_ROOT:-${HOME}/bg-brochure}"
export PATH="${HOME}/.local/bin:${PROJECT_ROOT}/.venv/bin:${PATH}"

STAMP="$(date -u +%Y%m%d)"
PARENT="$(basename "$(dirname "${SOURCE_DIR}")")"
DEFAULT_OUT="$(dirname "${SOURCE_DIR}")/${PARENT}-merged-${STAMP}.pdf"
OUT="${2:-${DEFAULT_OUT}}"

python3 - <<PY
from pathlib import Path
from pypdf import PdfReader, PdfWriter

src = Path("${SOURCE_DIR}").expanduser().resolve()
out = Path("${OUT}").expanduser().resolve()
files = sorted(
    list(src.glob("*.pdf")) + list(src.glob("*.PDF")),
    key=lambda p: p.name.lower(),
)
if not files:
    raise SystemExit(f"No PDFs in {src}")

writer = PdfWriter()
for f in files:
    reader = PdfReader(str(f))
    for page in reader.pages:
        writer.add_page(page)
out.parent.mkdir(parents=True, exist_ok=True)
with out.open("wb") as fh:
    writer.write(fh)
print(f"merged {len(files)} files → {out} ({out.stat().st_size} bytes)")
PY
