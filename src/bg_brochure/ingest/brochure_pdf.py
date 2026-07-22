"""Extract promo offers from weekly PDF brochures → inbox-shaped JSON.

Designed for free-tier VM: text extraction via pypdf (no GPU).
Scanned/image-only PDFs will extract poorly until OCR is added later.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from bg_brochure.config import PROJECT_ROOT

_SOFIA = ZoneInfo("Europe/Sofia")

BROCHURES_ROOT = PROJECT_ROOT / "data" / "brochures"
RAW_DIR = BROCHURES_ROOT / "raw"
EXTRACTED_DIR = BROCHURES_ROOT / "extracted"
PROCESSED_DIR = BROCHURES_ROOT / "processed"

# Folder name → canonical seller label
CHAIN_FOLDER_MAP: dict[str, str] = {
    "lidl": "Lidl",
    "kaufland": "Kaufland",
    "billa": "Billa",
    "fantastico": "Fantastico",
    "t-market": "T-Market",
    "tmarket": "T-Market",
    "hit": "HIT",
    "cba": "CBA",
    "technopolis": "Technopolis",
    "technomarket": "Technomarket",
    "zora": "Zora",
    "maxxmart": "Maxxmart",
    "temax": "TeMax",
    "jysk": "JYSK",
    "praktiker": "Praktiker",
    "ikea": "IKEA",
    "como": "COMO",
}

_PRICE_TOKEN = re.compile(
    r"(?<![\d.,])"
    r"(\d{1,5}(?:[.,]\d{2})|\d{1,5}[.,]\d{1,2})"
    r"(?:\s*(?:лв\.?|bgn|€|eur|лева))?",
    re.IGNORECASE,
)
_LINE_NOISE = re.compile(
    r"^(page|стр\.?|www\.|http|tel|телефон|адрес|валидн|promo|промо\s*код|"
    r"акция|цена\s+за|по-евтино|lidl\s+plus|оп\s*цена|фантастичн|"
    r"упон|супер\s*цена|само\s*днес|виж\s+още)\b",
    re.I,
)
_PRODUCTISH = re.compile(r"[A-Za-zА-Яа-яЁёІі]{3,}")
# Reject unit-only / promo-chrome "product" titles after pairing
_JUNK_PRODUCT = re.compile(
    r"(?ix)^("
    r"акция(\s*-\d+%?)?"
    r"|цена(\s+за\b.*)?"
    r"|по-евтино"
    r"|с?\s*lidl\s+plus"
    r"|оп\s*цена\d*"
    r"|в\s+гр\.\s*.*"
    r"|гр\.\s*.*"
    r"|\d+\s*(g|ml|kg|л|бр\.?)\s*/?\s*опаковка"
    r"|\d+\s*x\s*\d+\s*(g|ml|kg).*"
    r"|\d+\s*бр\.?\s*/?\s*опаковка"
    r"|l/опаковка"
    r"|%?\s*(алк|масленост)\.?"
    r"|упон|фантастични"
    r"|page\s*\d*|страница\s*\d*"
    r")$"
)


@dataclass
class PdfOfferHit:
    product_name: str
    price_bgn: float
    list_price_bgn: float | None = None
    page: int = 0
    confidence: float = 0.55


@dataclass
class BrochureExtractResult:
    pdf_path: str
    chain: str
    seller_name: str
    offers: list[dict[str, Any]] = field(default_factory=list)
    document: dict[str, Any] = field(default_factory=dict)
    pages: int = 0
    text_chars: int = 0
    extracted_path: str | None = None
    errors: list[str] = field(default_factory=list)
    note: str = ""
    ingested: bool = False
    upserted: int = 0
    moved_to_processed: bool = False


def resolve_seller_from_path(pdf_path: Path, chain_override: str | None = None) -> str:
    """Seller name from --chain or parent folder under raw/."""
    if chain_override:
        key = chain_override.strip().casefold()
        return CHAIN_FOLDER_MAP.get(key, chain_override.strip().title())
    parent = pdf_path.parent.name.casefold()
    if parent in CHAIN_FOLDER_MAP:
        return CHAIN_FOLDER_MAP[parent]
    for part in pdf_path.parts:
        key = part.casefold()
        if key in CHAIN_FOLDER_MAP:
            return CHAIN_FOLDER_MAP[key]
    return parent.replace("_", " ").title() or "Unknown"


def extract_text_from_pdf(pdf_path: Path) -> tuple[list[str], list[str]]:
    """Return (page_texts, errors). Uses pypdf."""
    errors: list[str] = []
    pages: list[str] = []
    try:
        from pypdf import PdfReader
    except ImportError:
        errors.append(
            "pypdf is not installed. Run: pip install 'pypdf>=4.0' "
            "or reinstall the package."
        )
        return [], errors
    try:
        reader = PdfReader(str(pdf_path))
    except Exception as exc:
        errors.append(f"open pdf: {exc}")
        return [], errors
    for index, page in enumerate(reader.pages):
        try:
            text = page.extract_text() or ""
        except Exception as exc:
            errors.append(f"page {index + 1}: {exc}")
            text = ""
        pages.append(text)
    return pages, errors


def _ocr_env_int(name: str, default: int) -> int:
    import os

    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def extract_text_via_ocr(
    pdf_path: Path,
    *,
    max_pages: int | None = None,
    dpi: int | None = None,
    lang: str = "bul+eng",
) -> tuple[list[str], list[str]]:
    """Render PDF pages and OCR with tesseract (for image-only flyers).

    Heavy: keep dpi low (default 130) and cap pages via env
    BG_BROCHURE_OCR_MAX_PAGES (default 25) / BG_BROCHURE_OCR_DPI.
    """
    errors: list[str] = []
    pages_out: list[str] = []
    max_pages = max_pages if max_pages is not None else _ocr_env_int(
        "BG_BROCHURE_OCR_MAX_PAGES", 25
    )
    dpi = dpi if dpi is not None else _ocr_env_int("BG_BROCHURE_OCR_DPI", 130)
    try:
        import fitz  # pymupdf
    except ImportError:
        errors.append("pymupdf not installed (pip install pymupdf)")
        return [], errors
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        errors.append("pytesseract/Pillow not installed")
        return [], errors

    try:
        doc = fitz.open(str(pdf_path))
    except Exception as exc:
        errors.append(f"ocr open: {exc}")
        return [], errors

    zoom = dpi / 72.0
    matrix = fitz.Matrix(zoom, zoom)
    limit = min(len(doc), max(1, max_pages))
    for index in range(limit):
        try:
            page = doc.load_page(index)
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            # Shrink huge pages to keep RAM/time down
            max_side = 2000
            if max(img.size) > max_side:
                img.thumbnail((max_side, max_side))
            text = pytesseract.image_to_string(img, lang=lang) or ""
            pages_out.append(text)
        except Exception as exc:
            errors.append(f"ocr page {index + 1}: {exc}")
            pages_out.append("")
    doc.close()
    return pages_out, errors


def _parse_price_token(raw: str) -> float | None:
    try:
        value = float(raw.replace(",", "."))
    except ValueError:
        return None
    if value < 0.15 or value > 25_000:
        return None
    if 1990 <= value <= 2035 and value == int(value):
        return None
    return value


def _clean_product_line(line: str) -> str:
    text = " ".join(line.split())
    text = _PRICE_TOKEN.sub(" ", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" -–—:|")
    return text


def _looks_like_product_title(product: str) -> bool:
    """Reject flyer chrome / unit lines masquerading as products."""
    if len(product) < 5 or not _PRODUCTISH.search(product):
        return False
    if _JUNK_PRODUCT.match(product) or _JUNK_PRODUCT.match(product.casefold()):
        return False
    # Internal layout codes from Kaufland/Lidl digital PDFs
    if re.search(r"KW\d+|LFT-|S\d+-BG|_R-\d{3,}", product, re.I):
        return False
    if re.search(r"понеделник|заслужава\s+си|различни\s+видове", product, re.I):
        return False
    if re.search(r"card\s*-?\s*\d+%|гаранци", product, re.I):
        return False
    letters = re.findall(r"[A-Za-zА-Яа-яЁёІі]{3,}", product)
    if len(letters) < 1:
        return False
    return True


def parse_offers_from_page_text(
    page_text: str,
    *,
    page_number: int,
) -> list[PdfOfferHit]:
    """Heuristic: product line near price token(s)."""
    hits: list[PdfOfferHit] = []
    if not page_text or not page_text.strip():
        return hits

    lines = [ln.strip() for ln in page_text.splitlines() if ln.strip()]
    for index, line in enumerate(lines):
        if _LINE_NOISE.match(line):
            continue
        prices_in_line = list(_PRICE_TOKEN.finditer(line))
        if not prices_in_line:
            continue
        parsed_prices = [
            p
            for p in (_parse_price_token(m.group(1)) for m in prices_in_line)
            if p is not None
        ]
        if not parsed_prices:
            continue

        product = _clean_product_line(line)
        if not _looks_like_product_title(product):
            for back in range(1, 4):
                if index - back < 0:
                    break
                prev = lines[index - back]
                if _LINE_NOISE.match(prev) or _PRICE_TOKEN.search(prev):
                    continue
                candidate = _clean_product_line(prev)
                if _looks_like_product_title(candidate):
                    product = candidate
                    break
        if not _looks_like_product_title(product):
            continue

        price = min(parsed_prices)
        list_price = max(parsed_prices) if len(parsed_prices) >= 2 else None
        if list_price is not None and list_price <= price + 0.009:
            list_price = None

        conf = 0.5
        if len(parsed_prices) >= 2:
            conf = 0.62
        if len(product) >= 12:
            conf += 0.05
        hits.append(
            PdfOfferHit(
                product_name=product[:180],
                price_bgn=price,
                list_price_bgn=list_price,
                page=page_number,
                confidence=min(conf, 0.75),
            )
        )
    return hits


def dedupe_hits(hits: list[PdfOfferHit]) -> list[PdfOfferHit]:
    """Keep first hit per (name, price) pair."""
    seen: set[tuple[str, float]] = set()
    out: list[PdfOfferHit] = []
    for hit in hits:
        key = (hit.product_name.casefold(), round(hit.price_bgn, 2))
        if key in seen:
            continue
        seen.add(key)
        out.append(hit)
    return out


def default_valid_until(days: int = 14) -> str:
    end = datetime.now(_SOFIA) + timedelta(days=days)
    end = end.replace(hour=23, minute=59, second=59, microsecond=0)
    return end.isoformat()


def hits_to_inbox_document(
    hits: list[PdfOfferHit],
    *,
    seller_name: str,
    pdf_path: Path,
    valid_until: str | None = None,
    pages: int = 0,
    text_chars: int = 0,
    note: str = "",
) -> dict[str, Any]:
    """Inbox-compatible JSON for upsert."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    digest = hashlib.sha1(str(pdf_path).encode("utf-8")).hexdigest()[:10]
    until = valid_until or default_valid_until()
    offers: list[dict[str, Any]] = []
    baselines: list[dict[str, Any]] = []
    for index, hit in enumerate(hits):
        external_id = f"brochure_pdf:{digest}:{index}"
        offers.append(
            {
                "external_id": external_id,
                "product_name": hit.product_name,
                "price_bgn": hit.price_bgn,
                "list_price_bgn": hit.list_price_bgn,
                "unit_metric": "1 pcs",
                "valid_until": until,
                "source": "brochure_pdf",
                "confidence": hit.confidence,
                "seller_name": seller_name,
                "_page": hit.page,
            }
        )
        if hit.list_price_bgn is not None:
            baselines.append(
                {
                    "product_name": hit.product_name,
                    "price_bgn": hit.list_price_bgn,
                    "unit_metric": "1 pcs",
                    "source": "brochure_pdf_list",
                    "confidence": max(0.4, hit.confidence - 0.1),
                }
            )
    return {
        "meta": {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": "brochure_pdf",
            "pdf": str(pdf_path),
            "seller_name": seller_name,
            "pages": pages,
            "text_chars": text_chars,
            "offer_count": len(offers),
            "note": note
            or (
                "Text extraction heuristics — review before trusting. "
                "Scanned PDFs need OCR (future)."
            ),
            "stamp": stamp,
        },
        "offers": offers,
        "baselines": baselines,
    }


def extract_pdf_brochure(
    pdf_path: Path,
    *,
    chain: str | None = None,
    valid_until: str | None = None,
    use_ocr: bool = True,
    ocr_if_text_below: int = 80,
) -> BrochureExtractResult:
    """Extract one PDF into offer hits + inbox document.

    Tries native text first; if thin and use_ocr=True, falls back to tesseract.
    """
    path = pdf_path.expanduser().resolve()
    seller = resolve_seller_from_path(path, chain)
    result = BrochureExtractResult(
        pdf_path=str(path),
        chain=path.parent.name,
        seller_name=seller,
    )
    if not path.is_file():
        result.errors.append(f"not a file: {path}")
        return result
    if path.suffix.casefold() != ".pdf":
        result.errors.append("not a .pdf file")
        return result

    pages, errors = extract_text_from_pdf(path)
    result.errors.extend(errors)
    text_chars = sum(len(p) for p in pages)
    used_ocr = False

    if use_ocr and text_chars < ocr_if_text_below:
        ocr_pages, ocr_errors = extract_text_via_ocr(path)
        result.errors.extend(ocr_errors)
        if ocr_pages and sum(len(p) for p in ocr_pages) > text_chars:
            pages = ocr_pages
            text_chars = sum(len(p) for p in pages)
            used_ocr = True

    result.pages = len(pages)
    result.text_chars = text_chars

    hits: list[PdfOfferHit] = []
    for page_index, text in enumerate(pages, start=1):
        hits.extend(parse_offers_from_page_text(text, page_number=page_index))
    hits = dedupe_hits(hits)
    # OCR hits get slightly lower confidence
    if used_ocr:
        hits = [
            PdfOfferHit(
                product_name=h.product_name,
                price_bgn=h.price_bgn,
                list_price_bgn=h.list_price_bgn,
                page=h.page,
                confidence=min(h.confidence, 0.58),
            )
            for h in hits
        ]

    if result.text_chars < 40 and not hits:
        result.note = (
            "Little or no extractable text — OCR also failed or is disabled. "
            "Install tesseract-ocr[-bul] or use admin paste (цени:)."
        )
    elif not hits:
        result.note = (
            f"Text found ({'OCR' if used_ocr else 'native'}) but no "
            "product/price pairs matched heuristics."
        )
    else:
        mode = "OCR" if used_ocr else "text"
        result.note = (
            f"parsed {len(hits)} candidate offers from {result.pages} pages ({mode})"
        )

    document = hits_to_inbox_document(
        hits,
        seller_name=seller,
        pdf_path=path,
        valid_until=valid_until,
        pages=result.pages,
        text_chars=result.text_chars,
        note=result.note,
    )
    # Tag OCR source for ops
    if used_ocr:
        document["meta"]["ocr"] = True
        for offer in document["offers"]:
            offer["source"] = "brochure_pdf_ocr"
            offer["confidence"] = min(float(offer.get("confidence") or 0.5), 0.58)
    result.offers = list(document["offers"])
    result.document = document
    return result


def write_extracted_json(
    result: BrochureExtractResult,
    *,
    extracted_dir: Path | None = None,
) -> Path:
    """Write extracted inbox JSON under data/brochures/extracted/."""
    directory = extracted_dir or EXTRACTED_DIR
    directory.mkdir(parents=True, exist_ok=True)
    pdf_name = Path(result.pdf_path).stem
    seller_slug = re.sub(r"[^a-z0-9]+", "-", result.seller_name.casefold()).strip("-")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = directory / f"{seller_slug}-{pdf_name}-{stamp}.json"
    out.write_text(
        json.dumps(result.document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    result.extracted_path = str(out)
    return out


def move_pdf_to_processed(
    pdf_path: Path,
    *,
    processed_dir: Path | None = None,
) -> Path:
    """Move processed PDF under data/brochures/processed/ (preserve chain subdir)."""
    path = pdf_path.expanduser().resolve()
    root = processed_dir or PROCESSED_DIR
    # Keep chain folder if under raw/
    chain = path.parent.name
    dest_dir = root / chain
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / path.name
    if dest.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        dest = dest_dir / f"{path.stem}-{stamp}{path.suffix}"
    shutil.move(str(path), str(dest))
    return dest


def discover_raw_pdfs(raw_dir: Path | None = None) -> list[Path]:
    """All PDFs under data/brochures/raw/**."""
    root = raw_dir or RAW_DIR
    if not root.is_dir():
        return []
    return sorted(root.rglob("*.pdf"))


def process_brochure_pdf(
    pdf_path: Path,
    *,
    chain: str | None = None,
    valid_until: str | None = None,
    ingest: bool = False,
    embed: bool = True,
    move_processed: bool = True,
    min_offers_to_ingest: int = 1,
    use_ocr: bool = True,
) -> BrochureExtractResult:
    """Extract one PDF, write JSON, optionally ingest + move."""
    result = extract_pdf_brochure(
        pdf_path, chain=chain, valid_until=valid_until, use_ocr=use_ocr
    )
    if result.document:
        write_extracted_json(result)

    if (
        ingest
        and result.extracted_path
        and len(result.offers) >= min_offers_to_ingest
    ):
        from bg_brochure.db.connection import connection_context
        from bg_brochure.db.migrate import apply_all_migrations
        from bg_brochure.ingest.pipeline import run_inbox_ingest

        with connection_context() as connection:
            apply_all_migrations(connection)
            run = run_inbox_ingest(
                connection=connection,
                json_path=Path(result.extracted_path),
                run_embed=embed,
            )
            result.upserted = run.upserted
            result.ingested = run.upserted > 0
            if run.errors:
                result.errors.extend(run.errors[:5])

    # Move after extract so we do not reprocess the same PDF forever.
    # Extracted JSON always remains under data/brochures/extracted/.
    if move_processed and result.extracted_path:
        try:
            move_pdf_to_processed(Path(result.pdf_path))
            result.moved_to_processed = True
        except OSError as exc:
            result.errors.append(f"move processed: {exc}")

    return result


def process_all_raw_brochures(
    *,
    raw_dir: Path | None = None,
    chain: str | None = None,
    ingest: bool = False,
    embed: bool = True,
    move_processed: bool = True,
    use_ocr: bool = True,
) -> list[BrochureExtractResult]:
    """Batch process every PDF under raw/."""
    results: list[BrochureExtractResult] = []
    for pdf in discover_raw_pdfs(raw_dir):
        results.append(
            process_brochure_pdf(
                pdf,
                chain=chain,
                ingest=ingest,
                embed=embed,
                move_processed=move_processed,
                use_ocr=use_ocr,
            )
        )
    return results


def discover_processed_pdfs(processed_dir: Path | None = None) -> list[Path]:
    """PDFs already archived under processed/ (for OCR reprocess)."""
    root = processed_dir or PROCESSED_DIR
    if not root.is_dir():
        return []
    return sorted(root.rglob("*.pdf"))


def process_all_processed_brochures(
    *,
    processed_dir: Path | None = None,
    chain: str | None = None,
    ingest: bool = True,
    embed: bool = True,
    use_ocr: bool = True,
) -> list[BrochureExtractResult]:
    """Re-extract archived PDFs (typically with OCR); do not re-move files."""
    results: list[BrochureExtractResult] = []
    for pdf in discover_processed_pdfs(processed_dir):
        # Only reprocess chains that usually need OCR if chain filter unset
        results.append(
            process_brochure_pdf(
                pdf,
                chain=chain,
                ingest=ingest,
                embed=embed,
                move_processed=False,
                use_ocr=use_ocr,
            )
        )
    return results
