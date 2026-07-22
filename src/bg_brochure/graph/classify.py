"""Node A: classify user intent (rule-based, no LLM required)."""

from __future__ import annotations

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


def classify_mode(user_input: str) -> str:
    """Return single | split | geo from free-text cues."""
    text = user_input.casefold()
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
