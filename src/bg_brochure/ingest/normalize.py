"""Normalize prices, units, and validity timestamps for ingest."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from bg_brochure.constants import MONEY_DECIMAL_PLACES, OFFICIAL_EUR_TO_BGN

_SOFIA_TZ = ZoneInfo("Europe/Sofia")

# Dual "0,45 € / 0,88 лв" — second group is BGN (preferred)
_DUAL_EUR_BGN_PATTERN = re.compile(
    r"(\d+(?:[.,]\d{1,2})?)\s*€\s*/\s*(\d+(?:[.,]\d{1,2})?)\s*(?:лв\.?|BGN)\b",
    re.IGNORECASE,
)
# Standalone "0,88 лв" or "0.88 лв"
_BGN_PRICE_PATTERN = re.compile(
    r"(\d+(?:[.,]\d{1,2})?)\s*(?:лв\.?|BGN)\b",
    re.IGNORECASE,
)
# "вместо 0,71 €" / "instead of 1.99 лв" — pre-discount list price
_INSTEAD_OF_EUR_PATTERN = re.compile(
    r"(?:вместо|instead\s+of|редовна\s+цена|was)\s*[:=]?\s*"
    r"(\d+(?:[.,]\d{1,2})?)\s*€",
    re.IGNORECASE,
)
_INSTEAD_OF_BGN_PATTERN = re.compile(
    r"(?:вместо|instead\s+of|редовна\s+цена|was)\s*[:=]?\s*"
    r"(\d+(?:[.,]\d{1,2})?)\s*(?:лв\.?|BGN)\b",
    re.IGNORECASE,
)

# Trailing pack hints in product names (mass/volume first, then piece packs)
_UNIT_HINT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*л\b", re.I), "l"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*ml\b", re.I), "ml"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*мл\b", re.I), "ml"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*kg\b", re.I), "kg"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*кг\b", re.I), "kg"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*g\b", re.I), "g"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*г\b", re.I), "g"),
    # Piece packs: «10 бр», «pack of 6», «x10», «10 яйца» style counts
    (re.compile(r"pack(?:age)?s?\s+of\s+(\d+)", re.I), "pcs_pack"),
    (re.compile(r"(\d+)\s*(?:бр\.?|pcs|pieces?)\b", re.I), "pcs_pack"),
    (re.compile(r"\bx\s*(\d+)\b", re.I), "pcs_pack"),
)


def parse_bgn_from_text(text: str) -> float | None:
    """Extract a BGN price from free text (prefer €/лв dual pairs)."""
    dual = _DUAL_EUR_BGN_PATTERN.search(text)
    if dual is not None:
        raw = dual.group(2).replace(",", ".")
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if value > 0:
            return value

    matches = _BGN_PRICE_PATTERN.findall(text)
    if not matches:
        return None
    # First standalone BGN is usually the offer price in meta description
    raw = matches[0].replace(",", ".")
    try:
        value = float(raw)
    except ValueError:
        return None
    if value <= 0:
        return None
    return value


def parse_list_price_bgn_from_text(text: str) -> float | None:
    """Extract pre-discount / regular price in BGN from “вместо …” style text.

    Used as a baseline (not the promo price). Prefers explicit BGN after
    вместо; falls back to EUR converted with the official fixed rate.
    """
    bgn_match = _INSTEAD_OF_BGN_PATTERN.search(text)
    if bgn_match is not None:
        raw = bgn_match.group(1).replace(",", ".")
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if value > 0:
            return value

    eur_match = _INSTEAD_OF_EUR_PATTERN.search(text)
    if eur_match is not None:
        raw = eur_match.group(1).replace(",", ".")
        try:
            value = float(raw)
        except ValueError:
            return None
        if value > 0:
            return eur_to_internal_bgn(value)
    return None


def parse_unit_metric_from_name(product_name: str) -> str | None:
    """Infer a simple unit_metric string from the product name if present."""
    for pattern, unit_token in _UNIT_HINT_PATTERNS:
        match = pattern.search(product_name)
        if match is None:
            continue
        amount = match.group(1).replace(",", ".")
        if unit_token == "pcs_pack":
            try:
                count = int(float(amount))
            except ValueError:
                continue
            if count <= 1:
                return "1 pcs"
            return f"pack of {count}"
        return f"{amount} {unit_token}"
    return None


def eur_to_internal_bgn(amount_eur: float) -> float:
    """Convert EUR to internal settlement BGN using the official fixed rate."""
    return round(amount_eur * OFFICIAL_EUR_TO_BGN, MONEY_DECIMAL_PLACES)


def bgn_to_display_eur(amount_bgn: float) -> float:
    """Convert internal BGN to EUR for display when DEFAULT_DISPLAY_CURRENCY is EUR."""
    return round(amount_bgn / OFFICIAL_EUR_TO_BGN, MONEY_DECIMAL_PLACES)


def parse_valid_until(raw_value: Any) -> datetime | None:
    """Parse ISO-ish valid-until strings into timezone-aware datetimes."""
    if raw_value is None:
        return None
    text = str(raw_value).strip()
    if not text:
        return None
    normalized = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_SOFIA_TZ)
    return parsed
