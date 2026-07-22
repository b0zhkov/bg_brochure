"""Tests for package-price credibility (food + tech)."""

from __future__ import annotations

from bg_brochure.constants import OFFICIAL_EUR_TO_BGN
from bg_brochure.ingest.price_sanity import (
    apply_sanity_to_draft,
    detect_product_category,
    detect_tv_inches,
    evaluate_price_sanity,
    is_price_credible,
)
from bg_brochure.ingest.models import IngestOfferDraft
from datetime import datetime, timezone


def test_detect_tv_and_inches() -> None:
    name = "Телевизор Samsung QE65Q8FAAUXXH , 163 см, 65 inch, QLED"
    assert detect_product_category(name) == "tv"
    assert detect_tv_inches(name) == 65


def test_reject_absurd_65_qled() -> None:
    name = "Телевизор Samsung QE65Q8FAAUXXH , 163 см, 3840x2160 UHD-4K , 65 inch, QLED"
    result = evaluate_price_sanity(name, 251.72, allow_eur_reinterpret=False)
    assert not result.ok
    assert result.action == "reject"


def test_eur_as_bgn_reinterpret_for_plausible_tv() -> None:
    """EUR amount mislabeled as BGN can be rescued when conversion is credible."""
    # 43" LED floor 250; 150 BGN too low, 150 EUR → ~293 BGN OK
    name = "Телевизор Philips 43PUS7810/12 , 43 inch, LED"
    result = evaluate_price_sanity(name, 150.0, allow_eur_reinterpret=True)
    assert result.ok
    assert result.action == "convert_eur"
    assert abs(result.price_bgn - round(150.0 * OFFICIAL_EUR_TO_BGN, 2)) < 0.02


def test_accept_plausible_43_tv() -> None:
    name = 'Телевизор Samsung UE43DU7172UXXH LED 43"'
    assert is_price_credible(name, 499.0)


def test_reject_oled_too_cheap_even_after_convert() -> None:
    # 955 BGN fails OLED floor; 955 EUR → ~1868 may pass 55" OLED floor 1800
    name = "Телевизор LG OLED55C51LA , 55 inch, OLED"
    as_bgn = evaluate_price_sanity(name, 955.0, allow_eur_reinterpret=False)
    assert not as_bgn.ok
    converted = evaluate_price_sanity(name, 955.0, allow_eur_reinterpret=True)
    assert converted.ok
    assert converted.action == "convert_eur"
    assert converted.price_bgn > 1800


def test_milk_bounds() -> None:
    assert is_price_credible("мляко прясно 1 л", 1.99, unit_metric="1 l")
    assert not is_price_credible("мляко прясно 1 л", 0.05, unit_metric="1 l")
    assert not is_price_credible("мляко прясно 1 л", 80.0, unit_metric="1 l")


def test_eggs_bounds() -> None:
    assert is_price_credible("яйца M 10 бр", 3.69, unit_metric="pack of 10")
    assert not is_price_credible("яйца", 0.01)


def test_deep_discount_electronics_rejected() -> None:
    name = "Лаптоп Lenovo IdeaPad 15"
    result = evaluate_price_sanity(
        name,
        price_bgn=200.0,
        list_price_bgn=2000.0,
        allow_eur_reinterpret=False,
    )
    # 200 is also below laptop floor 250
    assert not result.ok


def test_apply_sanity_to_draft_rejects() -> None:
    draft = IngestOfferDraft(
        external_id="t:1",
        product_name="Телевизор Samsung QE65Q8FAAUXXH 65 inch QLED",
        price_bgn=251.72,
        unit_metric="1 pcs",
        valid_until=datetime.now(timezone.utc),
        source="test",
        confidence=0.55,
        seller_name="Zora",
    )
    assert apply_sanity_to_draft(draft) is None


def test_apply_sanity_to_draft_converts() -> None:
    draft = IngestOfferDraft(
        external_id="t:2",
        product_name="Телевизор Philips 43 inch LED",
        price_bgn=150.0,
        unit_metric="1 pcs",
        valid_until=datetime.now(timezone.utc),
        source="test",
        confidence=0.8,
        seller_name="Zora",
    )
    fixed = apply_sanity_to_draft(draft)
    assert fixed is not None
    assert fixed.price_bgn > 280
    assert fixed.confidence <= 0.45
