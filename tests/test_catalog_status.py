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
        slo_ok=False,
        slo_violations=["live promos 2 < min 50"],
        by_seller={"Lidl": 2},
        by_source={"broshura_bg": 2, "fixture_promo": 1},
        warnings=[],
    )
    text = format_status_text(status)
    assert "healthy=yes" in text
    assert "slo_ok=no" in text
    assert "Lidl=2" in text
    assert "live=2" in text
    assert "fixture=1" in text
    assert "slo_fail:" in text
    payload = status_to_dict(status)
    assert payload["active_promotions"] == 3
    assert payload["active_live_promotions"] == 2
    assert payload["by_source"]["broshura_bg"] == 2
    assert payload["slo_ok"] is False
    assert payload["slo_violations"]


def test_evaluate_slo_violations_min_live() -> None:
    from bg_brochure.db.catalog_status import evaluate_slo_violations

    status = CatalogStatus(
        active_live_promotions=10,
        active_promotions=10,
        by_canonical_brand={"Lidl": 10, "Kaufland": 10, "Billa": 10},
        last_ingest_report={"finished_at": "2099-01-01T00:00:00+00:00", "extracted": 5, "upserted": 5},
        ingest_age_hours=1.0,
        active_missing_vectors=0,
    )
    # Force low min via monkeypatch env in test
    import os

    os.environ["BG_BROCHURE_SLO_MIN_LIVE_PROMOS"] = "50"
    os.environ["BG_BROCHURE_SLO_MIN_FOOD_CHAIN"] = "5"
    try:
        violations = evaluate_slo_violations(status)
        assert any("live promos" in v for v in violations)
    finally:
        os.environ.pop("BG_BROCHURE_SLO_MIN_LIVE_PROMOS", None)
        os.environ.pop("BG_BROCHURE_SLO_MIN_FOOD_CHAIN", None)


def test_evaluate_slo_violations_stale_kolkostruva() -> None:
    from bg_brochure.db.catalog_status import evaluate_slo_violations

    status = CatalogStatus(
        active_live_promotions=100,
        active_promotions=100,
        by_canonical_brand={"Lidl": 10, "Kaufland": 10, "Billa": 10},
        last_ingest_report={"finished_at": "2099-01-01T00:00:00+00:00", "extracted": 5, "upserted": 5},
        ingest_age_hours=1.0,
        last_kolkostruva_report={"finished_at": "2026-07-27T07:17:40+00:00"},
        kolkostruva_age_hours=144.0,
        active_missing_vectors=0,
    )
    import os

    os.environ["BG_BROCHURE_SLO_MIN_LIVE_PROMOS"] = "1"
    os.environ["BG_BROCHURE_SLO_MIN_FOOD_CHAIN"] = "1"
    try:
        violations = evaluate_slo_violations(status)
        assert any("kolkostruva feed age" in v for v in violations)
    finally:
        os.environ.pop("BG_BROCHURE_SLO_MIN_LIVE_PROMOS", None)
        os.environ.pop("BG_BROCHURE_SLO_MIN_FOOD_CHAIN", None)


def test_evaluate_slo_violations_fresh_kolkostruva_ok() -> None:
    from bg_brochure.db.catalog_status import evaluate_slo_violations

    status = CatalogStatus(
        active_live_promotions=100,
        active_promotions=100,
        by_canonical_brand={"Lidl": 10, "Kaufland": 10, "Billa": 10},
        last_ingest_report={"finished_at": "2099-01-01T00:00:00+00:00", "extracted": 5, "upserted": 5},
        ingest_age_hours=1.0,
        last_kolkostruva_report={"finished_at": "2099-01-01T00:00:00+00:00"},
        kolkostruva_age_hours=2.0,
        active_missing_vectors=0,
    )
    import os

    os.environ["BG_BROCHURE_SLO_MIN_LIVE_PROMOS"] = "1"
    os.environ["BG_BROCHURE_SLO_MIN_FOOD_CHAIN"] = "1"
    try:
        violations = evaluate_slo_violations(status)
        assert not any("kolkostruva feed age" in v for v in violations)
        assert not any("no kolkostruva ingest report" in v for v in violations)
    finally:
        os.environ.pop("BG_BROCHURE_SLO_MIN_LIVE_PROMOS", None)
        os.environ.pop("BG_BROCHURE_SLO_MIN_FOOD_CHAIN", None)


def test_evaluate_slo_violations_missing_kolkostruva_report() -> None:
    from bg_brochure.db.catalog_status import evaluate_slo_violations

    status = CatalogStatus(
        active_live_promotions=100,
        active_promotions=100,
        by_canonical_brand={"Lidl": 10, "Kaufland": 10, "Billa": 10},
        last_ingest_report={"finished_at": "2099-01-01T00:00:00+00:00", "extracted": 5, "upserted": 5},
        ingest_age_hours=1.0,
        active_missing_vectors=0,
    )
    import os

    os.environ["BG_BROCHURE_SLO_MIN_LIVE_PROMOS"] = "1"
    os.environ["BG_BROCHURE_SLO_MIN_FOOD_CHAIN"] = "1"
    try:
        violations = evaluate_slo_violations(status)
        assert any("no kolkostruva ingest report" in v for v in violations)
    finally:
        os.environ.pop("BG_BROCHURE_SLO_MIN_LIVE_PROMOS", None)
        os.environ.pop("BG_BROCHURE_SLO_MIN_FOOD_CHAIN", None)


@pytest.mark.skipif(not postgres_ready(), reason="Postgres not up")
def test_status_cli_json(capsys: pytest.CaptureFixture[str]) -> None:
    code = run_status_cli(["--format", "json"])
    out = capsys.readouterr().out
    assert code == EXIT_OK
    payload = json.loads(out)
    assert "active_promotions" in payload
    assert "healthy" in payload
    assert "checked_at" in payload
