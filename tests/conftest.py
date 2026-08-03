"""Shared pytest fixtures for ranking tests."""

from __future__ import annotations

import os

import pytest

from bg_brochure.config import DOTENV_PATH, load_dotenv_file
from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.ranking.fixtures_loader import load_sample_catalog


def _bootstrap_test_database_url() -> None:
    """Point DATABASE_URL at the isolated test DB before any test connects.

    tests/test_db_integration.py's `seeded_catalog` fixture calls
    seed_sample_catalog(..., clear_existing=True) against whatever
    DATABASE_URL resolves to — with no separate test DB, a local `pytest`
    run reseeds fixture/demo rows into the real production catalog every
    time (this bit us during development). CI is unaffected: it sets
    DATABASE_URL directly via the workflow env and checks out no local
    .env file, so the guard below returns immediately there.
    """
    if os.environ.get("BG_BROCHURE_ALLOW_PROD_DB_IN_TESTS", "").strip().casefold() in {
        "1",
        "true",
        "yes",
    }:
        return

    load_dotenv_file()  # only fills keys not already set in os.environ
    test_url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if test_url:
        os.environ["DATABASE_URL"] = test_url
        return

    if not DOTENV_PATH.is_file():
        return  # CI (or any environment with no local .env) — trust DATABASE_URL as given

    pytest.exit(
        "TEST_DATABASE_URL is not set (see .env.example). Refusing to run "
        "the integration suite against your real DATABASE_URL, which would "
        "reseed fixture/demo rows into the production catalog. Start the "
        "isolated test DB (`docker compose --profile test up -d db-test`), "
        "add TEST_DATABASE_URL to .env, or set "
        "BG_BROCHURE_ALLOW_PROD_DB_IN_TESTS=1 to override deliberately.",
        returncode=1,
    )


_bootstrap_test_database_url()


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
