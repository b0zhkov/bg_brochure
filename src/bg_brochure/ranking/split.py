"""Split-list optimizer: cover a shopping list with 1–2 stores (deterministic)."""

from __future__ import annotations

from itertools import combinations

from bg_brochure.constants import (
    DEFAULT_CURRENCY_CODE,
    DEFAULT_SPLIT_CANDIDATE_LIMIT,
    DEFAULT_SPLIT_TOP_PLANS,
    MAX_STORES_IN_SPLIT,
    MIN_SPLIT_SAVINGS_PER_MINUTE_BGN,
    ZERO_PRICE_BGN,
    ZERO_QUANTITY,
)
from bg_brochure.geo.distance import eta_minutes_from_meters, round_distance_m
from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.results import LineItemCost
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.models.split import (
    ShoppingPlan,
    SplitAssignment,
    SplitComparisonResult,
)
from bg_brochure.ranking.basket import (
    compute_baseline_cart_total,
    compute_line_for_store_item,
    group_offers_by_store,
    store_brand_for_id,
)
from bg_brochure.ranking.rank import discover_store_ids


def build_line_cost_matrix(
    shopping_list: list[ShoppingItem],
    store_ids: list[str],
    offers: list[ProductOffer],
    baselines: list[BaselinePrice],
) -> dict[tuple[str, str], LineItemCost]:
    """Map (store_id, item_name) → line cost for that store/item."""
    offers_by_store = group_offers_by_store(offers)
    matrix: dict[tuple[str, str], LineItemCost] = {}
    for store_id in store_ids:
        store_offers = offers_by_store.get(store_id, [])
        store_brand = store_brand_for_id(store_id, offers)
        for item in shopping_list:
            line = compute_line_for_store_item(
                item, store_offers, baselines, store_brand
            )
            matrix[(store_id, item.name)] = line
    return matrix


def candidate_store_ids(
    offers: list[ProductOffer],
    baselines: list[BaselinePrice] | None = None,
    limit: int = DEFAULT_SPLIT_CANDIDATE_LIMIT,
) -> list[str]:
    """Unique store ids capped for brute-force pair enumeration."""
    all_ids = discover_store_ids(offers, baselines)
    return all_ids[:limit]


def enumerate_store_combos(
    store_ids: list[str],
    max_stores: int = MAX_STORES_IN_SPLIT,
) -> list[tuple[str, ...]]:
    """All non-empty combos of size 1..max_stores over store_ids."""
    combos: list[tuple[str, ...]] = []
    upper = min(max_stores, len(store_ids))
    for size in range(1, upper + 1):
        for combo in combinations(store_ids, size):
            combos.append(tuple(combo))
    return combos


def assign_items_to_combo(
    shopping_list: list[ShoppingItem],
    store_combo: tuple[str, ...],
    line_matrix: dict[tuple[str, str], LineItemCost],
    offers: list[ProductOffer],
) -> tuple[list[SplitAssignment], list[str]]:
    """For each item pick the cheapest matched store in the combo."""
    assignments: list[SplitAssignment] = []
    missing: list[str] = []
    for item in shopping_list:
        best = pick_best_store_for_item(item, store_combo, line_matrix, offers)
        if best is None:
            missing.append(item.name)
            continue
        assignments.append(best)
    return assignments, missing


def pick_best_store_for_item(
    item: ShoppingItem,
    store_combo: tuple[str, ...],
    line_matrix: dict[tuple[str, str], LineItemCost],
    offers: list[ProductOffer],
) -> SplitAssignment | None:
    """Choose the store in combo with lowest matched line total for item."""
    best_line: LineItemCost | None = None
    best_store_id: str | None = None
    for store_id in store_combo:
        line = line_matrix.get((store_id, item.name))
        if line is None or not line.is_matched:
            continue
        if best_line is None or line.line_total_bgn < best_line.line_total_bgn:
            best_line = line
            best_store_id = store_id
    if best_line is None or best_store_id is None:
        return None
    brand = store_brand_for_id(best_store_id, offers)
    return SplitAssignment(
        item_name=item.name,
        store_id=best_store_id,
        store_brand=brand,
        line_total_bgn=best_line.line_total_bgn,
        line=best_line,
    )


def sum_assignment_totals(assignments: list[SplitAssignment]) -> float:
    """Sum line totals for all assignments."""
    total = ZERO_PRICE_BGN
    for assignment in assignments:
        total += assignment.line_total_bgn
    return total


def brands_for_combo(
    store_combo: tuple[str, ...],
    offers: list[ProductOffer],
) -> tuple[str, ...]:
    """Brand labels aligned with store_combo order."""
    return tuple(store_brand_for_id(store_id, offers) for store_id in store_combo)


def plan_kind_for_combo(store_combo: tuple[str, ...]) -> str:
    """single vs split label."""
    if len(store_combo) <= 1:
        return "single"
    return "split"


def travel_for_combo(
    store_combo: tuple[str, ...],
    store_distance_m: dict[str, float] | None,
) -> tuple[float | None, float | None]:
    """Sum geodesic distances for each store stop; ETA from total meters."""
    if store_distance_m is None:
        return None, None
    total_m = ZERO_QUANTITY
    for store_id in store_combo:
        if store_id not in store_distance_m:
            return None, None
        total_m += store_distance_m[store_id]
    rounded_m = round_distance_m(total_m)
    return rounded_m, eta_minutes_from_meters(rounded_m)


def build_shopping_plan(
    store_combo: tuple[str, ...],
    shopping_list: list[ShoppingItem],
    line_matrix: dict[tuple[str, str], LineItemCost],
    offers: list[ProductOffer],
    store_distance_m: dict[str, float] | None,
) -> ShoppingPlan:
    """Build one plan for a store combination."""
    assignments, missing = assign_items_to_combo(
        shopping_list, store_combo, line_matrix, offers
    )
    total_bgn = sum_assignment_totals(assignments)
    distance_m, eta_minutes = travel_for_combo(store_combo, store_distance_m)
    return ShoppingPlan(
        store_ids=store_combo,
        store_brands=brands_for_combo(store_combo, offers),
        assignments=tuple(assignments),
        total_bgn=total_bgn,
        is_complete=len(missing) == 0,
        missing_item_names=tuple(missing),
        distance_m=distance_m,
        eta_minutes=eta_minutes,
        plan_kind=plan_kind_for_combo(store_combo),
    )


def plan_sort_key(plan: ShoppingPlan) -> tuple[int, float, float, str]:
    """Complete first, then lowest cost, then lowest travel, then store ids."""
    incomplete = 0 if plan.is_complete else 1
    travel = plan.eta_minutes if plan.eta_minutes is not None else 1e9
    store_key = ",".join(plan.store_ids)
    return (incomplete, plan.total_bgn, travel, store_key)


def pick_best_single_plan(plans: list[ShoppingPlan]) -> ShoppingPlan | None:
    """Best complete single-store plan, else best incomplete single."""
    singles = [plan for plan in plans if plan.plan_kind == "single"]
    if not singles:
        return None
    ordered = sorted(singles, key=plan_sort_key)
    return ordered[0]


def pick_best_split_plan(plans: list[ShoppingPlan]) -> ShoppingPlan | None:
    """Best complete two-store plan, else best incomplete split."""
    splits = [plan for plan in plans if plan.plan_kind == "split"]
    if not splits:
        return None
    ordered = sorted(splits, key=plan_sort_key)
    return ordered[0]


def money_saved_by_split(
    single: ShoppingPlan | None,
    split: ShoppingPlan | None,
) -> float | None:
    """BGN cheaper on split vs single when both complete; else None."""
    if single is None or split is None:
        return None
    if not single.is_complete or not split.is_complete:
        return None
    saved = single.total_bgn - split.total_bgn
    if saved < ZERO_PRICE_BGN:
        return ZERO_PRICE_BGN
    return saved


def extra_travel_minutes(
    single: ShoppingPlan | None,
    split: ShoppingPlan | None,
) -> float | None:
    """Additional ETA minutes for split vs single when both have travel."""
    if single is None or split is None:
        return None
    if single.eta_minutes is None or split.eta_minutes is None:
        return None
    extra = split.eta_minutes - single.eta_minutes
    if extra < ZERO_QUANTITY:
        return ZERO_QUANTITY
    return extra


def recommend_plan_label(
    single: ShoppingPlan | None,
    split: ShoppingPlan | None,
    money_saved: float | None,
    extra_travel_minutes: float | None = None,
) -> str:
    """Recommendation: none, single, split, or split_if_worth_travel.

    When the extra travel time for the split is known, the label is decided
    outright by savings-per-minute against MIN_SPLIT_SAVINGS_PER_MINUTE_BGN
    (e.g. saving 0.10 BGN for 40 extra minutes is "single", not a hedge).
    "split_if_worth_travel" is reserved for the case travel time is unknown.
    """
    if single is None and split is None:
        return "none"
    if split is None:
        return "single"
    if single is None:
        return "split"
    if not single.is_complete and split.is_complete:
        return "split"
    if single.is_complete and not split.is_complete:
        return "single"
    if money_saved is None or money_saved <= ZERO_PRICE_BGN:
        return "single"
    if extra_travel_minutes is None:
        return "split_if_worth_travel"
    if extra_travel_minutes <= ZERO_QUANTITY:
        return "split"
    per_minute = money_saved / extra_travel_minutes
    return "split" if per_minute >= MIN_SPLIT_SAVINGS_PER_MINUTE_BGN else "single"


def optimize_split_list(
    shopping_list: list[ShoppingItem],
    offers: list[ProductOffer],
    baselines: list[BaselinePrice],
    store_distance_m: dict[str, float] | None = None,
    candidate_limit: int = DEFAULT_SPLIT_CANDIDATE_LIMIT,
    top_plans: int = DEFAULT_SPLIT_TOP_PLANS,
    currency_code: str = DEFAULT_CURRENCY_CODE,
) -> SplitComparisonResult:
    """Compare best single-store vs best 2-store split coverage.

    Travel is optional: pass ``store_distance_m`` mapping store_id → meters
    from the user (e.g. nearest branch distance per offer store brand).
    """
    baseline_total = compute_baseline_cart_total(shopping_list, baselines)
    if not shopping_list or (not offers and not baselines):
        return SplitComparisonResult(
            single_best=None,
            split_best=None,
            top_plans=tuple(),
            baseline_cart_total_bgn=baseline_total,
            currency_code=currency_code,
            recommendation="none",
            money_saved_by_split_bgn=None,
            extra_travel_minutes=None,
        )

    store_ids = candidate_store_ids(offers, baselines, limit=candidate_limit)
    line_matrix = build_line_cost_matrix(
        shopping_list, store_ids, offers, baselines
    )
    combos = enumerate_store_combos(store_ids, max_stores=MAX_STORES_IN_SPLIT)

    plans: list[ShoppingPlan] = []
    for combo in combos:
        plan = build_shopping_plan(
            store_combo=combo,
            shopping_list=shopping_list,
            line_matrix=line_matrix,
            offers=offers,
            store_distance_m=store_distance_m,
        )
        plans.append(plan)

    ordered = sorted(plans, key=plan_sort_key)
    top = tuple(ordered[:top_plans])
    single_best = pick_best_single_plan(plans)
    split_best = pick_best_split_plan(plans)
    saved = money_saved_by_split(single_best, split_best)
    extra_eta = extra_travel_minutes(single_best, split_best)
    recommendation = recommend_plan_label(single_best, split_best, saved, extra_eta)

    return SplitComparisonResult(
        single_best=single_best,
        split_best=split_best,
        top_plans=top,
        baseline_cart_total_bgn=baseline_total,
        currency_code=currency_code,
        recommendation=recommendation,
        money_saved_by_split_bgn=saved,
        extra_travel_minutes=extra_eta,
    )
