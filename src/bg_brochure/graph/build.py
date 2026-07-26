"""Compile and run the shopping LangGraph."""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from bg_brochure.graph.classify import node_classify
from bg_brochure.graph.confirm import node_confirm_gate, route_after_confirm
from bg_brochure.graph.format_answer import node_format_answer
from bg_brochure.graph.normalize_list import node_normalize_list
from bg_brochure.graph.retrieve_rank import node_retrieve_and_rank
from bg_brochure.graph.state import ShoppingGraphState
from bg_brochure.graph.ui_hints import build_ui_hints, is_simple_single_item


def _is_confident_simple_item(shopping_list: list[dict[str, Any]]) -> bool:
    """Simple single-item list whose parse we're actually confident about.

    Excludes items flagged needs_confirmation (e.g. best-effort decoded from
    Latin-script/transliterated input) — those must go through the
    confirm_product stage rather than skip straight to ranking.
    """
    return is_simple_single_item(shopping_list) and not shopping_list[0].get(
        "needs_confirmation"
    )


def build_shopping_graph():
    """Build the compiled shopping state machine."""
    graph = StateGraph(ShoppingGraphState)
    graph.add_node("classify", node_classify)
    graph.add_node("normalize", node_normalize_list)
    graph.add_node("confirm", node_confirm_gate)
    graph.add_node("retrieve", node_retrieve_and_rank)
    graph.add_node("format", node_format_answer)

    graph.add_edge(START, "classify")
    graph.add_edge("classify", "normalize")
    graph.add_edge("normalize", "confirm")
    graph.add_conditional_edges(
        "confirm",
        route_after_confirm,
        {
            "retrieve": "retrieve",
            "end_pending": END,
        },
    )
    graph.add_edge("retrieve", "format")
    graph.add_edge("format", END)
    return graph.compile()


def run_shopping_graph(
    user_input: str,
    confirmed: bool = False,
    shopping_list: list[dict[str, Any]] | None = None,
    lat: float | None = None,
    lon: float | None = None,
    radius_km: float = 5.0,
    city: str | None = None,
    mode: str | None = None,
    auto_confirm_simple: bool = False,
    require_city: bool = False,
) -> ShoppingGraphState:
    """Execute one graph pass and return final state with ui_hints.

    auto_confirm_simple: if True and list has exactly one item, skip confirm gate.
    require_city: if True and no city/lat/lon, stop before rank with city chips.
    """
    app = build_shopping_graph()
    initial: ShoppingGraphState = {
        "user_input": user_input,
        "confirmed": confirmed,
        "lat": lat,
        "lon": lon,
        "radius_km": radius_km,
        "city": city,
        "errors": [],
    }
    if shopping_list is not None:
        initial["shopping_list"] = shopping_list
    if mode is not None:
        initial["mode"] = mode

    # Pre-normalize for auto-confirm decision when list not pre-supplied
    if auto_confirm_simple and not confirmed:
        from bg_brochure.graph.classify import classify_mode
        from bg_brochure.graph.normalize_list import normalize_shopping_list

        preview = shopping_list or normalize_shopping_list(user_input)
        mode_guess = mode or classify_mode(user_input)
        # Compare (2–3 models) and confident single-item skip confirm.
        # A single item flagged needs_confirmation (e.g. best-effort
        # transliterated from Latin script) must NOT auto-skip — it goes
        # through the confirm_product stage instead (see graph/ui_hints.py).
        if _is_confident_simple_item(preview) or (
            mode_guess == "compare" and 2 <= len(preview) <= 3
        ):
            initial["confirmed"] = True
            if shopping_list is None:
                initial["shopping_list"] = preview
            if mode is None and mode_guess == "compare":
                initial["mode"] = "compare"

    # City gate: do not invent a city; surface chips and skip rank
    if require_city and not city and (lat is None or lon is None):
        from bg_brochure.graph.normalize_list import normalize_shopping_list

        items = shopping_list or normalize_shopping_list(user_input)
        mode_value = mode or "single"
        simple = _is_confident_simple_item(items)
        # Simple price Qs only need city; multi-item still needs list confirm after city
        needs_list_confirm = not (auto_confirm_simple and simple) and not confirmed
        state: ShoppingGraphState = {
            "user_input": user_input,
            "mode": mode_value,
            "confirmed": bool(confirmed or (auto_confirm_simple and simple)),
            "shopping_list": items,
            "needs_confirmation": needs_list_confirm,
            "needs_city": True,
            "lat": lat,
            "lon": lon,
            "radius_km": radius_km,
            "city": city,
            "errors": [],
            "final_answer": "",
            "pending_message": "",
        }
        hints = build_ui_hints(state)
        state["final_answer"] = hints.get("reply_text") or ""
        state["pending_message"] = state["final_answer"]
        state["ui_hints"] = hints
        return state

    result = app.invoke(initial)
    state_out: ShoppingGraphState = dict(result)  # type: ignore[assignment]
    state_out["needs_city"] = not bool(city) and (
        lat is None or lon is None
    )
    state_out["ui_hints"] = build_ui_hints(state_out)
    # Prefer presentation reply text when pending/confirm
    if state_out.get("ui_hints", {}).get("reply_text") and (
        state_out.get("needs_confirmation") or state_out.get("needs_city")
    ):
        # Keep ranking final_answer; only override for pending/city stages
        stage = state_out["ui_hints"].get("stage")
        if stage in {"confirm", "confirm_product", "ask_city"}:
            state_out["final_answer"] = state_out["ui_hints"]["reply_text"]
    return state_out
