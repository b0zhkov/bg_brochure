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
    """Reference (regular, non-discounted) price for savings and ranking.

    seller_name attributes this price to one chain (e.g. official kolkostruva
    daily retail prices, per chain). Older/other sources may leave it None —
    a store-agnostic reference price, same as before this field existed.
    """

    product_name: str
    price_bgn: float
    unit_metric: str
    source: str = SOURCE_UNKNOWN
    confidence: float = MIN_CONFIDENCE_DEFAULT
    last_seen_price: float | None = None
    seller_name: str | None = None
