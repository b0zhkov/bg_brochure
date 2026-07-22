"""PDF brochure text heuristics + seller path mapping."""

from __future__ import annotations

from pathlib import Path

from bg_brochure.ingest.brochure_pdf import (
    hits_to_inbox_document,
    parse_offers_from_page_text,
    resolve_seller_from_path,
)


def test_resolve_seller_from_folder() -> None:
    path = Path("/tmp/data/brochures/raw/lidl/week30.pdf")
    assert resolve_seller_from_path(path) == "Lidl"
    assert resolve_seller_from_path(path, chain_override="technopolis") == "Technopolis"


def test_parse_offers_from_sample_text() -> None:
    page = """
    Промо седмица
    Прясно мляко 3% 1 л
    2,19 лв  2,79 лв
    Яйца M 10 бр 3,49
    https://lidl.bg
    """
    hits = parse_offers_from_page_text(page, page_number=1)
    assert len(hits) >= 1
    names = " ".join(h.product_name for h in hits).casefold()
    # At least one dairy/egg-ish or price-linked line
    assert any(h.price_bgn > 0 for h in hits)
    doc = hits_to_inbox_document(
        hits,
        seller_name="Lidl",
        pdf_path=Path("/tmp/lidl.pdf"),
    )
    assert doc["offers"]
    assert doc["offers"][0]["source"] == "brochure_pdf"
    assert doc["offers"][0]["seller_name"] == "Lidl"
    assert names  # silence unused if empty product names edge case
