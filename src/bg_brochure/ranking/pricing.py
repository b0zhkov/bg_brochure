"""Select offers and compute effective line costs for shopping items."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from statistics import median

import math

from bg_brochure.constants import (
    BASE_UNIT_PIECE,
    EMPTY_STRING,
    MIN_CONFIDENCE_DEFAULT,
    SOURCE_BASELINE,
    SOURCE_PROMO,
    SOURCE_UNKNOWN,
    ZERO_PRICE_BGN,
    ZERO_QUANTITY,
)
from bg_brochure.ingest.price_sanity import detect_tv_inches, is_price_credible
from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.results import LineItemCost
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.ranking.units import (
    line_quantity_in_base,
    parse_unit_metric,
    product_name_matches_query,
    unit_price_bgn,
)

# Reject/deprioritize offers more than 30% below peer median package price
MEDIAN_DEEP_DISCOUNT_FRACTION: float = 0.30


@dataclass(frozen=True, slots=True)
class SideMetrics:
    """Internal metrics for one priced side (promo or baseline)."""

    quantity_in_base: float
    line_total_bgn: float
    base_unit: str
    unit_price_bgn: float
    package_base_amount: float = 1.0


def _matches_item_filters(
    item: ShoppingItem,
    *,
    product_name: str,
    price_bgn: float,
) -> bool:
    """Apply optional budget / size / brand constraints from the shopping item."""
    if item.max_price_bgn is not None and price_bgn > item.max_price_bgn + 1e-9:
        return False
    if item.min_inches is not None:
        inches = detect_tv_inches(product_name)
        if inches is None or inches < item.min_inches:
            return False
    preferred = getattr(item, "preferred_brand", None)
    if preferred:
        low = product_name.casefold()
        brand = preferred.casefold().strip()
        if brand and brand not in low:
            return False
    return True


def offer_matches_item_filters(item: ShoppingItem, offer: ProductOffer) -> bool:
    """Apply optional budget / size constraints to a promo offer."""
    return _matches_item_filters(
        item, product_name=offer.product_name, price_bgn=offer.price_bgn
    )


def baseline_matches_item_filters(item: ShoppingItem, baseline: BaselinePrice) -> bool:
    """Apply optional budget / size constraints to a baseline row."""
    return _matches_item_filters(
        item, product_name=baseline.product_name, price_bgn=baseline.price_bgn
    )


def drop_median_deep_discount_outliers(
    offers: list[ProductOffer],
    query: str = "",
) -> list[ProductOffer]:
    """Drop packages >30% below the median of *comparable* peers.

    Only runs when offers look like the same staple (same/near-same title),
    not when ranking mixed models (32″ vs 65″ TVs) under one category query.
    """
    if len(offers) < 3:
        return offers
    from bg_brochure.ranking.units import normalize_product_name

    distinct_titles = {normalize_product_name(o.product_name) for o in offers}
    # Heterogeneous catalog titles (tech category search) — do not cross-filter
    if len(distinct_titles) >= 3:
        return offers
    # Also skip when most titles are more specific than the bare query
    if query:
        named = sum(
            1 for o in offers if offer_title_specificity(o.product_name, query) > 0
        )
        if named >= max(2, len(offers) // 2):
            return offers

    prices = [offer.price_bgn for offer in offers if offer.price_bgn > 0]
    if len(prices) < 3:
        return offers
    med = float(median(prices))
    if med <= 0:
        return offers
    floor = med * (1.0 - MEDIAN_DEEP_DISCOUNT_FRACTION)
    kept = [offer for offer in offers if offer.price_bgn >= floor - 1e-9]
    return kept if kept else offers


def extract_model_tokens(product_name: str) -> set[str]:
    """Alphanumeric model-ish tokens (QE65…, UE43DU7172…).

    Delegates to product_identity (single source of truth).
    """
    from bg_brochure.ranking.product_identity import (
        extract_model_tokens as _extract,
    )

    return _extract(product_name)


def baseline_aligns_with_offer(
    baseline: BaselinePrice | None,
    offer: ProductOffer | None,
    *,
    query: str = "",
) -> bool:
    """True when baseline is for the same product/model as the store offer.

    Prevents pricing Maxxmart with a Philips list price while the store's
    actual matched offer is a Hisense (or any other model).

    Category baselines (title == query, e.g. baseline «мляко») still align
    with branded promos that match that query.
    """
    if baseline is None or offer is None:
        return False
    from bg_brochure.ranking.units import normalize_product_name

    base_name = normalize_product_name(baseline.product_name)
    offer_name = normalize_product_name(offer.product_name)
    if not base_name or not offer_name:
        return False
    if base_name == offer_name:
        return True
    # Shared model number is enough (list price for same SKU)
    base_models = extract_model_tokens(baseline.product_name)
    offer_models = extract_model_tokens(offer.product_name)
    if base_models and offer_models and base_models.intersection(offer_models):
        return True
    # One title fully contains the other (minor packaging suffix differences)
    if base_name in offer_name or offer_name in base_name:
        if len(base_name) >= 12 and len(offer_name) >= 12:
            return True
    # Staple category baseline: «мляко» vs «Pilos Прясно мляко 1 л»
    needle = normalize_product_name(query) if query else ""
    if needle and base_name == needle and needle in offer_name:
        # Reject when baseline is a different specific model that only shares
        # the category word (handled by equality above — base is bare query)
        if not base_models:
            return True
    return False


def offer_title_specificity(product_name: str, query: str) -> int:
    """Higher = more specific catalog title (branded) vs bare «мляко».

    Used so equal/near-equal prices prefer real product names with brands.
    """
    from bg_brochure.ranking.units import normalize_product_name

    name = normalize_product_name(product_name)
    needle = normalize_product_name(query)
    if not name:
        return 0
    if name == needle:
        return 0  # generic exact staple row
    score = 1
    if needle and needle in name and len(name) > len(needle) + 2:
        score += 2
    # Extra words / model tokens
    score += min(3, max(0, len(name.split()) - 1))
    # Prefer live brochure over demo/inbox generics when titles differ
    return score


def offer_source_preference(source: str | None) -> int:
    """Lower is better — kolkostruva (official) beats live brochure beats demo."""
    low = (source or "").casefold()
    if "kolkostruva" in low:
        return 0
    if "broshura" in low or "brochure_pdf" in low:
        return 1
    if "inbox" in low:
        return 2
    if "fixture" in low or "seed" in low or "demo" in low:
        return 4
    return 3


def prefer_kolkostruva_offers(offers: list[ProductOffer]) -> list[ProductOffer]:
    """When kolkostruva (official) has a match at this store, use only that.

    kolkostruva is the primary price source: government-mandated, updated
    daily, and far more reliable than scraped/demo data. Chains it doesn't
    cover (T-Market, Zora, …) never produce a kolkostruva row here, so they
    keep falling back to whatever other source is available — this only
    narrows the field when kolkostruva actually has something to say.
    """
    official = [
        offer for offer in offers if "kolkostruva" in (offer.source or "").casefold()
    ]
    return official or offers


def prefer_named_product_offers(
    offers: list[ProductOffer],
    query: str,
) -> list[ProductOffer]:
    """If any offer has a real product title, drop bare «мляко»-style rows.

    Bare fixture/inbox staples without brand names must not beat
    «Pilos Прясно мляко …» when both match the same query.
    """
    if len(offers) < 2:
        return offers
    named = [
        offer
        for offer in offers
        if offer_title_specificity(offer.product_name, query) > 0
    ]
    if not named:
        return offers
    return named


def select_best_offer_for_item(
    item: ShoppingItem,
    offers_for_store: list[ProductOffer],
) -> ProductOffer | None:
    """Pick the cheapest matching offer by unit price.

    Matches exact names and catalog titles that *contain* the query
    (e.g. «телевизор» → «Телевизор Crown 43FB12AWF…»). Prefer lower
    BGN-per-base-unit so pack-of-6 vs pack-of-10 eggs compete fairly.
    Prefers **named branded titles** over bare staples when both exist.
    Applies budget/size filters and median deep-discount guard.
    """
    matching_offers = [
        offer
        for offer in offers_for_store
        if product_name_matches_query(offer.product_name, item.name)
        and is_price_credible(
            offer.product_name,
            offer.price_bgn,
            unit_metric=offer.unit_metric,
        )
        and offer_matches_item_filters(item, offer)
    ]
    # Same-product identity: if shopper named a model/SKU, keep only that cohort
    from bg_brochure.ranking.product_identity import filter_offers_by_query_identity

    matching_offers = filter_offers_by_query_identity(matching_offers, item.name)
    matching_offers = prefer_kolkostruva_offers(matching_offers)
    matching_offers = prefer_named_product_offers(matching_offers, item.name)
    matching_offers = drop_median_deep_discount_outliers(
        matching_offers, query=item.name
    )
    if not matching_offers:
        return None
    return min(
        matching_offers,
        key=lambda offer: offer_unit_price_sort_key(offer, query=item.name),
    )


def offer_unit_price_sort_key(
    offer: ProductOffer,
    query: str = "",
) -> tuple[float, int, int, int, float, float]:
    """Sort by unit price, then branded title, live source, confidence."""
    unit_price = unit_price_bgn(offer.price_bgn, offer.unit_metric)
    # Round to 1 stotinka so near-ties can prefer a named product
    unit_bucket = round(unit_price.price_per_base_unit_bgn, 2)
    specificity = offer_title_specificity(offer.product_name, query)
    # Bare generic titles sort after named ones even at same price bucket
    bare_penalty = 0 if specificity > 0 else 1
    return (
        unit_bucket,
        bare_penalty,
        -specificity,
        offer_source_preference(offer.source),
        -float(offer.confidence or 0.0),
        offer.price_bgn,
    )


def select_baseline_for_item(
    item: ShoppingItem,
    baselines: list[BaselinePrice],
    *,
    preferred_product_name: str | None = None,
) -> BaselinePrice | None:
    """Return a baseline aligned with the chosen offer when possible.

    Prefer exact/model match to ``preferred_product_name`` (the store's promo
    title). Fall back to any query match only when no offer is known yet.
    """
    candidates = [
        baseline
        for baseline in baselines
        if product_name_matches_query(baseline.product_name, item.name)
        and baseline_matches_item_filters(item, baseline)
    ]
    if not candidates:
        return None

    if preferred_product_name:
        preferred_models = extract_model_tokens(preferred_product_name)
        aligned = [
            baseline
            for baseline in candidates
            if baseline_aligns_with_offer(
                baseline,
                ProductOffer(
                    product_name=preferred_product_name,
                    store_id="",
                    store_brand="",
                    price_bgn=baseline.price_bgn,
                    unit_metric=baseline.unit_metric,
                ),
                query=item.name,
            )
        ]
        if aligned:
            return min(aligned, key=lambda b: b.price_bgn)
        # Specific tech/product title with no matching list price — skip
        # random other models (do not price a Hisense against a Philips list).
        from bg_brochure.ranking.units import normalize_product_name

        pref = normalize_product_name(preferred_product_name)
        if preferred_models or len(pref.split()) >= 2:
            # Still allow bare category baselines («мляко», «яйца»)
            bare = [
                b
                for b in candidates
                if normalize_product_name(b.product_name)
                == normalize_product_name(item.name)
            ]
            if bare:
                return min(bare, key=lambda b: b.price_bgn)
            return None

    # No preferred product: cheapest query-matching baseline (staples)
    return min(candidates, key=lambda b: b.price_bgn)


def select_baseline_for_store_item(
    item: ShoppingItem,
    baselines: list[BaselinePrice],
    store_brand: str,
    *,
    preferred_product_name: str | None = None,
) -> BaselinePrice | None:
    """Baseline for one specific store — prefer that chain's own row.

    kolkostruva baselines carry seller_name (per-chain daily regular price);
    older sources leave it unset. Prefer an exact chain match first so a
    baseline-only basket entry shows THIS store's own price, not another
    chain's cheaper one; fall back to unattributed (seller_name=None)
    baselines only when this chain has none of its own.
    """
    from bg_brochure.ranking.brands import canonicalize_brand

    target = (canonicalize_brand(store_brand) or store_brand).casefold()
    own = [
        b
        for b in baselines
        if b.seller_name
        and (canonicalize_brand(b.seller_name) or b.seller_name).casefold() == target
    ]
    if own:
        result = select_baseline_for_item(
            item, own, preferred_product_name=preferred_product_name
        )
        if result is not None:
            return result
    generic = [b for b in baselines if not b.seller_name]
    return select_baseline_for_item(
        item, generic, preferred_product_name=preferred_product_name
    )


def line_total_for_priced_package(
    item: ShoppingItem,
    price_bgn: float,
    unit_metric: str,
) -> tuple[float, float, str, float]:
    """Return (qty_in_base, line_total_bgn, base_unit, package_base_amount).

    Multi-piece packs (pack of 6 / pack of 10 eggs): charge **whole packs only**
    via ceil so 10 eggs with a 6-pack means two packs, not 1.67.
    """
    parsed_unit = parse_unit_metric(unit_metric)
    quantity_in_base = line_quantity_in_base(item, parsed_unit)
    unit_price = unit_price_bgn(price_bgn, unit_metric)
    pack_size = parsed_unit.base_amount

    if (
        parsed_unit.base_unit == BASE_UNIT_PIECE
        and pack_size > 1.0
        and quantity_in_base > 0
    ):
        packs_needed = max(1, math.ceil(quantity_in_base / pack_size - 1e-12))
        line_total = packs_needed * price_bgn
        bought_pieces = packs_needed * pack_size
        return bought_pieces, line_total, parsed_unit.base_unit, pack_size

    line_total = quantity_in_base * unit_price.price_per_base_unit_bgn
    return quantity_in_base, line_total, parsed_unit.base_unit, pack_size


def promo_beats_baseline(
    promo_unit_price: float,
    baseline_unit_price: float | None,
) -> bool:
    """True when promo is usable (present and not strictly worse than baseline)."""
    if baseline_unit_price is None:
        return True
    return promo_unit_price <= baseline_unit_price


def compute_side_metrics(
    item: ShoppingItem,
    priced: ProductOffer | BaselinePrice | None,
) -> SideMetrics | None:
    """Build unit/line metrics for a promo or baseline price, if present.

    A name match doesn't guarantee a compatible unit dimension — e.g. a
    genuine "milk powder, 400g" result for a "2 l milk" query is a real
    product, not a bad name filter, but grams can't convert to litres.
    Treat that candidate as non-priceable here rather than letting the
    conversion error crash the whole quote.
    """
    if priced is None:
        return None
    from bg_brochure.errors import RankingError

    try:
        quantity_in_base, line_total, base_unit, pack_size = (
            line_total_for_priced_package(item, priced.price_bgn, priced.unit_metric)
        )
        unit_price = unit_price_bgn(priced.price_bgn, priced.unit_metric)
    except RankingError:
        return None
    return SideMetrics(
        quantity_in_base=quantity_in_base,
        line_total_bgn=line_total,
        base_unit=base_unit,
        unit_price_bgn=unit_price.price_per_base_unit_bgn,
        package_base_amount=pack_size,
    )


def unmatched_line(item: ShoppingItem) -> LineItemCost:
    """Build a zero-cost line for an item with no promo and no baseline."""
    return LineItemCost(
        item_name=item.name,
        is_matched=False,
        quantity_in_base=ZERO_QUANTITY,
        base_unit=EMPTY_STRING,
        unit_price_bgn=ZERO_PRICE_BGN,
        line_total_bgn=ZERO_PRICE_BGN,
        baseline_line_total_bgn=ZERO_PRICE_BGN,
        savings_bgn=ZERO_PRICE_BGN,
        source=SOURCE_UNKNOWN,
        confidence=MIN_CONFIDENCE_DEFAULT,
        chosen_product_name=None,
        store_id=None,
        store_brand=None,
        package_base_amount=None,
        valid_until=None,
    )


def effective_line_cost(
    item: ShoppingItem,
    offer: ProductOffer | None,
    baseline: BaselinePrice | None,
) -> LineItemCost:
    """Price one list item for one store.

    **Store baskets always use that store's own promo** when present.
    Baseline is only for savings, and only when it is the same product/model
    as the promo — never price Maxxmart with a Philips list price while the
    store's match is a different TV.
    """
    # Align baseline to the chosen offer (drop unrelated models)
    if offer is not None and baseline is not None:
        if not baseline_aligns_with_offer(baseline, offer, query=item.name):
            baseline = None

    promo_metrics = compute_side_metrics(item, offer)
    baseline_metrics = compute_side_metrics(item, baseline)

    if promo_metrics is None and baseline_metrics is None:
        return unmatched_line(item)

    (
        chosen_metrics,
        source,
        confidence,
        chosen_name,
        store_id,
        store_brand,
        valid_until,
    ) = resolve_chosen_side(promo_metrics, baseline_metrics, offer, baseline)
    if chosen_metrics is None:
        return unmatched_line(item)

    baseline_line_total = resolve_baseline_line_total(baseline_metrics, chosen_metrics)
    savings_bgn = baseline_line_total - chosen_metrics.line_total_bgn
    if savings_bgn < 0:
        savings_bgn = 0.0

    return LineItemCost(
        item_name=item.name,
        is_matched=True,
        quantity_in_base=chosen_metrics.quantity_in_base,
        base_unit=chosen_metrics.base_unit,
        unit_price_bgn=chosen_metrics.unit_price_bgn,
        line_total_bgn=chosen_metrics.line_total_bgn,
        baseline_line_total_bgn=baseline_line_total,
        savings_bgn=savings_bgn,
        source=source,
        confidence=confidence,
        chosen_product_name=chosen_name,
        store_id=store_id,
        store_brand=store_brand,
        package_base_amount=chosen_metrics.package_base_amount,
        valid_until=valid_until,
    )


def resolve_chosen_side(
    promo_metrics: SideMetrics | None,
    baseline_metrics: SideMetrics | None,
    offer: ProductOffer | None,
    baseline: BaselinePrice | None,
) -> tuple[
    SideMetrics | None,
    str,
    float,
    str | None,
    str | None,
    str | None,
    date | None,
]:
    """Decide which side wins and return its metrics plus metadata.

    Store ranking: always prefer the store promo when present. Baseline alone
    is only used when there is no promo (city-wide reference, not a fake
    store attribution).
    """
    # Always attribute the store's own offer when we have one
    if promo_metrics is not None and offer is not None:
        return (
            promo_metrics,
            offer.source or SOURCE_PROMO,
            offer.confidence,
            offer.product_name,
            offer.store_id,
            offer.store_brand,
            offer.valid_until,
        )

    # No store promo — baseline only (not tied to a store brand in ranking)
    if baseline_metrics is not None and baseline is not None:
        return (
            baseline_metrics,
            baseline.source or SOURCE_BASELINE,
            baseline.confidence,
            baseline.product_name,
            None,
            None,
            None,
        )

    return (None, SOURCE_UNKNOWN, MIN_CONFIDENCE_DEFAULT, None, None, None, None)


def resolve_baseline_line_total(
    baseline_metrics: SideMetrics | None,
    chosen_metrics: SideMetrics,
) -> float:
    """Baseline line total for savings; falls back to chosen total if missing."""
    if baseline_metrics is not None:
        return baseline_metrics.line_total_bgn
    return chosen_metrics.line_total_bgn
