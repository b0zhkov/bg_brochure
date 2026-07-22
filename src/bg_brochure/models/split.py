"""Models for single-store vs split-list shopping plans."""

from __future__ import annotations

from dataclasses import dataclass

from bg_brochure.models.results import LineItemCost


@dataclass(frozen=True, slots=True)
class SplitAssignment:
    """Which store supplies one shopping-list item in a split plan."""

    item_name: str
    store_id: str
    store_brand: str
    line_total_bgn: float
    line: LineItemCost


@dataclass(frozen=True, slots=True)
class ShoppingPlan:
    """A complete or partial plan using one or two stores."""

    store_ids: tuple[str, ...]
    store_brands: tuple[str, ...]
    assignments: tuple[SplitAssignment, ...]
    total_bgn: float
    is_complete: bool
    missing_item_names: tuple[str, ...]
    distance_m: float | None
    eta_minutes: float | None
    plan_kind: str  # "single" | "split"


@dataclass(frozen=True, slots=True)
class SplitComparisonResult:
    """Best single-store plan vs best split plan (and top alternatives)."""

    single_best: ShoppingPlan | None
    split_best: ShoppingPlan | None
    top_plans: tuple[ShoppingPlan, ...]
    baseline_cart_total_bgn: float
    currency_code: str
    recommendation: str
    money_saved_by_split_bgn: float | None
    extra_travel_minutes: float | None
