"""Multi-user session + profile isolation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bg_brochure.cli.shop_cli import run_shop_cli
from bg_brochure.session.store import (
    MAX_SAVED_LISTS_PER_PEER,
    MAX_SPEND_ENTRIES_PER_LIST,
    MAX_WATCHES_PER_PEER,
    RateLimitExceeded,
    append_spend_entry,
    check_rate_limit,
    delete_named_list,
    delete_watch,
    lists_path_for_peer,
    load_lists,
    load_profile,
    load_session,
    load_spend,
    load_watches,
    resolve_paths,
    sanitize_list_name,
    sanitize_peer_id,
    save_named_list,
    save_profile,
    save_session,
    save_watch,
    session_path_for_peer,
    spend_path_for_peer,
    watches_path_for_peer,
)


def test_sanitize_peer_id() -> None:
    assert sanitize_peer_id("12345") == "12345"
    assert sanitize_peer_id("telegram:dm:99") is not None
    assert sanitize_peer_id("  ") is None
    assert sanitize_peer_id(None) is None
    # Path traversal must not survive
    safe = sanitize_peer_id("../../etc/passwd")
    assert safe is not None
    assert ".." not in safe
    assert "/" not in safe


def test_resolve_paths_per_peer(tmp_path: Path) -> None:
    session, profile, peer = resolve_paths(
        user_id="user-A",
        memory_root=tmp_path,
    )
    assert peer == "user-A"
    assert session == tmp_path / "grocery-sessions" / "user-A.json"
    assert profile == tmp_path / "grocery-profiles" / "user-A.json"


def test_atomic_session_isolation(tmp_path: Path) -> None:
    path_a = session_path_for_peer("peer_a", memory_root=tmp_path)
    path_b = session_path_for_peer("peer_b", memory_root=tmp_path)
    save_session(
        path_a,
        {
            "message": "мляко",
            "shopping_list": [{"name": "мляко", "quantity": 1}],
            "city": "Sofia",
            "stage": "confirm",
            "user_id": "peer_a",
        },
    )
    save_session(
        path_b,
        {
            "message": "яйца",
            "shopping_list": [{"name": "яйца", "quantity": 10}],
            "city": "Plovdiv",
            "stage": "ranked",
            "user_id": "peer_b",
        },
    )
    a = load_session(path_a)
    b = load_session(path_b)
    assert a["city"] == "Sofia"
    assert b["city"] == "Plovdiv"
    assert a["shopping_list"][0]["name"] == "мляко"
    assert b["shopping_list"][0]["name"] == "яйца"


def test_two_users_sessions_do_not_collide(capsys, tmp_path: Path) -> None:
    """Two peers can hold different lists; confirm restores the right one."""
    memory = tmp_path / "memory"
    # User A multi-item
    code = run_shop_cli(
        [
            "--user-id",
            "tg-user-A",
            "--memory-root",
            str(memory),
            "--message",
            "2 л мляко, 10 яйца",
            "--no-require-city",
            "--no-rate-limit",
            "--user-md",
            str(tmp_path / "no-user.md"),
            "--format",
            "json",
        ]
    )
    assert code == 0
    out_a = json.loads(capsys.readouterr().out)
    assert out_a.get("user_id") == "tg-user-A"
    assert len(out_a.get("shopping_list") or []) >= 2

    # User B different product
    code = run_shop_cli(
        [
            "--user-id",
            "tg-user-B",
            "--memory-root",
            str(memory),
            "--message",
            "ориз",
            "--no-require-city",
            "--no-rate-limit",
            "--user-md",
            str(tmp_path / "no-user.md"),
            "--format",
            "json",
        ]
    )
    assert code == 0
    out_b = json.loads(capsys.readouterr().out)
    assert out_b.get("user_id") == "tg-user-B"
    names_b = " ".join(
        str(i.get("name") or "") for i in out_b.get("shopping_list") or []
    )
    assert "ориз" in names_b
    assert "яйца" not in names_b

    # User A confirm without message — must still have milk+eggs, not rice
    code = run_shop_cli(
        [
            "--user-id",
            "tg-user-A",
            "--memory-root",
            str(memory),
            "--callback",
            "grocery:confirm",
            "--no-require-city",
            "--no-rate-limit",
            "--user-md",
            str(tmp_path / "no-user.md"),
            "--format",
            "json",
        ]
    )
    assert code == 0
    out_confirm = json.loads(capsys.readouterr().out)
    names = " ".join(
        str(i.get("name") or "") for i in out_confirm.get("shopping_list") or []
    )
    assert "мляко" in names
    assert "яйца" in names
    assert "ориз" not in names

    # Separate files on disk
    sess_a = memory / "grocery-sessions" / "tg-user-A.json"
    sess_b = memory / "grocery-sessions" / "tg-user-B.json"
    assert sess_a.is_file() and sess_b.is_file()
    assert load_session(sess_a)["shopping_list"] != load_session(sess_b)["shopping_list"]


def test_city_saved_to_profile_not_shared_user_md(
    capsys, tmp_path: Path
) -> None:
    memory = tmp_path / "memory"
    user_md = tmp_path / "USER.md"
    user_md.write_text("# shared\n- **Default city:** _(none)_\n", encoding="utf-8")

    code = run_shop_cli(
        [
            "--user-id",
            "peer-city-1",
            "--memory-root",
            str(memory),
            "--message",
            "мляко",
            "--callback",
            "grocery:city:Varna",
            "--require-city",
            "--no-rate-limit",
            "--user-md",
            str(user_md),
            "--format",
            "json",
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload.get("city") == "Varna" or payload.get("city_saved") == "Varna"

    profile = load_profile(memory / "grocery-profiles" / "peer-city-1.json")
    assert profile.get("city") == "Varna"
    # Shared USER.md must not be mutated when --user-id is set
    text = user_md.read_text(encoding="utf-8")
    assert "Varna" not in text


def test_sanitize_list_name() -> None:
    assert sanitize_list_name("Мляко  седмица") == "мляко седмица"
    assert sanitize_list_name("  ") is None
    assert sanitize_list_name(None) is None
    long_name = "x" * 100
    assert len(sanitize_list_name(long_name)) == 40


def test_save_load_delete_named_list(tmp_path: Path) -> None:
    path = lists_path_for_peer("peer-lists-1", memory_root=tmp_path)
    items = [{"name": "мляко", "quantity": 2.0, "preferred_unit": "l"}]

    assert save_named_list(path, name="Седмична", items=items, updated_at="t1")
    document = load_lists(path)
    assert "седмична" in document["lists"]
    assert document["lists"]["седмична"]["display_name"] == "Седмична"
    assert document["lists"]["седмична"]["items"] == items

    # Overwrite by (casefolded) name
    new_items = [{"name": "яйца", "quantity": 6.0, "preferred_unit": "pcs"}]
    assert save_named_list(path, name="седмична", items=new_items, updated_at="t2")
    document = load_lists(path)
    assert len(document["lists"]) == 1
    assert document["lists"]["седмична"]["items"] == new_items

    assert delete_named_list(path, name="Седмична")
    document = load_lists(path)
    assert "седмична" not in document["lists"]
    assert delete_named_list(path, name="Седмична") is False


def test_save_named_list_rejects_empty_name(tmp_path: Path) -> None:
    path = lists_path_for_peer("peer-lists-2", memory_root=tmp_path)
    assert save_named_list(path, name="   ", items=[], updated_at="t1") is False


def test_save_named_list_evicts_oldest_over_cap(tmp_path: Path) -> None:
    path = lists_path_for_peer("peer-lists-3", memory_root=tmp_path)
    for i in range(MAX_SAVED_LISTS_PER_PEER):
        save_named_list(path, name=f"list-{i}", items=[], updated_at=f"t{i:03d}")
    document = load_lists(path)
    assert len(document["lists"]) == MAX_SAVED_LISTS_PER_PEER
    assert "list-0" in document["lists"]

    # One more over the cap evicts the least-recently-updated (list-0)
    save_named_list(
        path, name="list-new", items=[], updated_at=f"t{MAX_SAVED_LISTS_PER_PEER:03d}"
    )
    document = load_lists(path)
    assert len(document["lists"]) == MAX_SAVED_LISTS_PER_PEER
    assert "list-0" not in document["lists"]
    assert "list-new" in document["lists"]


def test_lists_isolated_per_peer(tmp_path: Path) -> None:
    path_a = lists_path_for_peer("peer_a", memory_root=tmp_path)
    path_b = lists_path_for_peer("peer_b", memory_root=tmp_path)
    save_named_list(path_a, name="списък", items=[{"name": "хляб"}], updated_at="t1")
    assert load_lists(path_b)["lists"] == {}
    assert "списък" in load_lists(path_a)["lists"]


def test_rate_limit_exceeded(tmp_path: Path) -> None:
    profile = tmp_path / "p.json"
    save_profile(profile, {"user_id": "rl", "city": "Sofia"})
    # Force tiny window via env
    import os

    os.environ["BG_BROCHURE_RATE_LIMIT_MAX"] = "3"
    os.environ["BG_BROCHURE_RATE_LIMIT_WINDOW_S"] = "60"
    os.environ["BG_BROCHURE_RATE_LIMIT"] = "1"
    try:
        for _ in range(3):
            check_rate_limit(profile, user_id="rl")
        with pytest.raises(RateLimitExceeded):
            check_rate_limit(profile, user_id="rl")
    finally:
        os.environ.pop("BG_BROCHURE_RATE_LIMIT_MAX", None)
        os.environ.pop("BG_BROCHURE_RATE_LIMIT_WINDOW_S", None)


def test_save_load_delete_watch(tmp_path: Path) -> None:
    path = watches_path_for_peer("peer-watch-1", memory_root=tmp_path)

    assert save_watch(
        path,
        name="мляко",
        product_query="мляко",
        city="Sofia",
        max_price_bgn=3.0,
        created_at="t1",
    )
    document = load_watches(path)
    assert "мляко" in document["watches"]
    entry = document["watches"]["мляко"]
    assert entry["product_query"] == "мляко"
    assert entry["city"] == "Sofia"
    assert entry["max_price_bgn"] == 3.0
    assert entry["last_notified_price"] is None

    # bg-brochure-watch-check style update: only last_notified_* change,
    # product_query/city/max_price_bgn are preserved from the existing entry
    assert save_watch(
        path,
        name="мляко",
        last_notified_price=2.75,
        last_notified_at="t2",
    )
    entry = load_watches(path)["watches"]["мляко"]
    assert entry["product_query"] == "мляко"
    assert entry["city"] == "Sofia"
    assert entry["max_price_bgn"] == 3.0
    assert entry["last_notified_price"] == 2.75
    assert entry["last_notified_at"] == "t2"

    assert delete_watch(path, name="мляко")
    assert "мляко" not in load_watches(path)["watches"]
    assert delete_watch(path, name="мляко") is False


def test_watch_auto_mode_max_price_stays_none(tmp_path: Path) -> None:
    """max_price_bgn=None is a meaningful 'auto mode' value, not 'unset'."""
    path = watches_path_for_peer("peer-watch-2", memory_root=tmp_path)
    assert save_watch(
        path,
        name="яйца",
        product_query="яйца",
        city=None,
        max_price_bgn=None,
        created_at="t1",
    )
    entry = load_watches(path)["watches"]["яйца"]
    assert entry["max_price_bgn"] is None


def test_save_watch_rejects_empty_name(tmp_path: Path) -> None:
    path = watches_path_for_peer("peer-watch-3", memory_root=tmp_path)
    assert save_watch(path, name="   ", product_query="мляко") is False


def test_save_watch_evicts_oldest_over_cap(tmp_path: Path) -> None:
    path = watches_path_for_peer("peer-watch-4", memory_root=tmp_path)
    for i in range(MAX_WATCHES_PER_PEER):
        save_watch(
            path,
            name=f"item-{i}",
            product_query=f"item-{i}",
            created_at=f"t{i:03d}",
        )
    document = load_watches(path)
    assert len(document["watches"]) == MAX_WATCHES_PER_PEER
    assert "item-0" in document["watches"]

    save_watch(
        path,
        name="item-new",
        product_query="item-new",
        created_at=f"t{MAX_WATCHES_PER_PEER:03d}",
    )
    document = load_watches(path)
    assert len(document["watches"]) == MAX_WATCHES_PER_PEER
    assert "item-0" not in document["watches"]
    assert "item-new" in document["watches"]


def test_watches_isolated_per_peer(tmp_path: Path) -> None:
    path_a = watches_path_for_peer("peer_a", memory_root=tmp_path)
    path_b = watches_path_for_peer("peer_b", memory_root=tmp_path)
    save_watch(path_a, name="мляко", product_query="мляко", created_at="t1")
    assert load_watches(path_b)["watches"] == {}
    assert "мляко" in load_watches(path_a)["watches"]


def test_append_spend_entry_and_diff(tmp_path: Path) -> None:
    path = spend_path_for_peer("peer-spend-1", memory_root=tmp_path)

    assert load_spend(path)["spend"].get("седмична") is None

    first = {"timestamp": "t1", "total_bgn": 34.20, "best_store_brand": "Lidl"}
    assert append_spend_entry(path, list_name="Седмична", entry=first)
    entries = load_spend(path)["spend"]["седмична"]
    assert len(entries) == 1
    assert entries[0]["total_bgn"] == 34.20

    second = {"timestamp": "t2", "total_bgn": 31.85, "best_store_brand": "Lidl"}
    assert append_spend_entry(path, list_name="седмична", entry=second)
    entries = load_spend(path)["spend"]["седмична"]
    assert len(entries) == 2
    assert entries[-1]["total_bgn"] == 31.85
    # Prior entry (what a restock diff would compare against) is still there
    assert entries[-2]["total_bgn"] == 34.20


def test_append_spend_entry_rejects_empty_name(tmp_path: Path) -> None:
    path = spend_path_for_peer("peer-spend-2", memory_root=tmp_path)
    assert append_spend_entry(path, list_name="   ", entry={"total_bgn": 1.0}) is False


def test_append_spend_entry_trims_over_cap(tmp_path: Path) -> None:
    path = spend_path_for_peer("peer-spend-3", memory_root=tmp_path)
    for i in range(MAX_SPEND_ENTRIES_PER_LIST + 5):
        append_spend_entry(
            path, list_name="Седмична", entry={"timestamp": f"t{i}", "total_bgn": float(i)}
        )
    entries = load_spend(path)["spend"]["седмична"]
    assert len(entries) == MAX_SPEND_ENTRIES_PER_LIST
    # Oldest entries were trimmed, newest kept
    assert entries[-1]["total_bgn"] == float(MAX_SPEND_ENTRIES_PER_LIST + 4)


def test_spend_isolated_per_peer(tmp_path: Path) -> None:
    path_a = spend_path_for_peer("peer_a", memory_root=tmp_path)
    path_b = spend_path_for_peer("peer_b", memory_root=tmp_path)
    append_spend_entry(path_a, list_name="списък", entry={"total_bgn": 1.0})
    assert load_spend(path_b)["spend"] == {}
    assert "списък" in load_spend(path_a)["spend"]
