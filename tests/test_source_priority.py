"""kolkostruva must win dedup ties over scraped/demo sources, price aside."""

from __future__ import annotations

from bg_brochure.db.search import dedupe_baselines, dedupe_offers, source_priority
from bg_brochure.models.offers import BaselinePrice, ProductOffer


def test_source_priority_ranks_kolkostruva_first() -> None:
    assert source_priority("kolkostruva_baseline") == 0
    assert source_priority("kolkostruva_promo") == 0
    assert source_priority("broshura_bg") == 1
    assert source_priority("brochure_pdf_ocr") == 1
    assert source_priority("inbox_json") == 2
    assert source_priority("fixture_promo") == 2
    assert source_priority(None) == 2


def test_dedupe_offers_prefers_kolkostruva_even_when_pricier() -> None:
    cheap_fake = ProductOffer(
        product_name="мляко",
        store_id="brand:Lidl",
        store_brand="Lidl",
        price_bgn=1.00,
        unit_metric="1 l",
        source="inbox_admin",
        confidence=0.95,
    )
    real_official = ProductOffer(
        product_name="мляко",
        store_id="brand:Lidl",
        store_brand="Lidl",
        price_bgn=2.11,
        unit_metric="1 l",
        source="kolkostruva_promo",
        confidence=0.90,
    )
    result = dedupe_offers([cheap_fake, real_official])
    assert len(result) == 1
    assert result[0].source == "kolkostruva_promo"
    assert result[0].price_bgn == 2.11


def test_dedupe_offers_falls_back_when_no_kolkostruva_row() -> None:
    """Chains kolkostruva doesn't cover (T-Market) still use their own source."""
    tmarket = ProductOffer(
        product_name="мляко",
        store_id="brand:T-Market",
        store_brand="T-Market",
        price_bgn=2.25,
        unit_metric="1 l",
        source="broshura_bg",
        confidence=0.9,
    )
    result = dedupe_offers([tmarket])
    assert len(result) == 1
    assert result[0].source == "broshura_bg"


def test_dedupe_offers_same_tier_keeps_cheapest() -> None:
    a = ProductOffer(
        product_name="мляко",
        store_id="brand:Lidl",
        store_brand="Lidl",
        price_bgn=2.50,
        unit_metric="1 l",
        source="broshura_bg",
    )
    b = ProductOffer(
        product_name="мляко",
        store_id="brand:Lidl",
        store_brand="Lidl",
        price_bgn=2.10,
        unit_metric="1 l",
        source="brochure_pdf",
    )
    result = dedupe_offers([a, b])
    assert len(result) == 1
    assert result[0].price_bgn == 2.10


def test_dedupe_baselines_prefers_kolkostruva() -> None:
    demo = BaselinePrice(
        product_name="мляко",
        price_bgn=2.55,
        unit_metric="1 l",
        source="fixture_baseline",
    )
    official = BaselinePrice(
        product_name="мляко",
        price_bgn=2.49,
        unit_metric="1 l",
        source="kolkostruva_baseline",
    )
    result = dedupe_baselines([demo, official])
    assert len(result) == 1
    assert result[0].source == "kolkostruva_baseline"
