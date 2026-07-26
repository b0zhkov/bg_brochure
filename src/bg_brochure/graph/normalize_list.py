"""Node B: normalize free-text shopping list into structured items."""

from __future__ import annotations

import json
import re
from typing import Any

from bg_brochure.constants import DEFAULT_ITEM_QUANTITY
from bg_brochure.graph.state import ShoppingGraphState

# "2 л мляко" / "10 яйца" / "1кг ориз"
_QTY_UNIT_NAME = re.compile(
    r"^\s*(\d+(?:[.,]\d+)?)\s*"
    r"(кг|kg|г|g|л|l|ml|мл|бр\.?|pcs)?\s*"
    r"(.+?)\s*$",
    re.IGNORECASE | re.UNICODE,
)
_QTY_NAME = re.compile(
    r"^\s*(\d+(?:[.,]\d+)?)\s+(.+?)\s*$",
    re.UNICODE,
)


def clean_ocr_noise(text: str) -> str:
    """Light cleanup for vision/OCR shopping-list dumps."""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    # Strip common vision wrappers / model chatter
    for marker in (
        "[Image]",
        "[image]",
        "[IMAGE]",
        "User text:",
        "Shopping list:",
        "Списък:",
        "Списък за пазаруване:",
        "Here is the shopping list:",
        "The shopping list:",
        "I can see the following items:",
        "Extracted items:",
        "OCR:",
    ):
        cleaned = cleaned.replace(marker, "\n")
    # Drop vision-model preamble lines
    drop_line = re.compile(
        r"^(here('s| is)|this (is|looks|appears)|i (see|can see|found)|"
        r"the (image|photo|list)|extracted|transcribed)\b",
        re.IGNORECASE,
    )
    # Bullet/number prefixes on lines
    lines: list[str] = []
    for line in cleaned.split("\n"):
        line = re.sub(r"^\s*[-*•–—▪▸►]\s*", "", line)
        line = re.sub(r"^\s*\d+[.)]\s*", "", line)
        line = re.sub(r"^\s*\[\s*[xX ]\s*\]\s*", "", line)  # checkbox
        line = line.strip(" \t.")
        if not line or drop_line.match(line):
            continue
        lines.append(line)
    return "\n".join(lines) if lines else text.strip()


# Cheapest / price-intent adjectives (incl. common typos: най-евтния without и)
_CHEAPEST_ADJECTIVE = re.compile(
    r"\b("
    r"най[\s\-]?евт[а-яa-z]*|"  # най-евтиното, най-евтния (typo), …
    r"найевт[а-яa-z]*|"
    r"най[\s\-]?изгод[а-яa-z]*|"
    r"най[\s\-]?ниск[а-яa-z]*|"
    r"евтините|евтиното|евтини|евтино|"
    r"cheapest|promo|промо"
    r")\b",
    re.IGNORECASE | re.UNICODE,
)

_PRICE_LEAD_IN = re.compile(
    r"^\s*("
    r"списък\s*:|"
    r"искам\s*:|"
    r"трябва\s+ми\s*:?|"
    r"нужен\s+ми\s+е\s*:?|нужна\s+ми\s+е\s*:?|"
    r"list\s*:|"
    r"need\s*:|"
    # «къде (мога) (да) (си) купя/взема/намеря …» — flexible verb phrasing
    r"къде\s+(?:мога\s+да\s+|да\s+)?(?:си\s+)?(?:купя|взема|намеря)|"
    # «(аз) (си) търся …» / «искам да (си) купя/намеря …» — first-person intent
    r"(?:аз\s+)?(?:си\s+)?търся|"
    r"искам\s+да\s+(?:си\s+)?(?:купя|намеря|взема)|"
    r"where\s+can\s+i\s+(?:find|buy|get)|"
    r"i(?:'m|\s+am)\s+(?:looking|searching)\s+for|"
    r"cheapest"
    r")\s*",
    re.IGNORECASE | re.UNICODE,
)

# Small-talk openers before the real question: «здравей! къде …», «hi, …»
_GREETING_PREFIX = re.compile(
    r"^\s*(?:"
    r"здравей(?:те)?|здрасти|здрасте|хей|ало|"
    r"добър\s+ден|добро\s+утро|добър\s+вечер|"
    r"hi|hello|hey|"
    r"good\s+(?:morning|afternoon|evening)"
    r")\s*[!.,]*\s*",
    re.IGNORECASE | re.UNICODE,
)


def split_list_fragments(user_input: str) -> list[str]:
    """Split user text into candidate list fragments."""
    text = clean_ocr_noise(user_input)
    # Drop a small-talk opener («здравей! …») before the real question.
    # Loop in case of a doubled greeting («Здравей! Хей, …»).
    previous = None
    while previous != text:
        previous = text
        text = _GREETING_PREFIX.sub("", text, count=1).strip(" :,?!")
    # Drop common Bulgarian / English lead-ins and price-question wrappers
    text = _PRICE_LEAD_IN.sub("", text).strip(" :,?!")
    # Strip leading cheapest-adjective runs (incl. typos like «най-евтния»)
    text = re.sub(
        rf"^\s*{_CHEAPEST_ADJECTIVE.pattern}\s*",
        "",
        text,
        count=1,
        flags=re.IGNORECASE | re.UNICODE,
    ).strip(" :,?!")
    # Drop trailing "тази седмица" / "днес" style tails from single-product questions
    text = re.sub(
        r"\s+(тази седмица|this week|в момента|днес|сега|today|now)\s*[.?!]?\s*$",
        "",
        text,
        flags=re.IGNORECASE,
    )
    # Compare mode: «сравни A vs B» / «A срещу B» / «A или B»
    compare_body = re.sub(
        r"^\s*(сравни|сравнение|compare)\s*:?\s*",
        "",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    if re.search(r"\s+(?:vs\.?|versus|срещу)\s+", compare_body, re.I):
        parts = re.split(
            r"\s+(?:vs\.?|versus|срещу)\s+",
            compare_body,
            flags=re.IGNORECASE | re.UNICODE,
        )
        cleaned = [p.strip(" :,-") for p in parts if p.strip(" :,-")]
        if 2 <= len(cleaned) <= 3:
            return cleaned
    # «сравни A и B и C» (2–3 models) — prefer explicit compare lead-in
    if re.match(r"^\s*(сравни|compare)\b", text, re.I):
        body = compare_body
        parts = re.split(r"\s+и\s+|,|;|\s+or\s+", body, flags=re.I)
        cleaned = [p.strip(" :,-") for p in parts if p.strip(" :,-")]
        if 2 <= len(cleaned) <= 3:
            return cleaned
    parts = re.split(r"[,;\n]| и | & ", text)
    return [part.strip() for part in parts if part.strip()]


def strip_intent_prefix(fragment: str) -> str:
    """Remove leading intent words like 'раздели' from a list fragment."""
    text = fragment.strip()
    prefixes = (
        "раздели",
        "split",
        "искам",
        "трябва",
        "нужно",
        "list",
    )
    low = text.casefold()
    for prefix in prefixes:
        if low.startswith(prefix):
            text = text[len(prefix) :].strip(" :,-")
            low = text.casefold()
    return text


# Budget: «до 500», «max 500», «под 500 лв», «до 500€»
_BUDGET_PATTERN = re.compile(
    r"(?:\bдо\b|\bпод\b|\bmax\b|\bmaximum\b|\bupto\b|\bup to\b)\s*"
    r"(\d+(?:[.,]\d+)?)\s*(?:лв\.?|bgn|€|eur)?",
    re.IGNORECASE | re.UNICODE,
)
# Size: «над 43», «≥43», «поне 43"», «min 43 inch», «от 55 инча»
_MIN_INCH_PATTERN = re.compile(
    r"(?:(?:\bнад\b|\bпоне\b|\bот\b|\bmin\b|\bminimum\b|≥|>=)\s*"
    r"(\d{2})\s*(?:\"|''|″|inch|инч\w*)?|"
    r"(\d{2})\s*(?:\"|''|″|inch|инч\w*)\s*(?:\+|и\s+нагоре)?)",
    re.IGNORECASE | re.UNICODE,
)
# Brand preference: «само Samsung», «only LG», «марка: Sony»
_BRAND_ONLY_PATTERN = re.compile(
    r"(?:"
    r"(?:\bсамо\b|\bonly\b|\bjust\b|\bмарка\b|\bbrand\b)\s*:?\s*"
    r"([A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё0-9\-]{1,20})"
    r"|"
    r"([A-Za-z][A-Za-z0-9\-]{1,20})\s+only\b"
    r")",
    re.IGNORECASE | re.UNICODE,
)

# Known brands for freer matching (also used when brand is embedded in query)
_KNOWN_BRAND_ALIASES: dict[str, str] = {
    "samsung": "samsung",
    "самсунг": "samsung",
    "lg": "lg",
    "елджи": "lg",
    "sony": "sony",
    "сони": "sony",
    "philips": "philips",
    "филипс": "philips",
    "hisense": "hisense",
    "хайсенс": "hisense",
    "tcl": "tcl",
    "xiaomi": "xiaomi",
    "сяоми": "xiaomi",
    "apple": "apple",
    "lenovo": "lenovo",
    "леново": "lenovo",
    "hp": "hp",
    "dell": "dell",
    "asus": "asus",
    "acer": "acer",
    "bosch": "bosch",
    "бош": "bosch",
    "siemens": "siemens",
    "whirlpool": "whirlpool",
    "beko": "beko",
    "gorenje": "gorenje",
    "crown": "crown",
}


def extract_item_filters(
    text: str,
) -> tuple[str, float | None, int | None, str | None]:
    """Pull optional max budget / min diagonal / brand out of free text.

    Returns (cleaned_text, max_price_bgn, min_inches, preferred_brand).
    """
    max_price: float | None = None
    min_inches: int | None = None
    preferred_brand: str | None = None
    cleaned = text

    budget = _BUDGET_PATTERN.search(cleaned)
    if budget:
        try:
            max_price = float(budget.group(1).replace(",", "."))
        except ValueError:
            max_price = None
        cleaned = (cleaned[: budget.start()] + " " + cleaned[budget.end() :]).strip()

    size = _MIN_INCH_PATTERN.search(cleaned)
    if size:
        raw = size.group(1) or size.group(2)
        try:
            inches = int(raw)
            if 15 <= inches <= 100:
                min_inches = inches
        except (TypeError, ValueError):
            pass
        cleaned = (cleaned[: size.start()] + " " + cleaned[size.end() :]).strip()

    brand_match = _BRAND_ONLY_PATTERN.search(cleaned)
    if brand_match:
        raw_brand = (brand_match.group(1) or brand_match.group(2) or "").strip()
        preferred_brand = normalize_preferred_brand(raw_brand)
        cleaned = (
            cleaned[: brand_match.start()] + " " + cleaned[brand_match.end() :]
        ).strip()

    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" :,-")
    return cleaned, max_price, min_inches, preferred_brand


def normalize_preferred_brand(raw: str | None) -> str | None:
    """Canonical lowercase brand token, or None if empty/unknown filler."""
    if not raw:
        return None
    token = raw.strip().casefold()
    if len(token) < 2:
        return None
    # Drop common fillers mistaken for brands
    if token in {"tv", "лаптоп", "телефон", "марката", "модела", "продукт"}:
        return None
    return _KNOWN_BRAND_ALIASES.get(token, token)


def parse_fragment_to_item(fragment: str) -> dict[str, Any] | None:
    """Parse one fragment into a shopping item dict."""
    if not fragment or len(fragment) < 2:
        return None
    fragment = strip_intent_prefix(fragment)
    if not fragment:
        return None
    # Skip pure intent phrases with no product content
    low = fragment.casefold()
    skip_phrases = {
        "магазина",
        "локация",
        "два магазина",
        "2 магазина",
        "тази седмица",
        "примерно",
        "моля",
        "thanks",
        "благодаря",
    }
    if low in skip_phrases:
        return None
    # Drop filler words often left after OCR / price questions
    # (covers gender/number agreement and typos like «най-евтния»)
    fragment = _CHEAPEST_ADJECTIVE.sub("", fragment).strip(" :,-")
    fragment, max_price, min_inches, preferred_brand = extract_item_filters(fragment)
    if len(fragment) < 2:
        return None
    low = fragment.casefold()

    item: dict[str, Any] | None = None

    match = _QTY_UNIT_NAME.match(fragment)
    if match:
        qty = float(match.group(1).replace(",", "."))
        unit_raw = match.group(2)
        name = match.group(3).strip()
        preferred = normalize_unit_token(unit_raw) if unit_raw else None
        if name:
            if preferred is None:
                preferred = infer_count_unit(name)
            item = {
                "name": name,
                "quantity": qty,
                "preferred_unit": preferred,
            }

    if item is None:
        match_qty = _QTY_NAME.match(fragment)
        if match_qty:
            qty = float(match_qty.group(1).replace(",", "."))
            name = match_qty.group(2).strip()
            if name:
                item = {
                    "name": name,
                    "quantity": qty,
                    # Countables without a unit (10 яйца) → pieces, not packs
                    "preferred_unit": infer_count_unit(name),
                }

    if item is None:
        preferred = infer_count_unit(fragment)
        # Bare "яйца" / "най-евтините яйца" → one typical pack (10 pcs), not 1 egg
        quantity = DEFAULT_ITEM_QUANTITY
        if preferred == "pcs":
            quantity = 10.0
        item = {
            "name": fragment,
            "quantity": quantity,
            "preferred_unit": preferred,
        }

    if max_price is not None:
        item["max_price_bgn"] = max_price
    if min_inches is not None:
        item["min_inches"] = min_inches
    if preferred_brand is not None:
        item["preferred_brand"] = preferred_brand
    # If brand still sits inside the product name (Samsung телевизор), keep it
    # in the name for search, but also set preferred_brand for hard filter.
    if preferred_brand is None and item.get("name"):
        inferred = infer_brand_from_name(str(item["name"]))
        if inferred:
            item["preferred_brand"] = inferred
    return item


def infer_brand_from_name(name: str) -> str | None:
    """If product name starts with / contains a known brand as a filter intent.

    Only sets preferred_brand when brand is an explicit leading token
    (e.g. «Samsung телевизор»), not when it is a model-like mid-string only.
    """
    tokens = normalize_product_name_tokens(name)
    if not tokens:
        return None
    first = tokens[0]
    return _KNOWN_BRAND_ALIASES.get(first)


def normalize_product_name_tokens(name: str) -> list[str]:
    """Whitespace-split casefolded tokens for brand detection."""
    return [t for t in re.split(r"\s+", name.casefold().strip()) if t]


# Product-name hints that are almost always sold/counted as pieces
_COUNT_PRODUCT_MARKERS: tuple[str, ...] = (
    "яйц",  # яйца, яйце
    "egg",
    "банан",
    "banana",
    "домат",
    "tomato",
    "краставиц",
    "cucumber",
)


def infer_count_unit(product_name: str) -> str | None:
    """If name looks countable, return 'pcs'; else None (package count for mass/vol)."""
    low = product_name.casefold()
    for marker in _COUNT_PRODUCT_MARKERS:
        if marker in low:
            return "pcs"
    return None


def normalize_unit_token(unit_raw: str | None) -> str | None:
    """Map Bulgarian/English unit stubs to preferred_unit tokens."""
    if unit_raw is None:
        return None
    token = unit_raw.strip().casefold().rstrip(".")
    mapping = {
        "кг": "kg",
        "kg": "kg",
        "г": "g",
        "g": "g",
        "л": "l",
        "l": "l",
        "ml": "ml",
        "мл": "ml",
        "бр": "pcs",
        "pcs": "pcs",
    }
    return mapping.get(token)


def try_parse_json_list(user_input: str) -> list[dict[str, Any]] | None:
    """If input is a JSON array of items, parse it."""
    text = user_input.strip()
    if not text.startswith("["):
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, list):
        return None
    items: list[dict[str, Any]] = []
    for raw in data:
        if not isinstance(raw, dict) or "name" not in raw:
            continue
        items.append(
            {
                "name": str(raw["name"]),
                "quantity": float(raw.get("quantity", DEFAULT_ITEM_QUANTITY)),
                "preferred_unit": raw.get("preferred_unit"),
            }
        )
    return items or None


def normalize_shopping_list(user_input: str) -> list[dict[str, Any]]:
    """Convert free text or JSON into shopping item dicts."""
    json_items = try_parse_json_list(user_input)
    if json_items is not None:
        return json_items

    from bg_brochure.graph.translit import looks_latin_bulgarian, transliterate_bg

    text = user_input
    was_transliterated = False
    if looks_latin_bulgarian(text):
        text = transliterate_bg(text)
        was_transliterated = True

    items: list[dict[str, Any]] = []
    for fragment in split_list_fragments(text):
        item = parse_fragment_to_item(fragment)
        if item is not None:
            if was_transliterated:
                # Best-effort decode — confirm with the user before ranking
                # (see graph/ui_hints.py confirm_product stage).
                item["needs_confirmation"] = True
            items.append(item)
    return items


def node_normalize_list(state: ShoppingGraphState) -> dict:
    """LangGraph node: build shopping_list from user_input."""
    existing = state.get("shopping_list") or []
    if existing:
        return {
            "shopping_list": existing,
            "needs_confirmation": not bool(state.get("confirmed")),
            "errors": list(state.get("errors") or []),
        }

    user_input = state.get("user_input") or ""
    items = normalize_shopping_list(user_input)
    errors = list(state.get("errors") or [])
    if not items:
        errors.append("Could not parse any shopping items from input.")
    return {
        "shopping_list": items,
        "needs_confirmation": True,
        "errors": errors,
    }
