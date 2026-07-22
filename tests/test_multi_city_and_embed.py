"""Integration: multi-city stores + local embeddings (skip if deps/DB missing)."""

from __future__ import annotations

import json

import pytest

from bg_brochure.cli.embed_cli import run_embed_cli
from bg_brochure.cli.nearby_cli import run_nearby_cli
from bg_brochure.cli.seed_cli import run_seed_cli
from bg_brochure.cli.stores_seed_cli import run_stores_seed_cli
from bg_brochure.config import PROJECT_ROOT, get_database_url
from bg_brochure.constants import (
    BURGAS_CENTER_LAT,
    BURGAS_CENTER_LON,
    EXIT_OK,
    PLOVDIV_CENTER_LAT,
    PLOVDIV_CENTER_LON,
    SAMPLE_STORE_LOCATIONS_MULTI_CITY_RELATIVE_PATH,
    VARNA_CENTER_LAT,
    VARNA_CENTER_LON,
)
from bg_brochure.db.connection import connection_context


def postgres_ready() -> bool:
    try:
        with connection_context() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 AS ok")
                return cursor.fetchone() is not None
    except Exception:
        return False


def sentence_transformers_ready() -> bool:
    try:
        import sentence_transformers  # noqa: F401

        return True
    except ImportError:
        return False


pytestmark = pytest.mark.skipif(
    not postgres_ready(),
    reason=f"Postgres not reachable at {get_database_url()}",
)


@pytest.fixture
def multi_city_seeded() -> None:
    sample = PROJECT_ROOT / SAMPLE_STORE_LOCATIONS_MULTI_CITY_RELATIVE_PATH
    assert run_seed_cli(["--format", "json"]) == EXIT_OK
    assert (
        run_stores_seed_cli(["--from-json", str(sample), "--format", "json"])
        == EXIT_OK
    )


def test_stores_exist_for_four_cities(multi_city_seeded: None) -> None:
    with connection_context() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT city, COUNT(*) AS n FROM stores GROUP BY city ORDER BY city"
            )
            rows = cursor.fetchall()
    cities = {row["city"]: int(row["n"]) for row in rows}
    for name in ("Sofia", "Plovdiv", "Varna", "Burgas"):
        assert cities.get(name, 0) >= 1, f"missing stores for {name}"


def test_nearby_plovdiv_varna_burgas(multi_city_seeded: None) -> None:
    cases = [
        (PLOVDIV_CENTER_LAT, PLOVDIV_CENTER_LON, "Plovdiv"),
        (VARNA_CENTER_LAT, VARNA_CENTER_LON, "Varna"),
        (BURGAS_CENTER_LAT, BURGAS_CENTER_LON, "Burgas"),
    ]
    for lat, lon, city in cases:
        with connection_context() as connection:
            from bg_brochure.db.nearby import find_nearby_stores

            stores = find_nearby_stores(
                connection, latitude=lat, longitude=lon, radius_km=15.0, limit=5
            )
        assert stores, f"no nearby stores for {city}"
        assert any(store.city == city for store in stores)


@pytest.mark.skipif(
    not sentence_transformers_ready(),
    reason="sentence-transformers not installed",
)
def test_embed_fills_product_vector(
    multi_city_seeded: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = run_embed_cli(["--missing-only", "--backend", "local", "--format", "json"])
    out = capsys.readouterr().out
    assert code == EXIT_OK
    payload = json.loads(out)
    assert payload["promotions_updated"] >= 1
    assert payload["baselines_updated"] >= 1
    with connection_context() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) AS n FROM promotions WHERE product_vector IS NOT NULL"
            )
            embedded = int(cursor.fetchone()["n"])
    assert embedded >= 1
