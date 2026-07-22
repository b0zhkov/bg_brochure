"""Tests for brand inference and store identity resolution."""

from __future__ import annotations

from bg_brochure.models.offers import ProductOffer
from bg_brochure.ranking.brands import (
    collapse_offers_to_brand_stores,
    infer_brand_from_source,
    resolve_store_identity,
)


def test_infer_brand_from_source() -> None:
    assert infer_brand_from_source("lidl_promo") == "Lidl"
    assert infer_brand_from_source("broshura:kaufland") == "Kaufland"
    assert infer_brand_from_source("fantastico_promo") == "Fantastico"
    assert infer_brand_from_source("tmarket_promo") == "T-Market"
    assert infer_brand_from_source("hit_promo") == "HIT"
    assert infer_brand_from_source("inbox_json") is None


def test_resolve_city_wide_from_seller() -> None:
    store_id, brand = resolve_store_identity(
        specific_store_id=None,
        joined_brand=None,
        source="inbox_json",
        seller_name="Lidl",
    )
    assert brand == "Lidl"
    assert store_id == "brand:Lidl"


def test_resolve_from_joined_store() -> None:
    store_id, brand = resolve_store_identity(
        specific_store_id="lidl-demo-1",
        joined_brand="Lidl",
        source="lidl_promo",
        seller_name=None,
    )
    assert store_id == "lidl-demo-1"
    assert brand == "Lidl"


def test_collapse_merges_same_brand() -> None:
    offers = [
        ProductOffer(
            product_name="мляко",
            store_id="lidl-demo-1",
            store_brand="Lidl",
            price_bgn=2.10,
            unit_metric="1 l",
            source="lidl_promo",
            confidence=0.9,
        ),
        ProductOffer(
            product_name="мляко",
            store_id="city-wide",
            store_brand="unknown",
            price_bgn=1.99,
            unit_metric="1 l",
            source="inbox_json",
            confidence=0.9,
        ),
    ]
    # second offer has unknown brand — stays separate unless resolved first
    resolved = [
        ProductOffer(
            product_name=o.product_name,
            store_id=o.store_id,
            store_brand="Lidl" if o.price_bgn == 1.99 else o.store_brand,
            price_bgn=o.price_bgn,
            unit_metric=o.unit_metric,
            source=o.source,
            confidence=o.confidence,
        )
        for o in offers
    ]
    collapsed = collapse_offers_to_brand_stores(resolved)
    milk = [o for o in collapsed if o.product_name == "мляко"]
    assert len(milk) == 1
    assert milk[0].price_bgn == 1.99
    assert milk[0].store_brand == "Lidl"
