"""Telegram / channel UI hints: buttons and presentation payloads."""

from __future__ import annotations

from typing import Any

from bg_brochure.graph.state import ShoppingGraphState

# Stable callback values (OpenClaw delivers unclaimed callbacks as text)
CALLBACK_CONFIRM = "grocery:confirm"
CALLBACK_EDIT = "grocery:edit"
CALLBACK_ADD = "grocery:add"
CALLBACK_CANCEL = "grocery:cancel"
CALLBACK_SPLIT = "grocery:split"
CALLBACK_DIRECTIONS = "grocery:directions"
CALLBACK_CITY = "grocery:city"
CALLBACK_NEED_LOCATION = "grocery:need_location"
# "Да" reuses CALLBACK_CONFIRM (identical semantics: proceed with this item).
CALLBACK_CONFIRM_PRODUCT_NO = "grocery:confirm_product:no"

CITY_CALLBACKS: tuple[tuple[str, str], ...] = (
    ("София", "grocery:city:Sofia"),
    ("Пловдив", "grocery:city:Plovdiv"),
    ("Варна", "grocery:city:Varna"),
    ("Бургас", "grocery:city:Burgas"),
    ("Друг…", "grocery:city:other"),
)

CITY_ASK_TEXT_BG = (
    "Кажи в кой град пазаруваш (или сподели локация 📍 в Telegram).\n"
    "Ако искаш, мога да запомня града за следващите въпроси."
)

LOCATION_HINT_BG = (
    "За разстояние и посоки: изпрати **локация** (Telegram pin 📍) "
    "или напиши „близо до мен“ след като споделиш pin."
)


def button(label: str, value: str, style: str | None = None) -> dict[str, Any]:
    """One presentation button (OpenClaw message presentation shape)."""
    item: dict[str, Any] = {"label": label, "value": value}
    if style:
        item["style"] = style
    return item


def city_chip_buttons() -> list[dict[str, Any]]:
    """City selection chips."""
    return [button(label, value) for label, value in CITY_CALLBACKS]


def confirm_buttons() -> list[dict[str, Any]]:
    """List confirmation actions."""
    return [
        button("Потвърди", CALLBACK_CONFIRM, style="success"),
        button("Коригирай", CALLBACK_EDIT),
        button("Добави продукт", CALLBACK_ADD),
        button("Отказ", CALLBACK_CANCEL, style="danger"),
    ]


def confirm_product_buttons() -> list[dict[str, Any]]:
    """Yes/no actions for a low-confidence single-item interpretation."""
    return [
        button("Да", CALLBACK_CONFIRM, style="success"),
        button("Не", CALLBACK_CONFIRM_PRODUCT_NO, style="danger"),
    ]


def post_rank_buttons(*, has_location: bool) -> list[dict[str, Any]]:
    """Actions after a ranking answer."""
    buttons = [
        button("Раздели списъка", CALLBACK_SPLIT),
        button("Посоки / карта", CALLBACK_DIRECTIONS),
        button("Друг град", CALLBACK_CITY),
    ]
    # Always offer location when missing — critical for Maps / split travel
    if not has_location:
        buttons.append(button("Сподели локация", CALLBACK_NEED_LOCATION))
    return buttons


def presentation_payload(
    text: str,
    buttons: list[dict[str, Any]],
    *,
    title: str | None = None,
) -> dict[str, Any]:
    """Build OpenClaw --presentation JSON object."""
    blocks: list[dict[str, Any]] = [
        {"type": "text", "text": text},
        {"type": "buttons", "buttons": buttons},
    ]
    payload: dict[str, Any] = {"blocks": blocks}
    if title:
        payload["title"] = title
    return payload


def is_simple_single_item(shopping_list: list[dict[str, Any]]) -> bool:
    """True when list is one product (price-question style)."""
    return len(shopping_list) == 1 and bool(shopping_list[0].get("name"))


def compute_needs_city(state: ShoppingGraphState) -> bool:
    """True when neither city nor coordinates are available."""
    if state.get("city"):
        return False
    if state.get("lat") is not None and state.get("lon") is not None:
        return False
    return True


def build_ui_hints(state: ShoppingGraphState) -> dict[str, Any]:
    """Derive ui_hints + optional presentation from graph state."""
    shopping_list = state.get("shopping_list") or []
    needs_confirmation = bool(state.get("needs_confirmation")) and not bool(
        state.get("confirmed")
    )
    needs_city = compute_needs_city(state)
    has_location = state.get("lat") is not None and state.get("lon") is not None
    ranking = state.get("ranking")
    split_result = state.get("split_result")
    compare_result = state.get("compare_result")
    mode = state.get("mode") or "single"
    final_answer = state.get("final_answer") or state.get("pending_message") or ""
    is_compare = mode == "compare" or bool(compare_result)

    stage = "answer"
    buttons: list[dict[str, Any]] = []
    text = final_answer

    # Low-confidence single item (e.g. decoded from Latin-script/transliterated
    # input) — ask "did I understand this right?" instead of guessing.
    if (
        needs_confirmation
        and shopping_list
        and is_simple_single_item(shopping_list)
        and shopping_list[0].get("needs_confirmation")
        and not is_compare
    ):
        stage = "confirm_product"
        name = shopping_list[0].get("name") or "продукт"
        buttons = confirm_product_buttons()
        text = f"Правилно ли разбрах — търсиш си „{name}“?"
        if needs_city:
            text = f"{text}\n\n{CITY_ASK_TEXT_BG}"
            buttons = buttons + city_chip_buttons()
    # Multi-item: confirm list before city/rank (clearer Telegram UX)
    # Compare mode skips confirm (handled in build.py auto-confirm)
    elif (
        needs_confirmation
        and shopping_list
        and not is_simple_single_item(shopping_list)
        and not is_compare
    ):
        stage = "confirm"
        buttons = confirm_buttons()
        text = format_list_preview_bg(shopping_list)
        if needs_city:
            text = f"{text}\n\n{CITY_ASK_TEXT_BG}"
            buttons = buttons + city_chip_buttons()
    elif needs_city and not ranking and not split_result and not compare_result:
        # Single-product price Qs: city chips when geo context missing
        stage = "ask_city"
        buttons = city_chip_buttons()
        if shopping_list and is_simple_single_item(shopping_list):
            name = shopping_list[0].get("name", "продукт")
            text = f"Търся най-добрата цена за **{name}**.\n\n{CITY_ASK_TEXT_BG}"
        else:
            text = CITY_ASK_TEXT_BG
    elif needs_confirmation and shopping_list and not is_compare:
        stage = "confirm"
        buttons = confirm_buttons()
        text = format_list_preview_bg(shopping_list)
    elif ranking or split_result or compare_result:
        stage = "ranked" if not is_compare else "compare"
        buttons = post_rank_buttons(has_location=has_location)
        if not has_location and mode in {"split", "geo"}:
            text = f"{final_answer}\n\n{LOCATION_HINT_BG}"
    elif state.get("errors"):
        stage = "error"

    suggested = [{"label": b["label"], "value": b["value"]} for b in buttons]
    presentation = (
        presentation_payload(text, buttons) if buttons else None
    )

    return {
        "stage": stage,
        "needs_confirmation": needs_confirmation,
        "needs_city": needs_city,
        "has_location": has_location,
        "simple_single_item": is_simple_single_item(shopping_list),
        "suggested_buttons": suggested,
        "callback_values": {
            "confirm": CALLBACK_CONFIRM,
            "edit": CALLBACK_EDIT,
            "add": CALLBACK_ADD,
            "cancel": CALLBACK_CANCEL,
            "split": CALLBACK_SPLIT,
            "directions": CALLBACK_DIRECTIONS,
            "city": CALLBACK_CITY,
            "need_location": CALLBACK_NEED_LOCATION,
            "cities": {label: value for label, value in CITY_CALLBACKS},
        },
        "presentation": presentation,
        "reply_text": text,
    }


def format_list_preview_bg(shopping_list: list[dict[str, Any]]) -> str:
    """Bulgarian confirmation message for a parsed list."""
    if not shopping_list:
        return "Няма продукти за потвърждение."
    lines = ["Разбрах списъка — потвърди, за да търся цени:"]
    for index, item in enumerate(shopping_list, start=1):
        unit = item.get("preferred_unit") or ""
        qty = item.get("quantity", 1)
        name = item.get("name", "")
        unit_part = f" {unit}" if unit else ""
        lines.append(f"  {index}. {qty}{unit_part} {name}".rstrip())
    lines.append(
        "Натисни **Потвърди**, **Коригирай**, **Добави продукт**, или **Отказ**."
    )
    return "\n".join(lines)
