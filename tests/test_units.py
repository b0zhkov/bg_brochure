"""Tests for unit metric parsing and base-unit conversion."""

from __future__ import annotations

import pytest

from bg_brochure.constants import (
    BASE_UNIT_GRAM,
    BASE_UNIT_MILLILITRE,
    BASE_UNIT_PIECE,
    GRAMS_PER_KILOGRAM,
    MILLILITRES_PER_LITRE,
)
from bg_brochure.errors import IncompatibleUnitError, InvalidUnitMetricError, UnknownUnitError
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.models.units import ParsedUnit
from bg_brochure.ranking.units import (
    line_quantity_in_base,
    normalize_product_name,
    parse_unit_metric,
    to_base_amount,
    unit_price_bgn,
)


def test_parse_unit_metric_for_1_5_kg_pack() -> None:
    parsed = parse_unit_metric("1.5 kg")
    expected_base = 1.5 * GRAMS_PER_KILOGRAM
    assert parsed.amount == 1.5
    assert parsed.unit_token == "kg"
    assert parsed.base_amount == expected_base
    assert parsed.base_unit == BASE_UNIT_GRAM


def test_parse_unit_metric_for_500_ml() -> None:
    parsed = parse_unit_metric("500 ml")
    assert parsed.base_amount == 500.0
    assert parsed.base_unit == BASE_UNIT_MILLILITRE


def test_parse_unit_metric_for_pack_of_6() -> None:
    parsed = parse_unit_metric("pack of 6")
    assert parsed.base_amount == 6.0
    assert parsed.base_unit == BASE_UNIT_PIECE
    assert parsed.unit_token == "pcs"


def test_parse_unit_metric_for_bulgarian_pieces() -> None:
    parsed = parse_unit_metric("12 бр")
    assert parsed.base_amount == 12.0
    assert parsed.base_unit == BASE_UNIT_PIECE


def test_parse_unit_metric_rejects_empty_string() -> None:
    with pytest.raises(InvalidUnitMetricError):
        parse_unit_metric("   ")


def test_parse_unit_metric_rejects_unknown_unit() -> None:
    with pytest.raises(UnknownUnitError):
        parse_unit_metric("2 boxes")


def test_to_base_amount_litres_to_millilitres() -> None:
    base_amount, base_unit = to_base_amount(2.0, "l")
    assert base_amount == 2.0 * MILLILITRES_PER_LITRE
    assert base_unit == BASE_UNIT_MILLILITRE


def test_unit_price_for_1_5kg_pack() -> None:
    package_price_bgn = 4.50
    unit_price = unit_price_bgn(package_price_bgn, "1.5 kg")
    expected_per_gram = package_price_bgn / (1.5 * GRAMS_PER_KILOGRAM)
    assert unit_price.base_unit == BASE_UNIT_GRAM
    assert unit_price.price_per_base_unit_bgn == pytest.approx(expected_per_gram)


def test_line_quantity_package_count_mode() -> None:
    item = ShoppingItem(name="ориз", quantity=2.0, preferred_unit=None)
    offer_unit = ParsedUnit(
        amount=1.0,
        unit_token="kg",
        base_amount=GRAMS_PER_KILOGRAM,
        base_unit=BASE_UNIT_GRAM,
    )
    needed = line_quantity_in_base(item, offer_unit)
    assert needed == 2.0 * GRAMS_PER_KILOGRAM


def test_line_quantity_ten_eggs_is_pieces_not_ten_packs() -> None:
    """\"10 яйца\" must not become 10 packs of 10 (100 eggs)."""
    item = ShoppingItem(name="яйца", quantity=10.0, preferred_unit=None)
    offer_unit = parse_unit_metric("pack of 10")
    needed = line_quantity_in_base(item, offer_unit)
    assert needed == 10.0  # pieces
    # One pack of 10 @ 3.69 BGN → line total 3.69
    from bg_brochure.ranking.pricing import line_total_for_priced_package

    _qty, line_total, _base, pack = line_total_for_priced_package(
        item, 3.69, "pack of 10"
    )
    assert line_total == pytest.approx(3.69)
    assert pack == 10.0


def test_ten_eggs_with_pack_of_six_buys_two_packs() -> None:
    from bg_brochure.ranking.pricing import line_total_for_priced_package

    item = ShoppingItem(name="яйца", quantity=10.0, preferred_unit="pcs")
    qty, line_total, base, pack = line_total_for_priced_package(
        item, 2.49, "pack of 6"
    )
    assert pack == 6.0
    assert base == BASE_UNIT_PIECE
    assert qty == 12.0  # 2 whole packs
    assert line_total == pytest.approx(4.98)


def test_product_name_matches_tv_substring() -> None:
    from bg_brochure.ranking.units import product_name_matches_query

    assert product_name_matches_query(
        "Телевизор Crown 43FB12AWF SMART TV", "телевизор"
    )
    assert not product_name_matches_query("мляко", "телевизор")


def test_product_name_milk_skips_yogurt_and_cheese() -> None:
    from bg_brochure.ranking.units import product_name_matches_query

    assert product_name_matches_query("Pilos Прясно мляко 3.6% 1 л", "мляко")
    assert not product_name_matches_query("Pilos Кисело мляко 400 г", "мляко")
    assert not product_name_matches_query(
        "ВЕДРАРЕ Сирене Дунавия от краве мляко", "мляко"
    )
    assert product_name_matches_query("Pilos Кисело мляко 400 г", "кисело мляко")


def test_product_name_milk_skips_abbreviated_yogurt_and_powder() -> None:
    """Reported bug: kolkostruva/retail data abbreviates «кисело» as «кис.»,
    which slipped past the full-word filter; and powdered milk (grams) is a
    different unit dimension than the liquid milk a bare query implies."""
    from bg_brochure.ranking.units import product_name_matches_query

    assert not product_name_matches_query("NN На хорото Кис.мляко 3,6% 400г", "мляко")
    assert not product_name_matches_query(
        "КИС МЛЯКО БЕЗ ЛАКТОЗА МАДЖАРОВ 3.6% 400Г", "мляко"
    )
    assert not product_name_matches_query(
        "Моравица Кашк.кр.мляко вак.~700", "мляко"
    )
    assert not product_name_matches_query("Мляко на прах 400г", "мляко")


def test_product_name_milk_skips_cosmetics_mentioning_milk() -> None:
    """Reported bug: milk-scented soap ranked as the "cheapest milk"."""
    from bg_brochure.ranking.units import product_name_matches_query

    assert not product_name_matches_query(
        "bevola твърд крем сапун мед мляко 150 г", "мляко"
    )
    assert not product_name_matches_query(
        "185Г ОБИК. БИСКВИТИ МЛЯКО К КАФЕ ROSHEN", "мляко"
    )


def test_product_name_coffee_skips_coffee_machine() -> None:
    """Reported bug: «кафе» query matched «Кафеавтомат …» (an appliance)."""
    from bg_brochure.ranking.units import product_name_matches_query

    assert product_name_matches_query("Lidl кафе 3 в 1", "кафе")
    assert product_name_matches_query("Кафе на зърна Lavazza 1кг", "кафе")
    assert not product_name_matches_query(
        "Кафеавтомат Philips EP5547/90 LatteGo", "кафе"
    )
    assert not product_name_matches_query("Kaufland Кафемашина Delonghi", "кафе")


def test_line_quantity_explicit_pack_mode() -> None:
    item = ShoppingItem(name="яйца", quantity=2.0, preferred_unit="pack")
    offer_unit = parse_unit_metric("pack of 10")
    needed = line_quantity_in_base(item, offer_unit)
    assert needed == 20.0  # two packs


def test_line_quantity_preferred_unit_mode() -> None:
    item = ShoppingItem(name="мляко", quantity=2.0, preferred_unit="l")
    offer_unit = parse_unit_metric("1 l")
    needed = line_quantity_in_base(item, offer_unit)
    assert needed == 2.0 * MILLILITRES_PER_LITRE


def test_line_quantity_rejects_incompatible_dimensions() -> None:
    item = ShoppingItem(name="мляко", quantity=1.0, preferred_unit="kg")
    offer_unit = parse_unit_metric("1 l")
    with pytest.raises(IncompatibleUnitError):
        line_quantity_in_base(item, offer_unit)


def test_normalize_product_name_collapses_whitespace_and_case() -> None:
    assert normalize_product_name("  Мляко  Прясно ") == normalize_product_name("мляко прясно")
