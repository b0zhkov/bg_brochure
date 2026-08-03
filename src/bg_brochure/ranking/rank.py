"""Rank stores by single-store shopping-list total cost."""

from __future__ import annotations

from bg_brochure.constants import (
    DEFAULT_CURRENCY_CODE,
    DEFAULT_TOP_N,
    ZERO_PRICE_BGN,
)
from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.results import StoreBasketTotal, StoreRankingResult
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.ranking.basket import (
    compute_baseline_cart_total,
    compute_store_basket,
    group_offers_by_store,
)
from bg_brochure.ranking.brands import (
    collapse_offers_to_brand_stores,
    is_unknown_brand,
)


def discover_store_ids(
    offers: list[ProductOffer],
    baselines: list[BaselinePrice] | None = None,
) -> list[str]:
    """Unique store ids present in offers, plus chains known only from a
    baseline (regular price, no active promo) — stable order, offers first.

    Without this, a chain with only kolkostruva's regular price (no current
    discount) would never appear as a ranked option at all.
    """
    from bg_brochure.ranking.brands import brand_store_id, canonicalize_brand

    seen: dict[str, None] = {}
    for offer in offers:
        if offer.store_id not in seen:
            seen[offer.store_id] = None
    for baseline in baselines or ():
        if not baseline.seller_name:
            continue
        brand = canonicalize_brand(baseline.seller_name) or baseline.seller_name
        store_id = brand_store_id(brand)
        if store_id not in seen:
            seen[store_id] = None
    return list(seen.keys())


def basket_sort_key(basket: StoreBasketTotal) -> tuple[int, int, float, str]:
    """Complete baskets first, known brands next, then lowest total."""
    incomplete_flag = 0 if basket.is_complete else 1
    unknown_flag = 1 if is_unknown_brand(basket.store_brand) else 0
    return (incomplete_flag, unknown_flag, basket.total_bgn, basket.store_id)


def rank_store_baskets(
    baskets: list[StoreBasketTotal],
    top_n: int,
) -> tuple[StoreBasketTotal, ...]:
    """Sort baskets and keep the first ``top_n`` results."""
    ordered = sorted(baskets, key=basket_sort_key)
    limited = ordered[:top_n]
    return tuple(limited)


def compute_savings_bgn(baseline_total: float, best_total: float) -> float:
    """BGN saved by choosing the best store versus a full baseline cart."""
    savings = baseline_total - best_total
    if savings < ZERO_PRICE_BGN:
        return ZERO_PRICE_BGN
    return savings


def rank_stores(
    shopping_list: list[ShoppingItem],
    offers: list[ProductOffer],
    baselines: list[BaselinePrice],
    top_n: int = DEFAULT_TOP_N,
    currency_code: str = DEFAULT_CURRENCY_CODE,
) -> StoreRankingResult:
    """Rank stores by total cost for the shopping list (single-store mode).

    Incomplete baskets (missing items) sort after complete ones so the best
    recommendation prefers full list coverage.
    """
    baseline_cart_total = compute_baseline_cart_total(shopping_list, baselines)

    if not shopping_list or (not offers and not baselines):
        return StoreRankingResult.empty(baseline_cart_total, currency_code)

    # One basket per chain (brochure prices are brand-level, not branch)
    offers = collapse_offers_to_brand_stores(offers)

    store_ids = discover_store_ids(offers, baselines)
    offers_by_store = group_offers_by_store(offers)

    baskets: list[StoreBasketTotal] = []
    for store_id in store_ids:
        store_offers = offers_by_store.get(store_id, [])
        basket = compute_store_basket(
            shopping_list=shopping_list,
            store_id=store_id,
            offers=store_offers,
            baselines=baselines,
        )
        baskets.append(basket)

    ranked = rank_store_baskets(baskets, top_n=top_n)
    if not ranked:
        return StoreRankingResult.empty(baseline_cart_total, currency_code)

    best_basket = ranked[0]
    # Savings vs baselines aligned to the products actually chosen at best store
    # (not a random cheaper TV's list price for a different model).
    best_aligned_baseline = sum(
        float(line.baseline_line_total_bgn)
        for line in best_basket.line_items
        if line.is_matched
    )
    if best_aligned_baseline > ZERO_PRICE_BGN:
        savings_bgn = compute_savings_bgn(
            best_aligned_baseline, best_basket.total_bgn
        )
        baseline_for_result = best_aligned_baseline
    else:
        savings_bgn = ZERO_PRICE_BGN
        baseline_for_result = baseline_cart_total

    return StoreRankingResult(
        ranked_baskets=ranked,
        baseline_cart_total_bgn=baseline_for_result,
        best_store_id=best_basket.store_id,
        best_store_brand=best_basket.store_brand,
        best_total_bgn=best_basket.total_bgn,
        savings_bgn=savings_bgn,
        currency_code=currency_code,
    )
