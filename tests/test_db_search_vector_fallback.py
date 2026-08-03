"""Vector search must log (not silently swallow) an embed_texts failure."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import pytest

from bg_brochure.db import search as search_module
from bg_brochure.db.search import (
    fetch_active_offers_by_vector,
    fetch_baselines_by_vector,
)


def _broken_embed_texts(_texts: list[str]) -> tuple[list[list[float]], dict]:
    raise RuntimeError("embed backend unreachable")


def test_offer_vector_search_logs_backend_failure(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(search_module, "embed_texts", _broken_embed_texts)
    with caplog.at_level(logging.WARNING, logger="bg_brochure.db.search"):
        result = fetch_active_offers_by_vector(
            connection=None,  # never reached: embed_texts raises first
            product_name="мляко",
            city=None,
            min_confidence=0.5,
            active_as_of=datetime.now(timezone.utc),
        )
    assert result == []
    assert any("embed_texts failed" in record.message for record in caplog.records)


def test_baseline_vector_search_logs_backend_failure(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(search_module, "embed_texts", _broken_embed_texts)
    with caplog.at_level(logging.WARNING, logger="bg_brochure.db.search"):
        result = fetch_baselines_by_vector(
            connection=None,
            product_name="мляко",
            city=None,
            min_confidence=0.5,
        )
    assert result == []
    assert any("embed_texts failed" in record.message for record in caplog.records)
