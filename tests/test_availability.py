"""Tests for chain × city availability filtering (all retail domains)."""

from __future__ import annotations

from bg_brochure.geo.availability import (
    brand_available_in_city,
    brand_category,
    brands_available_in_city,
    clear_availability_cache,
    filter_offers_for_city,
    normalize_city_name,
)
from bg_brochure.models.offers import ProductOffer


def setup_function() -> None:
    clear_availability_cache()


def test_normalize_city_bg_and_en() -> None:
    assert normalize_city_name("пловдив") == "Plovdiv"
    assert normalize_city_name("Sofia") == "Sofia"
    assert normalize_city_name("  Varna ") == "Varna"


def test_fantastico_only_sofia_plovdiv() -> None:
    assert brand_available_in_city("Fantastico", "Sofia") is True
    assert brand_available_in_city("Fantastico", "Plovdiv") is True
    assert brand_available_in_city("Fantastico", "Varna") is False
    assert brand_available_in_city("Fantastico", "Burgas") is False


def test_penny_absent() -> None:
    assert brand_available_in_city("Penny", "Sofia") is False


def test_technopolis_nationwide() -> None:
    for city in ("Sofia", "Plovdiv", "Varna", "Burgas"):
        assert brand_available_in_city("Technopolis", city) is True


def test_extra_electronics_brands_listed() -> None:
    for brand in ("Technomarket", "Maxxmart", "Zora", "Technopolis"):
        assert brand_available_in_city(brand, "Plovdiv") is True
        assert brand_category(brand) == "electronics"
    # TeMax is Sofia/Varna only in the availability matrix
    assert brand_available_in_city("TeMax", "Sofia") is True
    assert brand_category("TeMax") == "electronics"


def test_hit_max_sofia_only() -> None:
    assert brand_available_in_city("HIT", "Sofia") is True
    assert brand_available_in_city("HIT", "Varna") is False


def test_cba_burgas_only() -> None:
    assert brand_available_in_city("CBA", "Burgas") is True
    assert brand_available_in_city("CBA", "Sofia") is False


def test_categories() -> None:
    assert brand_category("Lidl") == "food"
    assert brand_category("Technopolis") == "electronics"
    assert brand_category("Praktiker") == "diy"
    assert brand_category("JYSK") == "home"


def test_filter_offers_for_city_drops_unavailable() -> None:
    offers = [
        ProductOffer(
            product_name="мляко",
            store_id="brand:Fantastico",
            store_brand="Fantastico",
            price_bgn=2.0,
            unit_metric="1 l",
        ),
        ProductOffer(
            product_name="мляко",
            store_id="brand:Lidl",
            store_brand="Lidl",
            price_bgn=2.1,
            unit_metric="1 l",
        ),
        ProductOffer(
            product_name="TV",
            store_id="brand:Technopolis",
            store_brand="Technopolis",
            price_bgn=499.0,
            unit_metric="1 pcs",
        ),
    ]
    varna = filter_offers_for_city(offers, "Varna")
    brands = {offer.store_brand for offer in varna}
    assert brands == {"Lidl", "Technopolis"}
    assert "Fantastico" not in brands

    sofia = filter_offers_for_city(offers, "Sofia")
    sofia_brands = {offer.store_brand for offer in sofia}
    assert "Fantastico" in sofia_brands
    assert "Technopolis" in sofia_brands


def test_food_only_category_filter() -> None:
    offers = [
        ProductOffer(
            product_name="TV",
            store_id="brand:Technopolis",
            store_brand="Technopolis",
            price_bgn=499.0,
            unit_metric="1 pcs",
        ),
        ProductOffer(
            product_name="мляко",
            store_id="brand:Lidl",
            store_brand="Lidl",
            price_bgn=2.1,
            unit_metric="1 l",
        ),
    ]
    food_only = filter_offers_for_city(
        offers, "Sofia", categories=frozenset({"food"})
    )
    assert {o.store_brand for o in food_only} == {"Lidl"}


def test_no_city_means_no_geo_filter() -> None:
    offers = [
        ProductOffer(
            product_name="TV",
            store_id="brand:Technopolis",
            store_brand="Technopolis",
            price_bgn=499.0,
            unit_metric="1 pcs",
        ),
    ]
    assert len(filter_offers_for_city(offers, None)) == 1


def test_brands_in_plovdiv() -> None:
    brands = brands_available_in_city("Plovdiv")
    assert brands is not None
    assert "Fantastico" in brands
    assert "Technopolis" in brands
    assert "Lidl" in brands
