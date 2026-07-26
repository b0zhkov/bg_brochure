"""Tests for shopping LangGraph (offline parse + optional DB)."""

from __future__ import annotations

import json

import pytest

from bg_brochure.cli.run_cli import run_run_cli
from bg_brochure.constants import EXIT_OK, OFFICIAL_EUR_TO_BGN
from bg_brochure.graph.classify import classify_mode
from bg_brochure.graph.normalize_list import normalize_shopping_list
from bg_brochure.ingest.normalize import eur_to_internal_bgn
from bg_brochure.db.connection import connection_context


def test_classify_split() -> None:
    assert classify_mode("раздели списъка на два магазина") == "split"
    assert classify_mode("2 л мляко и 1 кг ориз") == "single"


def test_normalize_bg_list() -> None:
    items = normalize_shopping_list("2 л мляко, 10 яйца, 1 кг ориз")
    names = [item["name"] for item in items]
    assert any("мляко" in name for name in names)
    assert len(items) >= 2


def test_normalize_price_question_milk() -> None:
    items = normalize_shopping_list(
        "къде мога да намеря най-евтиното мляко тази седмица?"
    )
    assert len(items) >= 1
    assert "мляко" in items[0]["name"].casefold()


def test_normalize_greeting_with_price_question() -> None:
    """Reported bug: a greeting before the question returned zero items."""
    items = normalize_shopping_list(
        "здравей! къде мога да си купя мляко най-евтино днес?"
    )
    assert len(items) >= 1
    assert items[0]["name"].casefold() == "мляко"


def test_normalize_greeting_variants_are_stripped() -> None:
    for text in (
        "Здравей, къде мога да намеря най-евтиното мляко тази седмица?",
        "здрасти, мляко",
        "hi, where can i buy milk today?",
        "Hello! мляко",
    ):
        items = normalize_shopping_list(text)
        assert len(items) >= 1, text
        assert items[0]["name"].casefold() in {"мляко", "milk"}, (text, items)


def test_normalize_search_intent_lead_in_is_stripped() -> None:
    """Reported bug: «аз си търся кафе на зърна» produced zero matched items
    because the whole sentence was kept as the literal product name."""
    cases = {
        "аз си търся кафе на зърна": "кафе на зърна",
        "търся кафе": "кафе",
        "искам да си купя кафе": "кафе",
        "искам да намеря мляко": "мляко",
    }
    for text, expected in cases.items():
        items = normalize_shopping_list(text)
        assert len(items) >= 1, text
        assert items[0]["name"].casefold() == expected, (text, items)


def test_normalize_transliterated_input_flags_needs_confirmation() -> None:
    items = normalize_shopping_list("trqbva mi kafe")
    assert len(items) == 1
    assert items[0]["name"] == "кафе"
    assert items[0]["needs_confirmation"] is True


def test_normalize_english_input_does_not_flag_needs_confirmation() -> None:
    items = normalize_shopping_list("milk")
    assert len(items) == 1
    assert not items[0].get("needs_confirmation")


def test_run_shopping_graph_asks_confirm_product_for_transliterated_input() -> None:
    """Uncertain (transliterated) single-item parse must not auto-rank —
    it should stop at a yes/no confirm_product stage instead of guessing."""
    from bg_brochure.graph.build import run_shopping_graph
    from bg_brochure.graph.ui_hints import (
        CALLBACK_CONFIRM,
        CALLBACK_CONFIRM_PRODUCT_NO,
    )

    state = run_shopping_graph(
        "trqbva mi kafe", auto_confirm_simple=True, city="Plovdiv"
    )
    hints = state["ui_hints"]
    assert hints["stage"] == "confirm_product"
    assert "кафе" in state["final_answer"]
    values = {b["value"] for b in hints["suggested_buttons"]}
    assert values == {CALLBACK_CONFIRM, CALLBACK_CONFIRM_PRODUCT_NO}


def test_run_shopping_graph_confident_single_item_skips_confirm() -> None:
    from bg_brochure.graph.build import run_shopping_graph

    state = run_shopping_graph("мляко", auto_confirm_simple=True, city="Sofia")
    assert state["ui_hints"]["stage"] != "confirm_product"


def test_normalize_ocr_bullet_list() -> None:
    ocr = """[Image]
- 2л мляко
• 10 яйца
1) 1 кг ориз
"""
    items = normalize_shopping_list(ocr)
    names = " ".join(item["name"] for item in items).casefold()
    assert "мляко" in names
    assert len(items) >= 2


def test_normalize_ten_eggs_prefers_pcs() -> None:
    from bg_brochure.graph.normalize_list import normalize_shopping_list

    items = normalize_shopping_list("2 л мляко, 10 яйца, 1 кг ориз")
    eggs = next(i for i in items if "яйц" in i["name"].casefold())
    assert eggs["quantity"] == 10.0
    assert eggs["preferred_unit"] == "pcs"


def test_normalize_cheapest_tv_typo_adjective() -> None:
    """«най-евтния телевизор» (missing и) must become product телевизор."""
    from bg_brochure.graph.normalize_list import normalize_shopping_list

    items = normalize_shopping_list("най-евтния телевизор")
    assert len(items) == 1
    assert items[0]["name"].casefold() == "телевизор"


def test_normalize_tv_budget_and_min_inches() -> None:
    """«телевизор над 43 до 900» → filters on item."""
    from bg_brochure.graph.normalize_list import normalize_shopping_list

    items = normalize_shopping_list("телевизор над 43 до 900")
    assert len(items) == 1
    assert "телевизор" in items[0]["name"].casefold()
    assert items[0].get("min_inches") == 43
    assert items[0].get("max_price_bgn") == 900.0


def test_normalize_cheapest_eggs_plural_adjective() -> None:
    """«най-евтините яйца» must become product яйца, not the whole phrase."""
    from bg_brochure.graph.normalize_list import normalize_shopping_list

    items = normalize_shopping_list("най-евтините яйца")
    assert len(items) >= 1
    assert "яйца" in items[0]["name"].casefold()
    assert "евтин" not in items[0]["name"].casefold()
    # One retail pack when no number is given
    assert items[0]["quantity"] == 10.0
    assert items[0]["preferred_unit"] == "pcs"


def test_normalize_ocr_vision_chatter_and_checkbox() -> None:
    ocr = """Here is the shopping list:
[x] 2 л мляко
[ ] 1 кг ориз
I can see the following items:
• 10 яйца
"""
    items = normalize_shopping_list(ocr)
    names = " ".join(item["name"] for item in items).casefold()
    assert "мляко" in names
    assert "ориз" in names
    assert "яйца" in names
    # Preamble lines must not become product names
    assert not any("here is" in (item.get("name") or "").casefold() for item in items)


def test_ui_hints_require_city() -> None:
    from bg_brochure.graph.build import run_shopping_graph

    state = run_shopping_graph(
        user_input="мляко",
        auto_confirm_simple=True,
        require_city=True,
    )
    assert state.get("needs_city") is True
    hints = state.get("ui_hints") or {}
    assert hints.get("stage") == "ask_city"
    assert hints.get("presentation")
    values = [b["value"] for b in hints.get("suggested_buttons") or []]
    assert "grocery:city:Plovdiv" in values


def test_format_simple_product_line_prefers_catalog_brand() -> None:
    from bg_brochure.graph.format_answer import format_simple_product_line

    # Real brochure title → keep brand + product
    assert "Здравец" in format_simple_product_line(
        {
            "item_name": "мляко",
            "chosen_product_name": "Здравец Кисело мляко 400 г",
            "store_brand": "Kaufland",
        }
    )
    # Tech title → Crown stays visible
    assert "Crown" in format_simple_product_line(
        {
            "item_name": "телевизор",
            "chosen_product_name": "Телевизор Crown 32FB02AWH SMART TV",
            "store_brand": "Zora",
        }
    )
    # Bare staple row → plain product type (never «Lidl мляко»)
    assert format_simple_product_line(
        {
            "item_name": "мляко",
            "chosen_product_name": "мляко",
            "store_brand": "Lidl",
        }
    ) == "Прясно мляко"
    # Named private label from catalog
    assert "Pilos" in format_simple_product_line(
        {
            "item_name": "мляко",
            "chosen_product_name": "Pilos Прясно мляко 3.6% 1 л",
            "store_brand": "Lidl",
        }
    )


def test_format_answer_simple_eur_and_savings() -> None:
    from bg_brochure.graph.format_answer import format_ranking_answer

    text = format_ranking_answer(
        {
            "best_store_brand": "Lidl",
            "savings_bgn": 1.5,
            "best_total_bgn": 2.0,
            "baseline_cart_total_bgn": 3.5,
            "city_filter": "Sofia",
            "ranked_baskets": [
                {
                    "store_brand": "Lidl",
                    "total_bgn": 2.0,
                    "is_complete": True,
                    "line_items": [
                        {
                            "is_matched": True,
                            "item_name": "мляко",
                            "chosen_product_name": "Pilos Прясно мляко 3.6% 1 л",
                            "line_total_bgn": 2.0,
                            "baseline_line_total_bgn": 3.5,
                            "source": "broshura_bg",
                            "confidence": 0.9,
                        }
                    ],
                },
                {
                    "store_brand": "Kaufland",
                    "total_bgn": 2.4,
                    "is_complete": True,
                    "line_items": [
                        {
                            "is_matched": True,
                            "item_name": "мляко",
                            "chosen_product_name": "K-Classic Прясно мляко 3% 1 л",
                            "line_total_bgn": 2.4,
                            "baseline_line_total_bgn": 3.5,
                            "source": "broshura_bg",
                            "confidence": 0.9,
                        }
                    ],
                },
            ],
        }
    )
    assert "Най-евтини опции" in text
    assert "Lidl:" in text
    assert "от " in text and " на " in text
    assert "Pilos" in text
    assert "€" in text
    assert "BGN" not in text
    assert "ще спестиш" in text
    assert "maps" in text.casefold() or "google.com/maps" in text
    assert "Lidl мляко" not in text
    # FOMO / urgency line present
    assert "намини" in text.casefold() or "отлагай" in text.casefold() or "днес" in text


def test_format_answer_no_fake_savings_without_baseline() -> None:
    from bg_brochure.graph.format_answer import format_ranking_answer

    text = format_ranking_answer(
        {
            "best_store_brand": "Lidl",
            "savings_bgn": 0,
            "best_total_bgn": 2.0,
            "baseline_cart_total_bgn": 0,
            "ranked_baskets": [
                {
                    "store_brand": "Lidl",
                    "total_bgn": 2.0,
                    "line_items": [
                        {
                            "is_matched": True,
                            "item_name": "мляко",
                            "chosen_product_name": "мляко",
                            "line_total_bgn": 2.0,
                            "source": "inbox_json",
                            "confidence": 0.95,
                        }
                    ],
                }
            ],
        }
    )
    assert "ще спестиш" not in text.casefold()
    assert "Най-добрата цена" in text or "Най-евтини опции" in text
    assert "€" in text


def test_format_answer_app_exclusive_disclaimer() -> None:
    from bg_brochure.constants import APP_EXCLUSIVE_DISCLAIMER_BG
    from bg_brochure.graph.format_answer import format_ranking_answer

    text = format_ranking_answer(
        {
            "best_store_brand": "Lidl",
            "savings_bgn": 0.5,
            "best_total_bgn": 2.0,
            "baseline_cart_total_bgn": 2.5,
            "ranked_baskets": [
                {
                    "store_brand": "Lidl",
                    "total_bgn": 2.0,
                    "line_items": [
                        {
                            "is_matched": True,
                            "item_name": "мляко",
                            "chosen_product_name": "мляко Lidl Plus",
                            "line_total_bgn": 2.0,
                            "source": "lidl_plus_app",
                            "confidence": 0.9,
                        }
                    ],
                }
            ],
        }
    )
    assert "приложението" in text or APP_EXCLUSIVE_DISCLAIMER_BG[:20] in text


def test_format_answer_electronics_secondary_disclaimer() -> None:
    """kolkostruva doesn't cover electronics — flag it as secondary/lower-trust."""
    from bg_brochure.constants import ELECTRONICS_SECONDARY_DISCLAIMER_BG
    from bg_brochure.graph.format_answer import format_ranking_answer

    text = format_ranking_answer(
        {
            "best_store_brand": "Zora",
            "savings_bgn": 20.0,
            "best_total_bgn": 479.0,
            "baseline_cart_total_bgn": 499.0,
            "ranked_baskets": [
                {
                    "store_brand": "Zora",
                    "total_bgn": 479.0,
                    "line_items": [
                        {
                            "is_matched": True,
                            "item_name": "телевизор",
                            "chosen_product_name": "Samsung UE43DU7172 Smart TV 43\"",
                            "line_total_bgn": 479.0,
                            "baseline_line_total_bgn": 499.0,
                            "source": "broshura_bg",
                            "confidence": 0.9,
                        }
                    ],
                }
            ],
        }
    )
    assert ELECTRONICS_SECONDARY_DISCLAIMER_BG in text


def test_format_answer_no_electronics_disclaimer_for_groceries() -> None:
    from bg_brochure.constants import ELECTRONICS_SECONDARY_DISCLAIMER_BG
    from bg_brochure.graph.format_answer import format_ranking_answer

    text = format_ranking_answer(
        {
            "best_store_brand": "Lidl",
            "savings_bgn": 0.4,
            "best_total_bgn": 2.0,
            "baseline_cart_total_bgn": 2.4,
            "ranked_baskets": [
                {
                    "store_brand": "Lidl",
                    "total_bgn": 2.0,
                    "line_items": [
                        {
                            "is_matched": True,
                            "item_name": "мляко",
                            "chosen_product_name": "Прясно мляко 1.5%",
                            "line_total_bgn": 2.0,
                            "baseline_line_total_bgn": 2.4,
                            "source": "kolkostruva_promo",
                            "confidence": 0.9,
                        }
                    ],
                }
            ],
        }
    )
    assert ELECTRONICS_SECONDARY_DISCLAIMER_BG not in text


def test_eur_to_bgn_rate() -> None:
    assert eur_to_internal_bgn(1.0) == round(OFFICIAL_EUR_TO_BGN, 2)


def postgres_ready() -> bool:
    try:
        with connection_context() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 AS ok")
                return cursor.fetchone() is not None
    except Exception:
        return False


@pytest.mark.skipif(not postgres_ready(), reason="Postgres not up")
def test_run_cli_confirm_flow(capsys: pytest.CaptureFixture[str]) -> None:
    # Without confirm → pending list
    code = run_run_cli(
        [
            "--message",
            "2 л мляко, 10 яйца, 1 кг ориз",
            "--format",
            "json",
        ]
    )
    out = capsys.readouterr().out
    assert code == EXIT_OK
    pending = json.loads(out)
    assert pending.get("final_answer")
    assert "confirm" in pending["final_answer"].casefold() or pending.get(
        "needs_confirmation", True
    )

    # With confirm → ranking attempt
    code2 = run_run_cli(
        [
            "--message",
            "2 л мляко, 10 яйца, 1 кг ориз",
            "--confirm",
            "--format",
            "json",
        ]
    )
    out2 = capsys.readouterr().out
    assert code2 == EXIT_OK
    done = json.loads(out2)
    assert done.get("confirmed") is True
    assert done.get("ranking") is not None or done.get("errors")
