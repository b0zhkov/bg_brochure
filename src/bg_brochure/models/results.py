"""Ranking and basket result models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from bg_brochure.constants import DEFAULT_CURRENCY_CODE, ZERO_PRICE_BGN


@dataclass(frozen=True, slots=True)
class LineItemCost:
    """Cost breakdown for one shopping-list item at one store."""

    item_name: str
    is_matched: bool
    quantity_in_base: float
    base_unit: str
    unit_price_bgn: float
    line_total_bgn: float
    baseline_line_total_bgn: float
    savings_bgn: float
    source: str
    confidence: float
    chosen_product_name: str | None = None
    store_id: str | None = None
    store_brand: str | None = None
    # Offer package size in base units (e.g. 10 for pack of 10 eggs)
    package_base_amount: float | None = None
    # Promo/catalog validity (for “as of” trust tags)
    valid_until: date | None = None


@dataclass(frozen=True, slots=True)
class StoreBasketTotal:
    """Full shopping-list cost at a single store."""

    store_id: str
    store_brand: str
    line_items: tuple[LineItemCost, ...]
    total_bgn: float
    missing_item_names: tuple[str, ...]
    is_complete: bool


@dataclass(frozen=True, slots=True)
class StoreRankingResult:
    """Ordered store baskets with savings against a full baseline cart."""

    ranked_baskets: tuple[StoreBasketTotal, ...]
    baseline_cart_total_bgn: float
    best_store_id: str | None
    best_store_brand: str | None
    best_total_bgn: float
    savings_bgn: float
    currency_code: str = field(default=DEFAULT_CURRENCY_CODE)

    @staticmethod
    def empty(baseline_cart_total_bgn: float, currency_code: str) -> StoreRankingResult:
        """Build an empty ranking when no stores can be evaluated."""
        return StoreRankingResult(
            ranked_baskets=tuple(),
            baseline_cart_total_bgn=baseline_cart_total_bgn,
            best_store_id=None,
            best_store_brand=None,
            best_total_bgn=ZERO_PRICE_BGN,
            savings_bgn=ZERO_PRICE_BGN,
            currency_code=currency_code,
        )
