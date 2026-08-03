"""Tests for single-store ranking and BGN savings."""

from __future__ import annotations

import pytest

from bg_brochure.constants import DEFAULT_TOP_N
from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.ranking.rank import rank_stores


def test_rank_stores_orders_by_total_and_prefers_complete(
    sample_shopping_list: list[ShoppingItem],
    sample_offers: list[ProductOffer],
    sample_baselines: list[BaselinePrice],
) -> None:
    result = rank_stores(
        shopping_list=sample_shopping_list,
        offers=sample_offers,
        baselines=sample_baselines,
        top_n=DEFAULT_TOP_N,
    )

    assert len(result.ranked_baskets) == DEFAULT_TOP_N
    # Multi-chain fixture: Kaufland is cheapest complete basket after rebalance
    assert result.best_store_id == "brand:Kaufland"
    assert result.best_store_brand == "Kaufland"
    assert result.best_total_bgn == pytest.approx(10.39)


def test_rank_stores_includes_baseline_only_chain() -> None:
    """A chain with only a regular price (no active promo) must still show
    up as a valid option — not be silently dropped from the ranking."""
    item = ShoppingItem(name="кафе", quantity=1.0, preferred_unit=None)
    offers = [
        ProductOffer(
            product_name="Кафе 3 в 1",
            store_id="brand:Lidl",
            store_brand="Lidl",
            price_bgn=1.20,
            unit_metric="1 pcs",
            source="kolkostruva_promo",
            confidence=0.9,
        ),
    ]
    baselines = [
        BaselinePrice(
            product_name="Кафемляно",
            price_bgn=3.50,
            unit_metric="1 pcs",
            source="kolkostruva_baseline",
            confidence=0.95,
            seller_name="Kaufland",
        ),
    ]
    result = rank_stores(shopping_list=[item], offers=offers, baselines=baselines)
    store_ids = {basket.store_id for basket in result.ranked_baskets}
    assert "brand:Lidl" in store_ids
    assert "brand:Kaufland" in store_ids

    kaufland = next(
        b for b in result.ranked_baskets if b.store_id == "brand:Kaufland"
    )
    assert kaufland.is_complete
    assert kaufland.total_bgn == pytest.approx(3.50)
    assert kaufland.line_items[0].source == "kolkostruva_baseline"


def test_rank_stores_baseline_only_chain_does_not_borrow_other_chain_price() -> None:
    """Kaufland's basket must use Kaufland's own baseline, not Lidl's cheaper
    one — a store's price should never be someone else's price in disguise."""
    item = ShoppingItem(name="кафе", quantity=1.0, preferred_unit=None)
    baselines = [
        BaselinePrice(
            product_name="Кафе мляно",
            price_bgn=2.00,
            unit_metric="1 pcs",
            source="kolkostruva_baseline",
            confidence=0.95,
            seller_name="Lidl",
        ),
        BaselinePrice(
            product_name="Кафе мляно",
            price_bgn=4.00,
            unit_metric="1 pcs",
            source="kolkostruva_baseline",
            confidence=0.95,
            seller_name="Kaufland",
        ),
    ]
    result = rank_stores(shopping_list=[item], offers=[], baselines=baselines)
    by_store = {b.store_id: b for b in result.ranked_baskets}
    assert by_store["brand:Lidl"].total_bgn == pytest.approx(2.00)
    assert by_store["brand:Kaufland"].total_bgn == pytest.approx(4.00)

    totals = [basket.total_bgn for basket in result.ranked_baskets]
    assert totals == sorted(totals)
    assert result.ranked_baskets[0].is_complete is True
    # Major chains must appear (not only Lidl / T-Market / Fantastico)
    brands = {b.store_brand for b in result.ranked_baskets}
    assert "Kaufland" in brands
    assert "Billa" in brands or "Lidl" in brands


def test_rank_stores_computes_savings_vs_baseline(
    sample_shopping_list: list[ShoppingItem],
    sample_offers: list[ProductOffer],
    sample_baselines: list[BaselinePrice],
) -> None:
    result = rank_stores(
        shopping_list=sample_shopping_list,
        offers=sample_offers,
        baselines=sample_baselines,
    )
    # Aligned baselines on best-store lines (not global category dump)
    assert result.best_store_brand == "Kaufland"
    assert result.best_total_bgn == pytest.approx(10.39)
    assert result.savings_bgn == pytest.approx(
        result.baseline_cart_total_bgn - result.best_total_bgn
    )
    assert result.savings_bgn > 0


def test_rank_stores_empty_when_no_offers(
    sample_shopping_list: list[ShoppingItem],
    sample_baselines: list[BaselinePrice],
) -> None:
    result = rank_stores(
        shopping_list=sample_shopping_list,
        offers=[],
        baselines=sample_baselines,
    )
    assert result.best_store_id is None
    assert result.ranked_baskets == tuple()


def test_rank_stores_respects_top_n(
    sample_shopping_list: list[ShoppingItem],
    sample_offers: list[ProductOffer],
    sample_baselines: list[BaselinePrice],
) -> None:
    top_n = 1
    result = rank_stores(
        shopping_list=sample_shopping_list,
        offers=sample_offers,
        baselines=sample_baselines,
        top_n=top_n,
    )
    assert len(result.ranked_baskets) == top_n


def test_incomplete_store_ranks_after_complete_stores() -> None:
    shopping_list = [
        ShoppingItem(name="мляко", quantity=1.0, preferred_unit="l"),
        ShoppingItem(name="ориз", quantity=1.0, preferred_unit="kg"),
    ]
    offers = [
        ProductOffer(
            product_name="мляко",
            store_id="cheap-incomplete",
            store_brand="Cheap",
            price_bgn=1.00,
            unit_metric="1 l",
            source="promo",
            confidence=0.9,
        ),
        ProductOffer(
            product_name="мляко",
            store_id="full-store",
            store_brand="Full",
            price_bgn=2.00,
            unit_metric="1 l",
            source="promo",
            confidence=0.9,
        ),
        ProductOffer(
            product_name="ориз",
            store_id="full-store",
            store_brand="Full",
            price_bgn=3.00,
            unit_metric="1 kg",
            source="promo",
            confidence=0.9,
        ),
    ]
    baselines: list[BaselinePrice] = []
    result = rank_stores(shopping_list, offers, baselines, top_n=2)
    assert result.best_store_id == "brand:Full"
    assert result.best_store_brand == "Full"
    assert result.ranked_baskets[0].is_complete is True
    assert result.ranked_baskets[1].store_id == "brand:Cheap"
    assert result.ranked_baskets[1].is_complete is False
