# Brochure PDFs → catalog

Drop weekly **PDF flyers** here. A batch job extracts product/price lines into
the same inbox JSON shape used by the rest of the system, then UPSERTs into Postgres.

```
data/brochures/
  raw/{chain}/*.pdf     ← you put files here (or automation later)
  extracted/            ← JSON packs produced by the extractor
  processed/            ← PDFs moved here after a successful run
```

## Chain folder names (seller_name)

| Folder | Seller in DB |
|--------|----------------|
| `lidl` | Lidl |
| `kaufland` | Kaufland |
| `billa` | Billa |
| `fantastico` | Fantastico |
| `t-market` / `tmarket` | T-Market |
| `technopolis` | Technopolis |
| `technomarket` | Technomarket |
| `zora` | Zora |
| `maxxmart` | Maxxmart |
| `temax` | TeMax |
| … | Title-case of folder name |

Example:

```text
data/brochures/raw/lidl/2026-W30-lidl-sofia.pdf
data/brochures/raw/technopolis/2026-07-technopolis.pdf
```

## Run

```bash
# Extract all new PDFs under raw/ → extracted/ + optional ingest
bg-brochure-brochures --ingest --embed --format text

# One file
bg-brochure-brochures --pdf data/brochures/raw/lidl/flyer.pdf --chain Lidl --ingest

# Extract only (review JSON before load)
bg-brochure-brochures --no-ingest --format json --pretty
```

Or:

```bash
~/bg-brochure/deploy/run-brochure-pdfs.sh
```

Weekly catalog-boost can also drain brochures when `BG_BROCHURE_BROCHURE_PDFS=1`.

## What extraction does (honest)

1. Pulls **text** from each PDF page (`pypdf`).
2. Finds Bulgarian/EU-style **prices** (`2,99`, `2.99 лв`, `€`).
3. Pairs them with nearby **product-like** lines.
4. Writes inbox-compatible JSON (`source: brochure_pdf`).
5. Optional: same ingest path as admin paste / fixtures.

**Image-only / scanned flyers** often yield little text → few or zero offers.
Then you need OCR on the PC (future) or fill via `цени:` / drafts.

Always review `data/brochures/extracted/*.json` if numbers look wrong.

## Automated PDF download (daily, direct-link chains only)

`deploy/run-broshura-ingest.sh` now also runs `bg-brochure-download-brochures`
before the extract/ingest step, checking each chain's flyer landing page over
plain HTTP (no browser) and downloading a new PDF into `raw/{chain}/` when
found (dedup'd by SHA-256 in `data/raw/brochure-download-state.json`).

Current coverage lives in `BROCHURE_DOWNLOAD_SOURCES` in
`src/bg_brochure/constants.py` — check it for the up-to-date per-chain status.
As of this writing only **TeMax** exposes a static PDF link; Lidl/Kaufland
(JS flipbook SPA), Billa (client-rendered), T-Market/Zora (bot-protected),
and Technomarket/Technopolis (async on-demand PDF generation) are disabled
there with a `note` explaining why, and still rely on manual drop / OCR below.

## Future (not built yet — your next design topics)

| Topic | Direction |
|-------|-----------|
| Member-card prices | Store `price_member_bgn` (or dual offers) + answer note “с карта”; rank can prefer public or show both |
| Better baselines (other stores) | Keep using flyer list prices when present; later eBag/Wolt/API or non-promo scrapes into `baseline_prices` |
| OCR for scans | PC vision / Docling → same extracted JSON schema, then ingest |

The shop/rank path does **not** need to change when those land — only the extract/ingest fields grow.

## Git

PDFs and extracted packs are **gitignored** (large/binary). Only this README is tracked.


## OCR (image flyers)

Requires: `tesseract-ocr`, `tesseract-ocr-bul`, Python `pymupdf` + `pytesseract` + `Pillow`.

```bash
# Re-OCR archived PDFs (first N pages — tune env)
export BG_BROCHURE_OCR_MAX_PAGES=20
export BG_BROCHURE_OCR_DPI=120
~/bg-brochure/deploy/run-ocr-processed.sh
```

OCR rows use `source=brochure_pdf_ocr` and lower confidence; ranking quality gates drop junk titles.
