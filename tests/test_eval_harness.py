"""Golden suite loader (offline shape checks)."""

from __future__ import annotations

import json
from pathlib import Path

from bg_brochure.eval.harness import DEFAULT_GOLDEN_PATH, load_golden_cases


def test_golden_fixture_loads() -> None:
    cases = load_golden_cases(DEFAULT_GOLDEN_PATH)
    assert len(cases) >= 5
    ids = {c["id"] for c in cases}
    assert "milk-plovdiv" in ids
    assert "tv-typo-sofia" in ids
    # Valid JSON shape
    raw = json.loads(Path(DEFAULT_GOLDEN_PATH).read_text(encoding="utf-8"))
    assert isinstance(raw, list)
