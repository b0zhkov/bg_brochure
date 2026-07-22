"""Node A: classify user intent (rule-based, no LLM required)."""

from __future__ import annotations

import re

from bg_brochure.graph.state import ShoppingGraphState

_SPLIT_KEYWORDS = (
    "split",
    "раздели",
    "два магазина",
    "2 магазина",
    "двата",
    "между магазини",
    "multi-shop",
    "multi shop",
)
_GEO_KEYWORDS = (
    "близо",
    "разстояние",
    "directions",
    "карта",
    "maps",
    "локация",
    "location",
    "колко е далеч",
)
_COMPARE_KEYWORDS = (
    "сравни",
    "сравнение",
    "compare",
    "versus",
    " vs ",
    " vs.",
    " срещу ",
    " или ",
)
# «A vs B» / «A срещу B» without explicit compare verb
_VS_PATTERN = re.compile(
    r".+\s+(?:vs\.?|versus|срещу|или)\s+.+",
    re.IGNORECASE | re.UNICODE,
)


def classify_mode(user_input: str) -> str:
    """Return single | split | geo | compare from free-text cues."""
    text = user_input.casefold()
    # Compare before split: «сравни A и B» must not become multi-shop split
    for keyword in _COMPARE_KEYWORDS:
        if keyword in text:
            # «или» alone is weak — require product-like length
            if keyword.strip() == "или" and not _VS_PATTERN.search(user_input):
                continue
            return "compare"
    if _VS_PATTERN.search(user_input):
        return "compare"
    for keyword in _SPLIT_KEYWORDS:
        if keyword in text:
            return "split"
    for keyword in _GEO_KEYWORDS:
        if keyword in text:
            return "geo"
    return "single"


def node_classify(state: ShoppingGraphState) -> dict:
    """LangGraph node: set mode from user_input (preserve forced mode)."""
    if state.get("mode"):
        return {"mode": state["mode"], "errors": list(state.get("errors") or [])}
    user_input = state.get("user_input") or ""
    mode = classify_mode(user_input)
    return {"mode": mode, "errors": list(state.get("errors") or [])}
