"""Unit tests for the split-list optimizer."""

from __future__ import annotations

import pytest

from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.models.split import ShoppingPlan
from bg_brochure.ranking.split import (
    enumerate_store_combos,
    optimize_split_list,
    recommend_plan_label,
)


def _offer(
    name: str,
    store_id: str,
    brand: str,
    price: float,
    unit: str = "1 l",
) -> ProductOffer:
    return ProductOffer(
        product_name=name,
        store_id=store_id,
        store_brand=brand,
        price_bgn=price,
        unit_metric=unit,
        source="test",
        confidence=1.0,
    )


def test_enumerate_store_combos_sizes() -> None:
    combos = enumerate_store_combos(["a", "b", "c"], max_stores=2)
    assert ("a",) in combos
    assert ("a", "b") in combos
    assert ("a", "b", "c") not in combos


def test_split_cheaper_than_single_when_items_split() -> None:
    """Milk cheap at A, rice cheap at B → split beats either alone for both items."""
    shopping_list = [
        ShoppingItem(name="мляко", quantity=1.0, preferred_unit="l"),
        ShoppingItem(name="ориз", quantity=1.0, preferred_unit="kg"),
    ]
    offers = [
        _offer("мляко", "store-a", "A", 1.00, "1 l"),
        _offer("ориз", "store-a", "A", 5.00, "1 kg"),
        _offer("мляко", "store-b", "B", 4.00, "1 l"),
        _offer("ориз", "store-b", "B", 1.00, "1 kg"),
    ]
    # Baselines above all promos so effective_line_cost keeps store prices.
    baselines = [
        BaselinePrice(
            product_name="мляко",
            price_bgn=10.00,
            unit_metric="1 l",
            source="base",
            confidence=1.0,
        ),
        BaselinePrice(
            product_name="ориз",
            price_bgn=10.00,
            unit_metric="1 kg",
            source="base",
            confidence=1.0,
        ),
    ]
    result = optimize_split_list(shopping_list, offers, baselines)
    assert result.single_best is not None
    assert result.split_best is not None
    assert result.single_best.is_complete
    assert result.split_best.is_complete
    # Best single: A (1+5=6) or B (4+1=5) → 5
    assert result.single_best.total_bgn == pytest.approx(5.0)
    # Split: milk@A 1 + rice@B 1 = 2
    assert result.split_best.total_bgn == pytest.approx(2.0)
    assert result.money_saved_by_split_bgn == pytest.approx(3.0)
    assert result.recommendation == "split_if_worth_travel"


def test_split_with_travel_map() -> None:
    shopping_list = [
        ShoppingItem(name="мляко", quantity=1.0, preferred_unit="l"),
        ShoppingItem(name="ориз", quantity=1.0, preferred_unit="kg"),
    ]
    offers = [
        _offer("мляко", "store-a", "A", 1.00, "1 l"),
        _offer("ориз", "store-a", "A", 5.00, "1 kg"),
        _offer("мляко", "store-b", "B", 4.00, "1 l"),
        _offer("ориз", "store-b", "B", 1.00, "1 kg"),
    ]
    baselines: list[BaselinePrice] = []
    distances = {"store-a": 500.0, "store-b": 1000.0}
    result = optimize_split_list(
        shopping_list,
        offers,
        baselines,
        store_distance_m=distances,
    )
    assert result.split_best is not None
    assert result.split_best.distance_m == pytest.approx(1500.0)
    assert result.split_best.eta_minutes is not None
    assert result.extra_travel_minutes is not None


def test_recommend_single_when_no_savings() -> None:
    label = recommend_plan_label(single=None, split=None, money_saved=None)
    assert label == "none"


def test_recommend_split_when_savings_beat_travel_cost() -> None:
    """20 BGN saved for 5 extra minutes is decisively worth it."""
    single = ShoppingPlan(
        store_ids=("a",),
        store_brands=("A",),
        assignments=(),
        total_bgn=30.0,
        is_complete=True,
        missing_item_names=(),
        distance_m=500.0,
        eta_minutes=5.0,
        plan_kind="single",
    )
    split = ShoppingPlan(
        store_ids=("a", "b"),
        store_brands=("A", "B"),
        assignments=(),
        total_bgn=10.0,
        is_complete=True,
        missing_item_names=(),
        distance_m=1500.0,
        eta_minutes=10.0,
        plan_kind="split",
    )
    label = recommend_plan_label(
        single, split, money_saved=20.0, extra_travel_minutes=5.0
    )
    assert label == "split"


def test_recommend_single_when_travel_cost_beats_savings() -> None:
    """0.10 BGN saved for 40 extra minutes is not worth the trip."""
    single = ShoppingPlan(
        store_ids=("a",),
        store_brands=("A",),
        assignments=(),
        total_bgn=10.10,
        is_complete=True,
        missing_item_names=(),
        distance_m=500.0,
        eta_minutes=5.0,
        plan_kind="single",
    )
    split = ShoppingPlan(
        store_ids=("a", "b"),
        store_brands=("A", "B"),
        assignments=(),
        total_bgn=10.00,
        is_complete=True,
        missing_item_names=(),
        distance_m=5000.0,
        eta_minutes=45.0,
        plan_kind="split",
    )
    label = recommend_plan_label(
        single, split, money_saved=0.10, extra_travel_minutes=40.0
    )
    assert label == "single"
