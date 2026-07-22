"""Offline tests for broshura product HTML extraction."""

from __future__ import annotations

from pathlib import Path

from bg_brochure.config import PROJECT_ROOT
from bg_brochure.constants import OFFICIAL_EUR_TO_BGN, SAMPLE_PRODUCT_HTML_RELATIVE_PATH
from bg_brochure.ingest.extract_product_page import extract_drafts_from_product_html
from bg_brochure.ingest.normalize import (
    parse_bgn_from_text,
    parse_list_price_bgn_from_text,
    parse_unit_metric_from_name,
)


def test_parse_bgn_from_text_prefers_lv() -> None:
    text = "цена от 0,45 € / 0,88 лв. вместо 1,20 €"
    assert parse_bgn_from_text(text) == 0.88


def test_parse_list_price_from_instead_of_eur() -> None:
    text = "цена от 0,45 € / 0,88 лв. вместо 1,20 €"
    expected = round(1.20 * OFFICIAL_EUR_TO_BGN, 2)
    assert parse_list_price_bgn_from_text(text) == expected


def test_parse_list_price_from_instead_of_bgn() -> None:
    text = "промо 1,99 лв вместо 2,49 лв"
    assert parse_list_price_bgn_from_text(text) == 2.49


def test_eur_only_jsonld_converts_to_bgn() -> None:
    from bg_brochure.ingest.extract_product_page import resolve_price_bgn

    offers = {"price": 1.0, "priceCurrency": "EUR"}
    # HTML without лв so conversion path is used
    amount, confidence = resolve_price_bgn(offers, html="<html></html>")
    assert amount == round(1.0 * OFFICIAL_EUR_TO_BGN, 2)
    assert confidence > 0


def test_parse_unit_metric_from_name() -> None:
    assert parse_unit_metric_from_name("Мляко 1 л") == "1 l"
    assert parse_unit_metric_from_name("Ориз 500 г") == "500 g"
    assert parse_unit_metric_from_name("Яйца 10 бр") == "pack of 10"
    assert parse_unit_metric_from_name("Eggs pack of 6") == "pack of 6"


def test_extract_product_html_fixture() -> None:
    path = PROJECT_ROOT / SAMPLE_PRODUCT_HTML_RELATIVE_PATH
    html = Path(path).read_text(encoding="utf-8")
    drafts = extract_drafts_from_product_html(html, product_id="43860473")
    assert len(drafts) == 1
    draft = drafts[0]
    assert draft.product_name.startswith("HELL")
    assert draft.external_id == "broshura:p:43860473"
    # Dual €/лв pair → BGN 0.88 (not JSON-LD 0.45)
    assert draft.price_bgn == 0.88
    assert draft.seller_name and "Kaufland" in draft.seller_name
    # "вместо 1,20 €" → list baseline higher than promo
    assert draft.list_price_bgn is not None
    assert draft.list_price_bgn > draft.price_bgn


def test_extract_defaults_valid_until_when_missing() -> None:
    html = """
    <html><head>
    <script type="application/ld+json">
    {
      "@type": "Product",
      "name": "Мляко 1 л",
      "offers": {
        "@type": "Offer",
        "price": 2.49,
        "priceCurrency": "BGN",
        "seller": {"@type": "Organization", "name": "Lidl"}
      }
    }
    </script>
    </head><body></body></html>
    """
    drafts = extract_drafts_from_product_html(html, product_id="999")
    assert len(drafts) == 1
    assert drafts[0].price_bgn == 2.49
    assert drafts[0].seller_name == "Lidl"
    assert drafts[0].valid_until is not None
    assert drafts[0].confidence <= 0.55


def test_is_grocery_seller() -> None:
    from bg_brochure.ingest.extract_product_page import is_grocery_seller

    assert is_grocery_seller("Kaufland хипермаркет")
    assert is_grocery_seller("Lidl")
    assert not is_grocery_seller("ЗОРА")
    assert not is_grocery_seller("COMO")
    assert not is_grocery_seller(None)


def test_product_ids_from_rss_and_sitemap_xml() -> None:
    from bg_brochure.ingest.discover_broshura import product_ids_from_html

    rss = """
    <rss><channel>
      <item><link>https://www.broshura.bg/p/111</link></item>
      <item><link>https://www.broshura.bg/p/222</link></item>
    </channel></rss>
    """
    assert product_ids_from_html(rss) == ["111", "222"]
    sitemap = """
    <urlset>
      <url><loc>https://www.broshura.bg/p/333</loc></url>
      <url><loc>https://www.broshura.bg/p/111</loc></url>
    </urlset>
    """
    assert product_ids_from_html(sitemap) == ["333", "111"]
