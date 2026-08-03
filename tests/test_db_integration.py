"""Integration tests against local Docker Postgres (skipped if unreachable)."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from bg_brochure.cli.gc_cli import run_gc_cli
from bg_brochure.cli.quote_cli import run_quote_cli
from bg_brochure.cli.search_cli import run_search_cli
from bg_brochure.cli.seed_cli import run_seed_cli
from bg_brochure.config import get_database_url
from bg_brochure.constants import EXIT_OK
from bg_brochure.db.connection import connection_context
from bg_brochure.db.gc import delete_expired_promotions
from bg_brochure.db.schema import apply_schema
from bg_brochure.db.search import search_catalog_for_list
from bg_brochure.db.seed import seed_sample_catalog
from bg_brochure.models.shopping import ShoppingItem


def postgres_is_reachable() -> bool:
    """Return True when DATABASE_URL accepts a connection."""
    try:
        with connection_context() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 AS ok")
                row = cursor.fetchone()
        return row is not None and int(row["ok"]) == 1
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not postgres_is_reachable(),
    reason=f"Postgres not reachable at {get_database_url()}",
)


@pytest.fixture
def seeded_catalog() -> None:
    """Fresh sample catalog for each integration test."""
    with connection_context() as connection:
        apply_schema(connection)
        seed_sample_catalog(connection, clear_existing=True)


def test_search_returns_active_milk_offers(seeded_catalog: None) -> None:
    shopping_list = [ShoppingItem(name="мляко", quantity=2.0, preferred_unit="l")]
    with connection_context() as connection:
        result = search_catalog_for_list(connection, shopping_list)
    assert len(result.offers) >= 1
    brands = {offer.store_brand for offer in result.offers}
    assert "Lidl" in brands
    assert result.unmatched_names == []


def test_search_excludes_expired_test_item(seeded_catalog: None) -> None:
    shopping_list = [ShoppingItem(name="expired-test-item", quantity=1.0)]
    with connection_context() as connection:
        result = search_catalog_for_list(connection, shopping_list)
    assert result.offers == []


def test_search_excludes_electronics_entirely(seeded_catalog: None) -> None:
    """Product decision: no legitimate price source for electronics, so it
    must never surface — not even as a lower-confidence secondary result."""
    shopping_list = [ShoppingItem(name="телевизор", quantity=1.0)]
    with connection_context() as connection:
        result = search_catalog_for_list(connection, shopping_list)
    assert result.offers == []
    assert result.baselines == []
    assert result.unmatched_names == ["телевизор"]


def test_search_catalog_for_list_query_count_bounded(
    seeded_catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round trips must stay ~constant regardless of shopping-list length —
    regression guard for the batched exact/substring rewrite in db/search.py
    (previously up to 4 queries per item: 40+ round trips for a 10-item list)."""
    shopping_list = [
        ShoppingItem(name="мляко", quantity=1.0, preferred_unit="l"),
        ShoppingItem(name="яйца", quantity=1.0, preferred_unit="pcs"),
        ShoppingItem(name="хляб", quantity=1.0, preferred_unit=None),
    ]
    with connection_context() as connection:
        call_count = {"n": 0}
        original_cursor = connection.cursor

        def counting_cursor(*args: object, **kwargs: object):
            call_count["n"] += 1
            return original_cursor(*args, **kwargs)

        monkeypatch.setattr(connection, "cursor", counting_cursor)
        result = search_catalog_for_list(connection, shopping_list, city="Sofia")

    assert result.unmatched_names == []
    # 4 batched queries (offer exact, offer substring, baseline exact,
    # baseline substring), plus a small constant more only for items that
    # need the city-wide baseline fallback — never one-query-per-item
    # (which would scale with list length, e.g. ~12 for these 3 items).
    assert call_count["n"] <= 8, f"expected O(1) queries, got {call_count['n']}"


def test_gc_removes_expired_promotions(seeded_catalog: None) -> None:
    before = datetime.now(timezone.utc)
    with connection_context() as connection:
        dry = delete_expired_promotions(connection, dry_run=True)
        assert dry.deleted_promotions >= 1
        real = delete_expired_promotions(connection, dry_run=False)
        assert real.deleted_promotions >= 1
        after = delete_expired_promotions(connection, dry_run=True)
        assert after.deleted_promotions == 0

        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COUNT(*) AS n FROM price_history
                WHERE change_kind = 'expire_delete' AND recorded_at >= %s
                """,
                (before,),
            )
            row = cursor.fetchone()
        assert int(row["n"]) == real.deleted_promotions


def test_quote_cli_ranks_from_database(
    seeded_catalog: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    shopping_list_json = json.dumps(
        [
            {"name": "мляко", "quantity": 2, "preferred_unit": "l"},
            {"name": "яйца", "quantity": 10, "preferred_unit": "pcs"},
            {"name": "ориз", "quantity": 1, "preferred_unit": "kg"},
        ],
        ensure_ascii=False,
    )
    exit_code = run_quote_cli(
        ["--shopping-list-json", shopping_list_json, "--format", "json"]
    )
    captured = capsys.readouterr()
    assert exit_code == EXIT_OK
    payload = json.loads(captured.out)
    assert payload["best_store_brand"] in {
        "Kaufland",
        "Lidl",
        "Billa",
        "T-Market",
        "Fantastico",
    }
    assert payload["source"] == "database"
    assert payload["savings_bgn"] >= 0
    assert payload["best_total_bgn"] > 0
    brands = {b["store_brand"] for b in payload.get("ranked_baskets") or []}
    # Major food chains should surface when seeded
    assert brands & {"Kaufland", "Billa", "Lidl"}
    # Eggs line should be one pack of 10 (~3–5 BGN), not 10 packs
    for basket in payload.get("ranked_baskets") or []:
        for line in basket.get("line_items") or []:
            if line.get("item_name") == "яйца" and line.get("is_matched"):
                assert float(line["line_total_bgn"]) < 15.0


def test_seed_search_gc_cli_roundtrip(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run_seed_cli(["--format", "json"]) == EXIT_OK
    capsys.readouterr()

    search_code = run_search_cli(
        [
            "--shopping-list-json",
            json.dumps([{"name": "мляко", "quantity": 1, "preferred_unit": "l"}]),
            "--format",
            "json",
        ]
    )
    search_out = capsys.readouterr()
    assert search_code == EXIT_OK
    search_payload = json.loads(search_out.out)
    assert search_payload["offer_count"] >= 1

    assert run_gc_cli(["--format", "json"]) == EXIT_OK
    gc_out = capsys.readouterr()
    gc_payload = json.loads(gc_out.out)
    assert "deleted_promotions" in gc_payload
    assert "remaining_active_promotions" in gc_payload
