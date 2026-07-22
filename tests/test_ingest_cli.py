"""Integration: offline ingest into Postgres."""

from __future__ import annotations

import json

import pytest

from bg_brochure.cli.ingest_cli import run_ingest_cli
from bg_brochure.cli.search_cli import run_search_cli
from bg_brochure.config import PROJECT_ROOT, get_database_url
from bg_brochure.constants import EXIT_OK, SAMPLE_INGEST_OFFERS_RELATIVE_PATH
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


def test_inbox_ingest_and_search(capsys: pytest.CaptureFixture[str]) -> None:
    fixture = PROJECT_ROOT / SAMPLE_INGEST_OFFERS_RELATIVE_PATH
    code = run_ingest_cli(
        ["--from-json", str(fixture), "--format", "json"]
    )
    out = capsys.readouterr().out
    assert code == EXIT_OK
    payload = json.loads(out)
    assert payload["upserted"] >= 3
    assert payload["source"] == "inbox_json"

    search_code = run_search_cli(
        [
            "--shopping-list-json",
            json.dumps([{"name": "мляко", "quantity": 1, "preferred_unit": "l"}]),
            "--format",
            "json",
        ]
    )
    search_out = capsys.readouterr().out
    assert search_code == EXIT_OK
    search_payload = json.loads(search_out)
    # May match seed and/or inbox rows
    assert search_payload["offer_count"] >= 1 or search_payload["baseline_count"] >= 1


def test_inbox_dir_ingest(tmp_path, capsys: pytest.CaptureFixture[str]) -> None:
    fixture = PROJECT_ROOT / SAMPLE_INGEST_OFFERS_RELATIVE_PATH
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    target = inbox / "batch.json"
    target.write_text(fixture.read_text(encoding="utf-8"), encoding="utf-8")
    code = run_ingest_cli(
        [
            "--from-inbox-dir",
            str(inbox),
            "--no-move-processed",
            "--format",
            "json",
        ]
    )
    out = capsys.readouterr().out
    assert code == EXIT_OK
    payload = json.loads(out)
    assert payload["upserted"] >= 3
    assert target.is_file()  # not moved
