"""Compute per-store basket totals and full baseline cart totals."""

from __future__ import annotations

from collections import defaultdict

from bg_brochure.constants import ZERO_PRICE_BGN
from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.results import LineItemCost, StoreBasketTotal
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.ranking.pricing import (
    effective_line_cost,
    select_baseline_for_item,
    select_baseline_for_store_item,
    select_best_offer_for_item,
)


def group_offers_by_store(
    offers: list[ProductOffer],
) -> dict[str, list[ProductOffer]]:
    """Group offers into a mapping of store_id → offers at that store."""
    offers_by_store: dict[str, list[ProductOffer]] = defaultdict(list)
    for offer in offers:
        offers_by_store[offer.store_id].append(offer)
    return dict(offers_by_store)


def store_brand_for_id(store_id: str, offers: list[ProductOffer]) -> str:
    """Return the brand label for a store from any of its offers.

    Falls back to decoding the synthetic "brand:<Name>" store id (see
    ranking.brands.brand_store_id) for chains with only baseline coverage —
    no offer to search, since they have no active promo.
    """
    for offer in offers:
        if offer.store_id == store_id:
            return offer.store_brand
    from bg_brochure.ranking.brands import BRAND_STORE_ID_PREFIX

    if store_id.startswith(BRAND_STORE_ID_PREFIX):
        return store_id[len(BRAND_STORE_ID_PREFIX) :]
    return store_id


def compute_line_for_store_item(
    item: ShoppingItem,
    store_offers: list[ProductOffer],
    baselines: list[BaselinePrice],
    store_brand: str,
) -> LineItemCost:
    """Resolve offer + baseline and price one list item for one store."""
    selected_offer = select_best_offer_for_item(item, store_offers)
    preferred_name = (
        selected_offer.product_name if selected_offer is not None else None
    )
    if selected_offer is not None:
        # Store has its own promo — align baseline the usual (model-aware) way.
        selected_baseline = select_baseline_for_item(
            item,
            baselines,
            preferred_product_name=preferred_name,
        )
    else:
        # No promo here — this chain's own regular price is still a valid
        # "buy it here for X" option, not just a savings reference.
        selected_baseline = select_baseline_for_store_item(
            item,
            baselines,
            store_brand,
        )
    return effective_line_cost(item, selected_offer, selected_baseline)


def collect_missing_item_names(line_items: list[LineItemCost]) -> tuple[str, ...]:
    """Names of list items that could not be matched to any price."""
    missing = [
        line.item_name
        for line in line_items
        if not line.is_matched
    ]
    return tuple(missing)


def sum_matched_line_totals(line_items: list[LineItemCost]) -> float:
    """Sum line totals for matched items only."""
    total = ZERO_PRICE_BGN
    for line in line_items:
        if line.is_matched:
            total += line.line_total_bgn
    return total


def compute_store_basket(
    shopping_list: list[ShoppingItem],
    store_id: str,
    offers: list[ProductOffer],
    baselines: list[BaselinePrice],
) -> StoreBasketTotal:
    """Total cost of a shopping list at one store.

    Unmatched items are recorded in ``missing_item_names`` and excluded from
    ``total_bgn``. ``is_complete`` is True only when every list item matched.
    """
    offers_by_store = group_offers_by_store(offers)
    store_offers = offers_by_store.get(store_id, [])
    store_brand = store_brand_for_id(store_id, offers)

    line_items: list[LineItemCost] = []
    for item in shopping_list:
        line_cost = compute_line_for_store_item(
            item, store_offers, baselines, store_brand
        )
        line_items.append(line_cost)

    missing_names = collect_missing_item_names(line_items)
    total_bgn = sum_matched_line_totals(line_items)
    is_complete = len(missing_names) == 0

    return StoreBasketTotal(
        store_id=store_id,
        store_brand=store_brand,
        line_items=tuple(line_items),
        total_bgn=total_bgn,
        missing_item_names=missing_names,
        is_complete=is_complete,
    )


def compute_baseline_cart_total(
    shopping_list: list[ShoppingItem],
    baselines: list[BaselinePrice],
) -> float:
    """Sum baseline line totals for every list item that has a baseline price."""
    total = ZERO_PRICE_BGN
    for item in shopping_list:
        baseline = select_baseline_for_item(item, baselines)
        line_cost = effective_line_cost(item, offer=None, baseline=baseline)
        if line_cost.is_matched:
            total += line_cost.line_total_bgn
    return total
