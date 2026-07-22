"""Wrong-price feedback parsing and quarantine helpers."""

from __future__ import annotations

from bg_brochure.cli.shop_cli import parse_wrong_price_message
from bg_brochure.db.feedback import append_feedback_log, feedback_log_path


def test_parse_wrong_price_message() -> None:
    assert parse_wrong_price_message("hello") is None
    parsed = parse_wrong_price_message("грешна цена мляко в Lidl")
    assert parsed is not None
    assert "мляко" in parsed["product"].casefold()
    assert "lidl" in parsed["store"].casefold()
    bare = parse_wrong_price_message("грешна цена")
    assert bare is not None
    assert bare["product"] == ""


def test_feedback_log_append(tmp_path, monkeypatch) -> None:
    path = tmp_path / "fb.jsonl"
    monkeypatch.setenv("BG_BROCHURE_FEEDBACK_LOG", str(path))
    append_feedback_log({"ts": "x", "quarantined": 1})
    assert feedback_log_path() == path
    assert path.is_file()
    assert "quarantined" in path.read_text(encoding="utf-8")
