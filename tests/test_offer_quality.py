"""Offer quality gates for release ranking."""

from __future__ import annotations

from bg_brochure.models.offers import ProductOffer
from bg_brochure.ranking.offer_quality import (
    filter_rankable_offers,
    is_rankable_product_title,
    offer_passes_quality_gate,
)


def test_junk_titles_blocked() -> None:
    assert not is_rankable_product_title("цена за бр.")
    assert not is_rankable_product_title("Акция")
    assert not is_rankable_product_title("S25-BG-KW30-LFT-FRANCE")
    assert is_rankable_product_title("Прясно мляко 3% 1 л")
    assert is_rankable_product_title("Samsung UE43DU7172")


def test_brochure_confidence_gate() -> None:
    good = ProductOffer(
        product_name="Прясно мляко 1 л",
        store_id="lidl",
        store_brand="Lidl",
        price_bgn=2.0,
        unit_metric="1 l",
        source="brochure_pdf",
        confidence=0.6,
    )
    low = ProductOffer(
        product_name="Прясно мляко 1 л",
        store_id="lidl",
        store_brand="Lidl",
        price_bgn=2.0,
        unit_metric="1 l",
        source="brochure_pdf",
        confidence=0.2,
    )
    assert offer_passes_quality_gate(good)
    assert not offer_passes_quality_gate(low)
    assert len(filter_rankable_offers([good, low])) == 1
