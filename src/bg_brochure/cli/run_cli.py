"""CLI: run the shopping LangGraph (confirm → retrieve → rank/split → format)."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from bg_brochure.cli.common import (
    default_format,
    exit_code_for_error,
    success_code,
    write_error_json,
    write_json,
)
from bg_brochure.constants import (
    DEFAULT_NEARBY_RADIUS_KM,
    FORMAT_JSON,
    FORMAT_TEXT,
)
from bg_brochure.graph.build import run_shopping_graph


def build_parser() -> argparse.ArgumentParser:
    """Create the graph runner CLI parser."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-run",
        description=(
            "Run the grocery shopping LangGraph: parse list, confirm, "
            "search DB, rank or split, format answer."
        ),
    )
    parser.add_argument(
        "--message",
        type=str,
        required=True,
        help="User message / shopping list text (or JSON array).",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Skip confirmation gate and run search/rank.",
    )
    parser.add_argument(
        "--auto-confirm-simple",
        action="store_true",
        help="Auto-confirm when the list has exactly one product (price Qs).",
    )
    parser.add_argument(
        "--require-city",
        action="store_true",
        help="If no --city and no lat/lon, return city chips instead of ranking.",
    )
    parser.add_argument(
        "--list-json",
        type=str,
        default=None,
        help="Optional explicit shopping list JSON array.",
    )
    parser.add_argument("--lat", type=float, default=None)
    parser.add_argument("--lon", type=float, default=None)
    parser.add_argument(
        "--radius-km",
        type=float,
        default=DEFAULT_NEARBY_RADIUS_KM,
    )
    parser.add_argument("--city", type=str, default=None)
    parser.add_argument(
        "--mode",
        choices=("single", "split", "geo"),
        default=None,
        help="Force mode (default: classify from message).",
    )
    parser.add_argument(
        "--use-vector",
        action="store_true",
        help="Enable vector hybrid search (slower; loads embed model).",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    return parser


def state_to_dict(state: dict[str, Any]) -> dict[str, Any]:
    """Serialize graph state for JSON output."""
    return {
        "mode": state.get("mode"),
        "confirmed": state.get("confirmed"),
        "shopping_list": state.get("shopping_list") or [],
        "unmatched_names": state.get("unmatched_names") or [],
        "ranking": state.get("ranking"),
        "split_result": state.get("split_result"),
        "city": state.get("city"),
        "lat": state.get("lat"),
        "lon": state.get("lon"),
        "needs_city": state.get("needs_city"),
        "needs_confirmation": state.get("needs_confirmation"),
        "final_answer": state.get("final_answer") or "",
        "pending_message": state.get("pending_message") or "",
        "errors": state.get("errors") or [],
        "ui_hints": state.get("ui_hints") or {},
    }


def run_run_cli(argv: list[str] | None = None) -> int:
    """Parse args, run graph, print answer."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        import os

        if args.use_vector:
            os.environ["BG_BROCHURE_USE_VECTOR"] = "1"
        else:
            os.environ.setdefault("BG_BROCHURE_USE_VECTOR", "0")

        shopping_list = None
        if args.list_json:
            shopping_list = json.loads(args.list_json)
            if not isinstance(shopping_list, list):
                raise ValueError("--list-json must be a JSON array")

        state = run_shopping_graph(
            user_input=args.message,
            confirmed=args.confirm,
            shopping_list=shopping_list,
            lat=args.lat,
            lon=args.lon,
            radius_km=args.radius_km,
            city=args.city,
            mode=args.mode,
            auto_confirm_simple=args.auto_confirm_simple,
            require_city=args.require_city,
        )
        if args.format == FORMAT_TEXT:
            sys.stdout.write(state.get("final_answer") or "")
            sys.stdout.write("\n")
        else:
            write_json(state_to_dict(dict(state)), sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_run_cli())


if __name__ == "__main__":
    main()
