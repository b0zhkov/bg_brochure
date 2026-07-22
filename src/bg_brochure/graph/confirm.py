"""Node B.5: confirmation gate before search/rank."""

from __future__ import annotations

from bg_brochure.graph.state import ShoppingGraphState
from bg_brochure.graph.ui_hints import format_list_preview_bg


def format_pending_list(shopping_list: list[dict]) -> str:
    """Human-readable list awaiting confirmation (Bulgarian)."""
    return format_list_preview_bg(shopping_list)


def node_confirm_gate(state: ShoppingGraphState) -> dict:
    """LangGraph node: stop for confirmation unless confirmed flag is set."""
    confirmed = bool(state.get("confirmed"))
    shopping_list = state.get("shopping_list") or []
    if confirmed:
        return {
            "pending_message": "",
            "final_answer": state.get("final_answer") or "",
            "needs_confirmation": False,
        }
    pending = format_pending_list(shopping_list)
    return {
        "pending_message": pending,
        "final_answer": pending,
        "needs_confirmation": True,
    }


def route_after_confirm(state: ShoppingGraphState) -> str:
    """Conditional edge: wait vs continue to retrieve."""
    if state.get("confirmed") and (state.get("shopping_list") or []):
        return "retrieve"
    return "end_pending"
