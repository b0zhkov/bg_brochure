"""Integration test for bg-brochure-split against local Postgres."""

from __future__ import annotations

import json

import pytest

from bg_brochure.cli.seed_cli import run_seed_cli
from bg_brochure.cli.split_cli import run_split_cli
from bg_brochure.cli.stores_seed_cli import run_stores_seed_cli
from bg_brochure.config import PROJECT_ROOT, get_database_url
from bg_brochure.constants import (
    EXIT_OK,
    SAMPLE_STORE_LOCATIONS_MULTI_CITY_RELATIVE_PATH,
    SOFIA_CENTER_LAT,
    SOFIA_CENTER_LON,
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


pytestmark = pytest.mark.skipif(
    not postgres_ready(),
    reason=f"Postgres not reachable at {get_database_url()}",
)


def test_split_cli_returns_single_and_split(
    capsys: pytest.CaptureFixture[str],
) -> None:
    sample = PROJECT_ROOT / SAMPLE_STORE_LOCATIONS_MULTI_CITY_RELATIVE_PATH
    assert run_seed_cli(["--format", "json"]) == EXIT_OK
    run_stores_seed_cli(["--from-json", str(sample), "--format", "json"])
    capsys.readouterr()

    shopping = json.dumps(
        [
            {"name": "мляко", "quantity": 2, "preferred_unit": "l"},
            {"name": "яйца", "quantity": 10, "preferred_unit": "pcs"},
            {"name": "ориз", "quantity": 1, "preferred_unit": "kg"},
        ],
        ensure_ascii=False,
    )
    code = run_split_cli(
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
    assert payload["single_best"] is not None
    assert "recommendation" in payload
    assert payload["single_best"]["plan_kind"] == "single"
