"""Tests for promo-vs-baseline line pricing."""

from __future__ import annotations

import pytest

from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.ranking.pricing import (
    effective_line_cost,
    offer_source_preference,
    select_baseline_for_item,
    select_baseline_for_store_item,
    select_best_offer_for_item,
)


def test_select_best_offer_picks_lowest_unit_price() -> None:
    item = ShoppingItem(name="мляко", quantity=1.0, preferred_unit="l")
    cheaper = ProductOffer(
        product_name="мляко",
        store_id="store-a",
        store_brand="A",
        price_bgn=2.00,
        unit_metric="1 l",
        source="promo_a",
        confidence=0.9,
    )
    pricier = ProductOffer(
        product_name="мляко",
        store_id="store-a",
        store_brand="A",
        price_bgn=2.50,
        unit_metric="1 l",
        source="promo_b",
        confidence=0.9,
    )
    selected = select_best_offer_for_item(item, [pricier, cheaper])
    assert selected is not None
    assert selected.price_bgn == 2.00


def test_offer_source_preference_ranks_kolkostruva_first() -> None:
    assert offer_source_preference("kolkostruva_promo") == 0
    assert offer_source_preference("broshura_bg") == 1
    assert offer_source_preference("inbox_json") == 2
    assert offer_source_preference("fixture_promo") == 4


def test_select_best_offer_prefers_kolkostruva_over_cheaper_demo_row() -> None:
    """kolkostruva is the primary source: it wins even when a demo/inbox row
    at the same store is cheaper — real government data beats a fake price."""
    item = ShoppingItem(name="мляко", quantity=1.0, preferred_unit="l")
    fake_cheap = ProductOffer(
        product_name="тестово мляко admin 1л",
        store_id="brand:Lidl",
        store_brand="Lidl",
        price_bgn=1.00,
        unit_metric="1 l",
        source="inbox_admin",
        confidence=0.95,
    )
    official = ProductOffer(
        product_name="Прясно мляко 1.5%",
        store_id="brand:Lidl",
        store_brand="Lidl",
        price_bgn=2.11,
        unit_metric="1 l",
        source="kolkostruva_promo",
        confidence=0.90,
    )
    selected = select_best_offer_for_item(item, [fake_cheap, official])
    assert selected is not None
    assert selected.source == "kolkostruva_promo"
    assert selected.price_bgn == 2.11


def test_select_best_offer_falls_back_when_no_kolkostruva_row() -> None:
    """Chains kolkostruva doesn't cover (e.g. T-Market) still rank normally."""
    item = ShoppingItem(name="мляко", quantity=1.0, preferred_unit="l")
    tmarket = ProductOffer(
        product_name="T-Market Прясно мляко 3% 1 л",
        store_id="brand:T-Market",
        store_brand="T-Market",
        price_bgn=2.25,
        unit_metric="1 l",
        source="broshura_bg",
        confidence=0.9,
    )
    selected = select_best_offer_for_item(item, [tmarket])
    assert selected is not None
    assert selected.source == "broshura_bg"


def test_select_best_offer_returns_none_when_no_name_match() -> None:
    item = ShoppingItem(name="кафе")
    offer = ProductOffer(
        product_name="мляко",
        store_id="store-a",
        store_brand="A",
        price_bgn=2.00,
        unit_metric="1 l",
    )
    assert select_best_offer_for_item(item, [offer]) is None


def test_select_best_offer_matches_tv_title_substring() -> None:
    item = ShoppingItem(name="телевизор", quantity=1.0)
    offer = ProductOffer(
        product_name="Телевизор Crown 43FB12AWF SMART TV , 43 inch",
        store_id="brand:Zora",
        store_brand="Zora",
        price_bgn=312.92,
        unit_metric="1 pcs",
        source="broshura_bg",
        confidence=0.8,
    )
    selected = select_best_offer_for_item(item, [offer])
    assert selected is not None
    assert "Crown" in (selected.product_name or "")


def test_select_best_offer_respects_budget_and_min_inches() -> None:
    item = ShoppingItem(
        name="телевизор",
        quantity=1.0,
        max_price_bgn=500.0,
        min_inches=43,
    )
    small_cheap = ProductOffer(
        product_name="Телевизор Crown 32 inch LED",
        store_id="brand:Zora",
        store_brand="Zora",
        price_bgn=234.0,
        unit_metric="1 pcs",
        source="broshura_bg",
        confidence=0.8,
    )
    big_ok = ProductOffer(
        product_name="Телевизор Samsung 43 inch LED",
        store_id="brand:Zora",
        store_brand="Zora",
        price_bgn=499.0,
        unit_metric="1 pcs",
        source="broshura_bg",
        confidence=0.9,
    )
    big_over = ProductOffer(
        product_name="Телевизор LG 55 inch LED",
        store_id="brand:Zora",
        store_brand="Zora",
        price_bgn=900.0,
        unit_metric="1 pcs",
        source="broshura_bg",
        confidence=0.9,
    )
    selected = select_best_offer_for_item(item, [small_cheap, big_ok, big_over])
    assert selected is not None
    assert "43" in selected.product_name
    assert selected.price_bgn == 499.0


def test_median_deep_discount_drops_outlier() -> None:
    from bg_brochure.ranking.pricing import drop_median_deep_discount_outliers

    # Same staple title family — outlier drop applies
    offers = [
        ProductOffer(
            product_name="мляко",
            store_id="a",
            store_brand="A",
            price_bgn=price,
            unit_metric="1 l",
        )
        for price in (0.50, 2.00, 2.10, 2.20, 2.05)
    ]
    kept = drop_median_deep_discount_outliers(offers, query="мляко")
    prices = {o.price_bgn for o in kept}
    assert 0.50 not in prices
    assert 2.00 in prices


def test_median_does_not_drop_mixed_tv_models() -> None:
    """32″ and 65″ TVs must not be median-filtered against each other."""
    from bg_brochure.ranking.pricing import drop_median_deep_discount_outliers

    offers = [
        ProductOffer(
            product_name="Телевизор Crown 32FB02AWH 32 inch",
            store_id="z",
            store_brand="Zora",
            price_bgn=234.69,
            unit_metric="1 pcs",
            source="broshura_bg",
        ),
        ProductOffer(
            product_name="Телевизор Samsung UE65U8072 65 inch",
            store_id="z",
            store_brand="Zora",
            price_bgn=860.55,
            unit_metric="1 pcs",
            source="broshura_bg",
        ),
        ProductOffer(
            product_name="Телевизор LG OLED55C51LA 55 inch",
            store_id="z",
            store_brand="Zora",
            price_bgn=1869.42,
            unit_metric="1 pcs",
            source="broshura_bg",
        ),
    ]
    kept = drop_median_deep_discount_outliers(offers, query="телевизор")
    assert any(o.price_bgn < 300 for o in kept)


def test_store_uses_own_promo_not_unrelated_baseline() -> None:
    """Maxxmart Hisense must not be priced with a Philips list baseline."""
    item = ShoppingItem(name="телевизор", quantity=1.0)
    hisense = ProductOffer(
        product_name='Телевизор Hisense 43A6K 43" 4K',
        store_id="brand:Maxxmart",
        store_brand="Maxxmart",
        price_bgn=449.0,
        unit_metric="1 pcs",
        source="inbox_json",
        confidence=0.9,
    )
    philips_list = BaselinePrice(
        product_name="Телевизор Philips 32PHS6050/12 , 32 inch",
        price_bgn=312.91,
        unit_metric="1 pcs",
        source="broshura_list_price",
        confidence=0.7,
    )
    line = effective_line_cost(item, hisense, philips_list)
    assert line.is_matched
    assert line.line_total_bgn == pytest.approx(449.0)
    assert "Hisense" in (line.chosen_product_name or "")
    assert line.store_brand == "Maxxmart"
    # Unrelated baseline must not invent fake savings
    assert line.savings_bgn == pytest.approx(0.0)


def test_pack6_beats_pack10_on_unit_price() -> None:
    """Lower BGN/egg wins when selecting among pack sizes."""
    pack10 = ProductOffer(
        product_name="яйца",
        store_id="brand:T-Market",
        store_brand="T-Market",
        price_bgn=3.69,  # 0.369 / egg
        unit_metric="pack of 10",
        source="inbox",
        confidence=0.9,
    )
    pack6 = ProductOffer(
        product_name="яйца M размер",
        store_id="brand:Lidl",
        store_brand="Lidl",
        price_bgn=1.98,  # 0.33 / egg — better unit price
        unit_metric="pack of 6",
        source="inbox",
        confidence=0.9,
    )
    from bg_brochure.ranking.pricing import offer_unit_price_sort_key

    assert offer_unit_price_sort_key(pack6) < offer_unit_price_sort_key(pack10)
    # 10 eggs needs ceil(10/6)=2 packs of 6 → 3.96 sticker vs one 10-pack 3.69
    item = ShoppingItem(name="яйца", quantity=10.0, preferred_unit="pcs")
    from bg_brochure.ranking.pricing import line_total_for_priced_package

    _q, total6, _b, _p = line_total_for_priced_package(item, 1.98, "pack of 6")
    _q, total10, _b, _p = line_total_for_priced_package(item, 3.69, "pack of 10")
    assert total6 == pytest.approx(3.96)
    assert total10 == pytest.approx(3.69)


def test_effective_line_cost_uses_cheaper_promo(
    milk_item: ShoppingItem,
    lidl_milk_offer: ProductOffer,
    milk_baseline: BaselinePrice,
) -> None:
    line = effective_line_cost(milk_item, lidl_milk_offer, milk_baseline)
    expected_line_total = 2.0 * 2.10
    expected_baseline_total = 2.0 * 2.80
    assert line.is_matched is True
    assert line.line_total_bgn == pytest.approx(expected_line_total)
    assert line.baseline_line_total_bgn == pytest.approx(expected_baseline_total)
    assert line.savings_bgn == pytest.approx(expected_baseline_total - expected_line_total)
    assert line.source == "lidl_promo"


def test_effective_line_cost_keeps_store_promo_even_if_above_baseline() -> None:
    """Store ranking must show what that store charges, not swap in a baseline."""
    item = ShoppingItem(name="мляко", quantity=1.0, preferred_unit="l")
    expensive_promo = ProductOffer(
        product_name="мляко",
        store_id="store-a",
        store_brand="A",
        price_bgn=3.50,
        unit_metric="1 l",
        source="bad_promo",
        confidence=0.8,
    )
    baseline = BaselinePrice(
        product_name="мляко",
        price_bgn=2.80,
        unit_metric="1 l",
        source="ebag_baseline",
        confidence=0.9,
    )
    line = effective_line_cost(item, expensive_promo, baseline)
    assert line.line_total_bgn == pytest.approx(3.50)
    assert line.source == "bad_promo"
    assert line.store_brand == "A"
    # Savings floor at 0 when promo is above aligned baseline
    assert line.savings_bgn == pytest.approx(0.0)
    assert line.baseline_line_total_bgn == pytest.approx(2.80)


def test_effective_line_cost_promo_only() -> None:
    item = ShoppingItem(name="яйца", quantity=10.0, preferred_unit="pcs")
    offer = ProductOffer(
        product_name="яйца",
        store_id="store-a",
        store_brand="A",
        price_bgn=3.80,
        unit_metric="pack of 10",
        source="promo",
        confidence=0.9,
    )
    line = effective_line_cost(item, offer, baseline=None)
    assert line.is_matched is True
    assert line.line_total_bgn == pytest.approx(3.80)
    assert line.savings_bgn == pytest.approx(0.0)


def test_effective_line_cost_baseline_only() -> None:
    item = ShoppingItem(name="ориз", quantity=1.0, preferred_unit="kg")
    baseline = BaselinePrice(
        product_name="ориз",
        price_bgn=3.20,
        unit_metric="1 kg",
        source="ebag_baseline",
        confidence=0.9,
    )
    line = effective_line_cost(item, offer=None, baseline=baseline)
    assert line.is_matched is True
    assert line.line_total_bgn == pytest.approx(3.20)


def test_effective_line_cost_unmatched() -> None:
    item = ShoppingItem(name="неизвестен продукт")
    line = effective_line_cost(item, offer=None, baseline=None)
    assert line.is_matched is False
    assert line.line_total_bgn == 0.0


def test_select_baseline_for_item_matches_name() -> None:
    item = ShoppingItem(name="Мляко")
    baseline = BaselinePrice(
        product_name="мляко",
        price_bgn=2.80,
        unit_metric="1 l",
    )
    selected = select_baseline_for_item(item, [baseline])
    assert selected is not None
    assert selected.price_bgn == 2.80


def test_effective_line_cost_skips_incompatible_unit_baseline_instead_of_crashing() -> None:
    """A genuine name match with an incompatible unit dimension (e.g. dry
    milk powder in grams vs a "2 l milk" request) must be treated as
    non-priceable, not raise and crash the whole quote."""
    item = ShoppingItem(name="мляко", quantity=2.0, preferred_unit="l")
    incompatible = BaselinePrice(
        product_name="Мляко на прах",
        price_bgn=5.00,
        unit_metric="400 g",
    )
    line = effective_line_cost(item, offer=None, baseline=incompatible)
    assert line.is_matched is False


def test_select_baseline_for_store_item_prefers_own_chain() -> None:
    item = ShoppingItem(name="мляко")
    lidl = BaselinePrice(
        product_name="мляко",
        price_bgn=2.00,
        unit_metric="1 l",
        seller_name="Lidl",
    )
    kaufland = BaselinePrice(
        product_name="мляко",
        price_bgn=4.00,
        unit_metric="1 l",
        seller_name="Kaufland",
    )
    selected = select_baseline_for_store_item(item, [lidl, kaufland], "Kaufland")
    assert selected is not None
    assert selected.price_bgn == 4.00


def test_select_baseline_for_store_item_falls_back_to_unattributed() -> None:
    item = ShoppingItem(name="мляко")
    generic = BaselinePrice(product_name="мляко", price_bgn=2.50, unit_metric="1 l")
    selected = select_baseline_for_store_item(item, [generic], "T-Market")
    assert selected is not None
    assert selected.price_bgn == 2.50
