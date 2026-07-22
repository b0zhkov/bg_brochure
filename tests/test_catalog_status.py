"""Tests for catalog health snapshot."""

from __future__ import annotations

import json

import pytest

from bg_brochure.cli.status_cli import run_status_cli
from bg_brochure.constants import EXIT_OK
from bg_brochure.db.catalog_status import format_status_text, status_to_dict
from bg_brochure.db.connection import connection_context
from bg_brochure.db.catalog_status import CatalogStatus


def postgres_ready() -> bool:
    try:
        with connection_context() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 AS ok")
                return cursor.fetchone() is not None
    except Exception:
        return False


def test_format_status_text_offline() -> None:
    status = CatalogStatus(
        active_promotions=3,
        active_grocery_promotions=2,
        active_live_promotions=2,
        active_fixture_promotions=1,
        baselines=5,
        stores=10,
        healthy=True,
        by_seller={"Lidl": 2},
        by_source={"broshura_bg": 2, "fixture_promo": 1},
        warnings=[],
    )
    text = format_status_text(status)
    assert "healthy=yes" in text
    assert "Lidl=2" in text
    assert "live=2" in text
    assert "fixture=1" in text
    payload = status_to_dict(status)
    assert payload["active_promotions"] == 3
    assert payload["active_live_promotions"] == 2
    assert payload["by_source"]["broshura_bg"] == 2


@pytest.mark.skipif(not postgres_ready(), reason="Postgres not up")
def test_status_cli_json(capsys: pytest.CaptureFixture[str]) -> None:
    code = run_status_cli(["--format", "json"])
    out = capsys.readouterr().out
    assert code == EXIT_OK
    payload = json.loads(out)
    assert "active_promotions" in payload
    assert "healthy" in payload
    assert "checked_at" in payload
