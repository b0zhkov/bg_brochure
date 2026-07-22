"""Shared pytest fixtures for ranking tests."""

from __future__ import annotations

import pytest

from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.ranking.fixtures_loader import load_sample_catalog


@pytest.fixture
def sample_shopping_list() -> list[ShoppingItem]:
    shopping_list, _offers, _baselines = load_sample_catalog()
    return shopping_list


@pytest.fixture
def sample_offers() -> list[ProductOffer]:
    _shopping_list, offers, _baselines = load_sample_catalog()
    return offers


@pytest.fixture
def sample_baselines() -> list[BaselinePrice]:
    _shopping_list, _offers, baselines = load_sample_catalog()
    return baselines


@pytest.fixture
def milk_item() -> ShoppingItem:
    return ShoppingItem(name="мляко", quantity=2.0, preferred_unit="l")


@pytest.fixture
def lidl_milk_offer() -> ProductOffer:
    return ProductOffer(
        product_name="мляко",
        store_id="lidl-demo-1",
        store_brand="Lidl",
        price_bgn=2.10,
        unit_metric="1 l",
        source="lidl_promo",
        confidence=0.95,
    )


@pytest.fixture
def milk_baseline() -> BaselinePrice:
    return BaselinePrice(
        product_name="мляко",
        price_bgn=2.80,
        unit_metric="1 l",
        source="ebag_baseline",
        confidence=0.9,
        last_seen_price=2.80,
    )
