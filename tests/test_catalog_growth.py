"""Unmatched seeds + admin price paste."""

from __future__ import annotations

import json
from pathlib import Path

from bg_brochure.catalog.admin_prices import (
    is_admin_price_message,
    parse_admin_price_line,
    parse_admin_price_lines,
    write_admin_price_pack,
)
from bg_brochure.catalog.seeds import (
    aggregate_unmatched,
    generate_from_unmatched,
    load_extra_search_seeds,
    write_extra_search_seeds,
)


def test_parse_admin_price_line() -> None:
    line = parse_admin_price_line("Lidl | мляко 1л | 2.19 | 2.49")
    assert line is not None
    assert line.seller_name == "Lidl"
    assert "мляко" in line.product_name
    assert line.price_bgn == 2.19
    assert line.list_price_bgn == 2.49


def test_parse_admin_multiline() -> None:
    text = """цени:
Lidl | яйца 10бр | 3.49
Kaufland | ориз 1кг | 2.39
"""
    assert is_admin_price_message(text)
    lines, errors = parse_admin_price_lines(text)
    assert len(lines) == 2
    assert not errors


def test_write_admin_pack_no_ingest(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    result = write_admin_price_pack(
        "Lidl | мляко | 2.0\nBilla | хляб | 1.1",
        inbox_dir=inbox,
        ingest=False,
    )
    assert result.parsed_lines == 2
    assert result.path
    path = Path(result.path)
    assert path.is_file()
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert len(doc["offers"]) == 2


def test_aggregate_and_seeds(tmp_path: Path, monkeypatch) -> None:
    log = tmp_path / "unmatched.jsonl"
    rows = [
        {"unmatched": ["киноа", "авокадо"], "city": "Sofia"},
        {"unmatched": ["киноа"], "city": "Plovdiv"},
        {"unmatched": ["киноа", "спелдинг"], "city": "Varna"},
    ]
    log.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )
    ranked, events = aggregate_unmatched(log, min_count=1, limit=10)
    assert events == 3
    assert ranked[0][0] == "киноа"
    assert ranked[0][1] == 3

    seeds_path = tmp_path / "seeds.txt"
    n = write_extra_search_seeds(["киноа", "авокадо"], path=seeds_path)
    assert n >= 2
    assert "киноа" in load_extra_search_seeds(seeds_path)

    monkeypatch.setenv("BG_BROCHURE_UNMATCHED_LOG", str(log))
    # generate uses unmatched_log_path via env — also pass log via aggregate only;
    # generate_from_unmatched accepts log_path
    drafts = tmp_path / "drafts"
    result = generate_from_unmatched(
        log_path=log,
        min_count=1,
        draft_min_count=2,
        write_seeds=True,
        write_drafts=True,
    )
    # seeds go to project default; drafts too — just check top populated
    assert result.unique_names >= 2
    assert result.top[0]["name"] == "киноа"
