"""Release-time offer quality gates (block junk from ranking)."""

from __future__ import annotations

import os
import re

from bg_brochure.models.offers import ProductOffer

# Soft floor for brochure/OCR rows at rank time
DEFAULT_BROCHURE_MIN_CONFIDENCE = 0.48

_JUNK_TITLE = re.compile(
    r"(?ix)^("
    r"акция.*"
    r"|цена(\s+за\b.*)?"
    r"|по-евтино"
    r"|.*lidl\s+plus.*"
    r"|оп\s*цена.*"
    r"|пазарувай\s+за.*"
    r"|заслужава\s+си.*"
    r"|различни\s+видове.*"
    r"|фиксиран\s+валут.*"
    r"|понеделник.*"
    r"|KW\d+.*"
    r"|LFT-.*"
    r")$"
)


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def is_rankable_product_title(name: str) -> bool:
    """True when a catalog title looks like a real product, not flyer chrome."""
    text = (name or "").strip()
    if len(text) < 5:
        return False
    if _JUNK_TITLE.match(text):
        return False
    if re.search(r"KW\d+|LFT-|S\d+-BG|_R-\d{3,}", text, re.I):
        return False
    low = text.casefold()
    # Dimensions / pure marketing chrome from OCR
    if re.search(r"\bразмери?\b|размер\s*:|^\d+/\d+/\d+\s*cm", low):
        return False
    if re.search(r"innovation|onesies|lumen\s+серия|фикс|валут", low):
        return False
    letters = re.findall(r"[A-Za-zА-Яа-яЁёІі]{3,}", text)
    if len(letters) < 1:
        return False
    # Mostly digits/punctuation (OCR noise)
    alpha = len(re.findall(r"[A-Za-zА-Яа-яЁёІі]", text))
    digit = sum(c.isdigit() for c in text)
    if alpha < 4:
        return False
    if digit / max(len(text), 1) > 0.45:
        return False
    # Too many non-alnum garbage chars from OCR
    garbage = len(re.findall(r"[^A-Za-zА-Яа-яЁёІі0-9\s\-\.%/\"]", text))
    if garbage >= 4:
        return False
    return True


def offer_passes_quality_gate(offer: ProductOffer) -> bool:
    """Filter low-confidence brochure noise before ranking."""
    if not is_rankable_product_title(offer.product_name):
        return False
    source = (offer.source or "").casefold()
    conf = float(offer.confidence or 0.0)
    min_broch = _env_float(
        "BG_BROCHURE_MIN_BROCHURE_CONFIDENCE", DEFAULT_BROCHURE_MIN_CONFIDENCE
    )
    if "brochure_pdf" in source or "brochure_pdf_ocr" in source:
        if conf < min_broch:
            return False
    if "junk_cleanup" in source:
        return False
    return True


def filter_rankable_offers(offers: list[ProductOffer]) -> list[ProductOffer]:
    """Drop offers that fail the release quality gate."""
    return [o for o in offers if offer_passes_quality_gate(o)]
