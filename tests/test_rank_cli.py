"""Tests for the agent-facing ranking CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bg_brochure.cli.rank_cli import EXIT_OK, EXIT_USAGE_ERROR, run_rank_cli


def test_cli_ranks_with_sample_catalog(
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
    exit_code = run_rank_cli(
        [
            "--shopping-list-json",
            shopping_list_json,
            "--use-sample-catalog",
            "--format",
            "json",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == EXIT_OK
    payload = json.loads(captured.out)
    assert payload["best_store_brand"] == "Kaufland"
    assert payload["best_total_bgn"] == pytest.approx(10.39)
    assert payload["savings_bgn"] == pytest.approx(2.11)
    brands = {b["store_brand"] for b in payload.get("ranked_baskets") or []}
    assert "Kaufland" in brands
    assert len(payload.get("ranked_baskets") or []) >= 5


def test_cli_accepts_request_file(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    request_path = tmp_path / "request.json"
    request_path.write_text(
        json.dumps(
            {
                "shopping_list": [
                    {"name": "мляко", "quantity": 1, "preferred_unit": "l"}
                ],
                "offers": [
                    {
                        "product_name": "мляко",
                        "store_id": "s1",
                        "store_brand": "TestStore",
                        "price_bgn": 1.50,
                        "unit_metric": "1 l",
                        "source": "test_promo",
                        "confidence": 1.0,
                    }
                ],
                "baselines": [
                    {
                        "product_name": "мляко",
                        "price_bgn": 2.00,
                        "unit_metric": "1 l",
                        "source": "test_baseline",
                        "confidence": 1.0,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    exit_code = run_rank_cli(["--request", str(request_path), "--format", "json"])
    captured = capsys.readouterr()
    assert exit_code == EXIT_OK
    payload = json.loads(captured.out)
    assert payload["best_store_brand"] == "TestStore"
    assert payload["best_total_bgn"] == pytest.approx(1.50)
    assert payload["savings_bgn"] == pytest.approx(0.50)


def test_cli_errors_without_catalog(
    capsys: pytest.CaptureFixture[str],
) -> None:
    shopping_list_json = json.dumps([{"name": "мляко", "quantity": 1}])
    exit_code = run_rank_cli(
        ["--shopping-list-json", shopping_list_json, "--format", "json"]
    )
    captured = capsys.readouterr()
    assert exit_code == EXIT_USAGE_ERROR
    error_payload = json.loads(captured.err)
    assert "offers missing" in error_payload["error"]


def test_cli_text_format(
    capsys: pytest.CaptureFixture[str],
) -> None:
    shopping_list_json = json.dumps(
        [{"name": "мляко", "quantity": 2, "preferred_unit": "l"}]
    )
    exit_code = run_rank_cli(
        [
            "--shopping-list-json",
            shopping_list_json,
            "--use-sample-catalog",
            "--format",
            "text",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == EXIT_OK
    assert "Best store" in captured.out
    assert "BGN" in captured.out
