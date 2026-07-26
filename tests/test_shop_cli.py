"""Tests for Telegram shop entry CLI."""

from __future__ import annotations

import json
from pathlib import Path

from bg_brochure.cli.shop_cli import (
    apply_callback,
    normalize_callback,
    read_default_city,
    run_shop_cli,
)


def test_normalize_callback() -> None:
    assert normalize_callback("callback_data: grocery:confirm") == "grocery:confirm"
    assert normalize_callback("grocery:city:Plovdiv") == "grocery:city:Plovdiv"


def test_apply_city_callback() -> None:
    result = apply_callback(
        "grocery:city:Plovdiv",
        message="мляко",
        city=None,
        shopping_list=None,
    )
    assert result["city"] == "Plovdiv"
    assert result["city_set"] == "Plovdiv"
    assert result["confirmed"] is True


def test_apply_add_callback() -> None:
    result = apply_callback(
        "grocery:add",
        message="",
        city="Plovdiv",
        shopping_list=[{"name": "мляко", "quantity": 1}],
    )
    assert result["add_mode"] is True
    assert result["confirmed"] is False


def test_apply_confirm_product_no_callback() -> None:
    result = apply_callback(
        "grocery:confirm_product:no",
        message="",
        city="Plovdiv",
        shopping_list=[{"name": "кафе", "quantity": 1}],
    )
    assert result["reenter_product_mode"] is True
    assert result["confirmed"] is False


def test_shop_reenter_product_session_merge(capsys, tmp_path: Path) -> None:
    """After 'Не', a short retyped name must rank directly (no more loops)."""
    session = tmp_path / "session.json"
    session.write_text(
        json.dumps(
            {
                "message": "trqbva mi kafe",
                "shopping_list": [],
                "city": "Plovdiv",
                "stage": "reenter_product",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    code = run_shop_cli(
        [
            "--message",
            "кафе на зърна",
            "--no-require-city",
            "--session-file",
            str(session),
            "--format",
            "json",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    payload = json.loads(out)
    assert payload.get("stage") == "ranked"
    assert payload.get("confirmed") is True
    names = [item.get("name") for item in payload.get("shopping_list") or []]
    assert names == ["кафе на зърна"]


def test_shop_reenter_product_rejects_too_many_words(capsys, tmp_path: Path) -> None:
    session = tmp_path / "session.json"
    session.write_text(
        json.dumps(
            {
                "message": "trqbva mi kafe",
                "shopping_list": [],
                "city": "Plovdiv",
                "stage": "reenter_product",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    code = run_shop_cli(
        [
            "--message",
            "искам едно много специфично кафе моля",
            "--no-require-city",
            "--session-file",
            str(session),
            "--format",
            "json",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    payload = json.loads(out)
    assert payload.get("stage") == "reenter_product"
    assert "1–3" in payload.get("final_answer", "")


def test_shop_add_item_session_merge(capsys, tmp_path: Path) -> None:
    session = tmp_path / "session.json"
    user_md = tmp_path / "USER.md"
    user_md.write_text("# u\n- **Default city:** Plovdiv\n", encoding="utf-8")
    session.write_text(
        json.dumps(
            {
                "message": "2 л мляко",
                "shopping_list": [
                    {"name": "мляко", "quantity": 2.0, "preferred_unit": "l"}
                ],
                "city": "Plovdiv",
                "stage": "add_item",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    code = run_shop_cli(
        [
            "--message",
            "1 кг брашно",
            "--no-require-city",
            "--user-md",
            str(user_md),
            "--session-file",
            str(session),
            "--format",
            "json",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    payload = json.loads(out)
    assert payload.get("stage") == "confirm"
    names = " ".join(
        str(item.get("name") or "") for item in payload.get("shopping_list") or []
    )
    assert "мляко" in names
    assert "брашно" in names


def test_read_default_city(tmp_path: Path) -> None:
    path = tmp_path / "USER.md"
    path.write_text("# USER\n- **Default city:** Plovdiv\n", encoding="utf-8")
    assert read_default_city(path) == "Plovdiv"
    path.write_text(
        "- **Default city:** _(none yet — ask once)_\n", encoding="utf-8"
    )
    assert read_default_city(path) is None


def test_shop_cli_require_city(capsys, tmp_path: Path) -> None:
    session = tmp_path / "session.json"
    code = run_shop_cli(
        [
            "--message",
            "мляко",
            "--require-city",
            "--user-md",
            "/nonexistent/USER.md",
            "--session-file",
            str(session),
            "--format",
            "json",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    payload = json.loads(out)
    assert payload.get("stage") == "ask_city"
    assert payload.get("ui_hints", {}).get("presentation")
    assert session.is_file()


def test_shop_cli_callback_restores_session(capsys, tmp_path: Path) -> None:
    session = tmp_path / "session.json"
    user_md = tmp_path / "USER.md"
    user_md.write_text("# u\n- **Default city:** _(none)_\n", encoding="utf-8")
    # First turn stores list
    run_shop_cli(
        [
            "--message",
            "2 л мляко, 10 яйца",
            "--no-require-city",
            "--user-md",
            str(user_md),
            "--session-file",
            str(session),
            "--format",
            "json",
        ]
    )
    capsys.readouterr()
    # Confirm without --message
    code = run_shop_cli(
        [
            "--callback",
            "grocery:confirm",
            "--no-require-city",
            "--user-md",
            str(user_md),
            "--session-file",
            str(session),
            "--format",
            "json",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    payload = json.loads(out)
    assert payload.get("shopping_list")
    assert len(payload["shopping_list"]) >= 2
