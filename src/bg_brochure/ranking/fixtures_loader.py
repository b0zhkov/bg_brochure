"""Load sample shopping lists, offers, and baselines from JSON fixtures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from bg_brochure.constants import DEFAULT_ITEM_QUANTITY, MIN_CONFIDENCE_DEFAULT, SOURCE_UNKNOWN
from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.shopping import ShoppingItem

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_FIXTURE_PATH = PROJECT_ROOT / "data" / "fixtures" / "sample_offers.json"


def load_fixture_document(path: Path | None = None) -> dict[str, Any]:
    """Read and parse a fixture JSON document from disk."""
    fixture_path = path if path is not None else DEFAULT_FIXTURE_PATH
    raw_text = fixture_path.read_text(encoding="utf-8")
    return json.loads(raw_text)


def shopping_items_from_document(document: dict[str, Any]) -> list[ShoppingItem]:
    """Build ShoppingItem models from a fixture document."""
    items: list[ShoppingItem] = []
    for raw_item in document.get("shopping_list", []):
        item = ShoppingItem(
            name=raw_item["name"],
            quantity=float(raw_item.get("quantity", DEFAULT_ITEM_QUANTITY)),
            preferred_unit=raw_item.get("preferred_unit"),
        )
        items.append(item)
    return items


def offers_from_document(document: dict[str, Any]) -> list[ProductOffer]:
    """Build ProductOffer models from a fixture document."""
    offers: list[ProductOffer] = []
    for raw_offer in document.get("offers", []):
        offer = ProductOffer(
            product_name=raw_offer["product_name"],
            store_id=raw_offer["store_id"],
            store_brand=raw_offer["store_brand"],
            price_bgn=float(raw_offer["price_bgn"]),
            unit_metric=raw_offer["unit_metric"],
            source=raw_offer.get("source", SOURCE_UNKNOWN),
            confidence=float(raw_offer.get("confidence", MIN_CONFIDENCE_DEFAULT)),
        )
        offers.append(offer)
    return offers


def baselines_from_document(document: dict[str, Any]) -> list[BaselinePrice]:
    """Build BaselinePrice models from a fixture document."""
    baselines: list[BaselinePrice] = []
    for raw_baseline in document.get("baselines", []):
        last_seen = raw_baseline.get("last_seen_price")
        baseline = BaselinePrice(
            product_name=raw_baseline["product_name"],
            price_bgn=float(raw_baseline["price_bgn"]),
            unit_metric=raw_baseline["unit_metric"],
            source=raw_baseline.get("source", SOURCE_UNKNOWN),
            confidence=float(raw_baseline.get("confidence", MIN_CONFIDENCE_DEFAULT)),
            last_seen_price=float(last_seen) if last_seen is not None else None,
        )
        baselines.append(baseline)
    return baselines


def load_sample_catalog(
    path: Path | None = None,
) -> tuple[list[ShoppingItem], list[ProductOffer], list[BaselinePrice]]:
    """Load shopping list, offers, and baselines from the sample fixture."""
    document = load_fixture_document(path)
    shopping_list = shopping_items_from_document(document)
    offers = offers_from_document(document)
    baselines = baselines_from_document(document)
    return shopping_list, offers, baselines
