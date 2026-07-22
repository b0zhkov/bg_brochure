"""Tests for per-store basket totals."""

from __future__ import annotations

import pytest

from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.ranking.basket import compute_baseline_cart_total, compute_store_basket


def test_compute_store_basket_complete_list(
    sample_shopping_list: list[ShoppingItem],
    sample_offers: list[ProductOffer],
    sample_baselines: list[BaselinePrice],
) -> None:
    basket = compute_store_basket(
        shopping_list=sample_shopping_list,
        store_id="lidl-demo-1",
        offers=sample_offers,
        baselines=sample_baselines,
    )
    # milk 2*2.19 + eggs 3.69 + rice 2.90 (Lidl fixture after rebalance)
    expected_total = 2.0 * 2.19 + 3.69 + 2.90
    assert basket.is_complete is True
    assert basket.missing_item_names == tuple()
    assert basket.total_bgn == pytest.approx(expected_total)
    assert basket.store_brand == "Lidl"


def test_compute_store_basket_incomplete_when_item_missing(
    sample_shopping_list: list[ShoppingItem],
    sample_offers: list[ProductOffer],
    sample_baselines: list[BaselinePrice],
) -> None:
    # Billa fixture has milk + eggs only; rice falls back to baseline and still matches.
    # Use a store with no rice offer: rice still matches via baseline → complete via baseline.
    # For true incomplete, remove baseline for rice and use Billa.
    baselines_without_rice = [
        baseline
        for baseline in sample_baselines
        if baseline.product_name != "ориз"
    ]
    basket = compute_store_basket(
        shopping_list=sample_shopping_list,
        store_id="billa-sofia-1",
        offers=sample_offers,
        baselines=baselines_without_rice,
    )
    assert basket.is_complete is False
    assert "ориз" in basket.missing_item_names


def test_compute_baseline_cart_total(
    sample_shopping_list: list[ShoppingItem],
    sample_baselines: list[BaselinePrice],
) -> None:
    total = compute_baseline_cart_total(sample_shopping_list, sample_baselines)
    # milk 2*2.55 + eggs 4.20 + rice 3.20 (category baselines after rebalance)
    expected_total = 2.0 * 2.55 + 4.20 + 3.20
    assert total == pytest.approx(expected_total)
