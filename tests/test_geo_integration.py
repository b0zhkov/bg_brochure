"""Integration tests for PostGIS store geography."""

from __future__ import annotations

import json

import pytest

from bg_brochure.cli.nearby_cli import run_nearby_cli
from bg_brochure.cli.quote_cli import run_quote_cli
from bg_brochure.cli.seed_cli import run_seed_cli
from bg_brochure.cli.stores_seed_cli import run_stores_seed_cli
from bg_brochure.config import PROJECT_ROOT, get_database_url
from bg_brochure.constants import (
    EXIT_OK,
    SAMPLE_STORE_LOCATIONS_RELATIVE_PATH,
    SOFIA_CENTER_LAT,
    SOFIA_CENTER_LON,
)
from bg_brochure.db.connection import connection_context
from bg_brochure.db.migrate import apply_all_migrations
from bg_brochure.db.nearby import find_nearby_stores, find_nearest_store_for_brand


def postgres_with_postgis() -> bool:
    """True when DB is up and PostGIS is available."""
    try:
        with connection_context() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT PostGIS_Version() AS v")
                row = cursor.fetchone()
        return row is not None and row.get("v") is not None
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not postgres_with_postgis(),
    reason=f"PostGIS not available at {get_database_url()}",
)


@pytest.fixture
def geo_catalog() -> None:
    """Catalog promos + offline store locations."""
    sample_path = PROJECT_ROOT / SAMPLE_STORE_LOCATIONS_RELATIVE_PATH
    assert run_seed_cli(["--format", "json"]) == EXIT_OK
    assert (
        run_stores_seed_cli(["--from-json", str(sample_path), "--format", "json"])
        == EXIT_OK
    )


def test_nearby_returns_ordered_stores(geo_catalog: None) -> None:
    with connection_context() as connection:
        apply_all_migrations(connection)
        stores = find_nearby_stores(
            connection=connection,
            latitude=SOFIA_CENTER_LAT,
            longitude=SOFIA_CENTER_LON,
            radius_km=10.0,
            limit=10,
        )
    assert len(stores) >= 1
    distances = [store.distance_m for store in stores]
    assert distances == sorted(distances)
    assert stores[0].google_maps_url.startswith("https://")


def test_nearest_lidl_for_brand(geo_catalog: None) -> None:
    with connection_context() as connection:
        nearest = find_nearest_store_for_brand(
            connection=connection,
            brand="Lidl",
            latitude=SOFIA_CENTER_LAT,
            longitude=SOFIA_CENTER_LON,
            radius_km=15.0,
        )
    assert nearest is not None
    assert nearest.brand == "Lidl"
    assert nearest.distance_m >= 0


def test_nearby_cli_json(
    geo_catalog: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = run_nearby_cli(
        [
            "--lat",
            str(SOFIA_CENTER_LAT),
            "--lon",
            str(SOFIA_CENTER_LON),
            "--radius-km",
            "10",
            "--format",
            "json",
        ]
    )
    out = capsys.readouterr().out
    assert code == EXIT_OK
    payload = json.loads(out)
    assert payload["count"] >= 1
    assert "distance_m" in payload["stores"][0]


def test_quote_cli_attaches_geo(
    geo_catalog: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    shopping = json.dumps(
        [{"name": "мляко", "quantity": 2, "preferred_unit": "l"}],
        ensure_ascii=False,
    )
    code = run_quote_cli(
        [
            "--shopping-list-json",
            shopping,
            "--lat",
            str(SOFIA_CENTER_LAT),
            "--lon",
            str(SOFIA_CENTER_LON),
            "--radius-km",
            "15",
            "--format",
            "json",
        ]
    )
    out = capsys.readouterr().out
    assert code == EXIT_OK
    payload = json.loads(out)
    assert payload["best_store_brand"] in {
        "Kaufland",
        "Lidl",
        "Billa",
        "T-Market",
        "Fantastico",
    }
    assert "origin" in payload
    first = payload["ranked_baskets"][0]
    assert first["distance_m"] is not None
    assert first["eta_minutes"] is not None
    assert first["nearest_store"]["brand"] == payload["best_store_brand"]
