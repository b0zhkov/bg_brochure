"""Brand filter parsing + compare mode classification."""

from __future__ import annotations

from bg_brochure.graph.classify import classify_mode
from bg_brochure.graph.normalize_list import (
    extract_item_filters,
    normalize_shopping_list,
)
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.ranking.pricing import offer_matches_item_filters
from bg_brochure.models.offers import ProductOffer


def test_brand_filter_parse_samo() -> None:
    cleaned, max_p, inches, brand = extract_item_filters("телевизор само Samsung до 900")
    assert brand == "samsung"
    assert max_p == 900.0
    assert "samsung" not in cleaned.casefold() or "телевизор" in cleaned.casefold()


def test_normalize_list_brand() -> None:
    items = normalize_shopping_list("само LG телевизор над 43")
    assert len(items) >= 1
    assert items[0].get("preferred_brand") == "lg"
    assert items[0].get("min_inches") == 43


def test_offer_brand_filter() -> None:
    item = ShoppingItem(name="телевизор", preferred_brand="samsung")
    samsung = ProductOffer(
        product_name="Телевизор Samsung UE43",
        store_id="a",
        store_brand="Zora",
        price_bgn=500,
        unit_metric="1 pcs",
    )
    lg = ProductOffer(
        product_name="Телевизор LG 43UR",
        store_id="b",
        store_brand="Zora",
        price_bgn=480,
        unit_metric="1 pcs",
    )
    assert offer_matches_item_filters(item, samsung)
    assert not offer_matches_item_filters(item, lg)


def test_classify_compare() -> None:
    assert classify_mode("сравни Samsung UE43 vs LG 43UR") == "compare"
    assert classify_mode("UE43 срещу 43UR78006") == "compare"
    assert classify_mode("раздели списъка") == "split"
    assert classify_mode("най-евтиното мляко") == "single"


def test_compare_split_fragments() -> None:
    items = normalize_shopping_list("сравни Samsung UE43DU7172 и LG 55UR78006")
    assert len(items) == 2
    names = " ".join(i["name"] for i in items).casefold()
    assert "samsung" in names or "ue43" in names
    assert "lg" in names or "55ur" in names
