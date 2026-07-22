"""Promotion and baseline price models."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from bg_brochure.constants import MIN_CONFIDENCE_DEFAULT, SOURCE_UNKNOWN


@dataclass(frozen=True, slots=True)
class ProductOffer:
    """A priced product available at a specific store (usually a promo)."""

    product_name: str
    store_id: str
    store_brand: str
    price_bgn: float
    unit_metric: str
    source: str = SOURCE_UNKNOWN
    confidence: float = MIN_CONFIDENCE_DEFAULT
    valid_until: date | None = None


@dataclass(frozen=True, slots=True)
class BaselinePrice:
    """Store-agnostic reference price used to compute savings."""

    product_name: str
    price_bgn: float
    unit_metric: str
    source: str = SOURCE_UNKNOWN
    confidence: float = MIN_CONFIDENCE_DEFAULT
    last_seen_price: float | None = None
