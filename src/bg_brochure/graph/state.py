"""State schema for the shopping LangGraph."""

from __future__ import annotations

from typing import Any, TypedDict


class ShoppingGraphState(TypedDict, total=False):
    """Shared state passed between graph nodes."""

    user_input: str
    mode: str  # single | split | geo | unknown
    needs_confirmation: bool
    confirmed: bool
    shopping_list: list[dict[str, Any]]
    unmatched_names: list[str]
    ranking: dict[str, Any] | None
    split_result: dict[str, Any] | None
    compare_result: dict[str, Any] | None
    lat: float | None
    lon: float | None
    radius_km: float
    city: str | None
    needs_city: bool
    final_answer: str
    errors: list[str]
    pending_message: str
    ui_hints: dict[str, Any]
