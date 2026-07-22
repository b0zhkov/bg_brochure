"""Offline unit tests for ingest orchestration helpers."""

from __future__ import annotations

import json
from pathlib import Path

from bg_brochure.ingest.discover_broshura import (
    discover_limit,
    filter_chains_for_grocery,
    product_ids_from_html,
)
from bg_brochure.ingest.report import result_to_report_dict, write_ingest_report
from bg_brochure.ingest.models import IngestRunResult


def test_discover_limit_oversamples() -> None:
    assert discover_limit(120, oversample=4) == 480
    assert discover_limit(10, oversample=1) == 10


def test_filter_chains_drops_home_when_grocery_only() -> None:
    chains = ["kaufland", "home", "lidl"]
    assert filter_chains_for_grocery(chains, grocery_only=True) == [
        "kaufland",
        "lidl",
    ]
    assert filter_chains_for_grocery(chains, grocery_only=False) == chains


def test_product_ids_from_html_dedupes() -> None:
    html = "/p/1 and /p/1 and https://www.broshura.bg/p/2"
    assert product_ids_from_html(html) == ["1", "2"]


def test_write_ingest_report(tmp_path: Path) -> None:
    result = IngestRunResult(
        source="broshura_bg",
        discovered=10,
        fetched=8,
        extracted=2,
        upserted=2,
        note="ok",
    )
    path = tmp_path / "report.json"
    written = write_ingest_report(result, path)
    assert written == path
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["upserted"] == 2
    assert payload["source"] == "broshura_bg"
    assert "finished_at" in payload
    assert result_to_report_dict(result)["discovered"] == 10
