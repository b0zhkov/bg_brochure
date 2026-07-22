"""CLI: compare single-store vs 2-store split shopping plans."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from psycopg import Connection

from bg_brochure.cli.common import (
    default_format,
    exit_code_for_error,
    success_code,
    write_error_json,
    write_json,
)
from bg_brochure.cli.io_models import RequestParseError, parse_shopping_list
from bg_brochure.cli.quote_cli import validate_location_args
from bg_brochure.constants import (
    DEFAULT_CURRENCY_CODE,
    DEFAULT_MIN_CONFIDENCE,
    DEFAULT_NEARBY_RADIUS_KM,
    DEFAULT_SPLIT_CANDIDATE_LIMIT,
    DEFAULT_SPLIT_TOP_PLANS,
    FORMAT_JSON,
    FORMAT_TEXT,
    MONEY_DECIMAL_PLACES,
)
from bg_brochure.db.connection import connection_context
from bg_brochure.db.nearby import find_nearest_store_for_brand
from bg_brochure.db.search import search_catalog_for_list
from bg_brochure.geo.availability import filter_offers_for_city
from bg_brochure.models.offers import ProductOffer
from bg_brochure.models.split import ShoppingPlan, SplitComparisonResult
from bg_brochure.ranking.basket import store_brand_for_id
from bg_brochure.ranking.rank import discover_store_ids
from bg_brochure.ranking.split import optimize_split_list


def build_parser() -> argparse.ArgumentParser:
    """Create the split-list CLI parser."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-split",
        description=(
            "Compare cheapest single store vs best 1–2 store split for a list. "
            "Optional lat/lon adds travel distance/ETA."
        ),
    )
    parser.add_argument(
        "--shopping-list-json",
        type=str,
        required=True,
        help="JSON array of shopping items.",
    )
    parser.add_argument("--city", type=str, default=None)
    parser.add_argument(
        "--min-confidence",
        type=float,
        default=DEFAULT_MIN_CONFIDENCE,
    )
    parser.add_argument("--lat", type=float, default=None)
    parser.add_argument("--lon", type=float, default=None)
    parser.add_argument(
        "--radius-km",
        type=float,
        default=DEFAULT_NEARBY_RADIUS_KM,
    )
    parser.add_argument(
        "--candidate-limit",
        type=int,
        default=DEFAULT_SPLIT_CANDIDATE_LIMIT,
    )
    parser.add_argument(
        "--top-plans",
        type=int,
        default=DEFAULT_SPLIT_TOP_PLANS,
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    return parser


def round_money(amount: float) -> float:
    """Round BGN for JSON output."""
    return round(amount, MONEY_DECIMAL_PLACES)


def assignment_to_dict(assignment: Any) -> dict[str, Any]:
    """Serialize one item assignment."""
    return {
        "item_name": assignment.item_name,
        "store_id": assignment.store_id,
        "store_brand": assignment.store_brand,
        "line_total_bgn": round_money(assignment.line_total_bgn),
        "source": assignment.line.source,
    }


def plan_to_dict(plan: ShoppingPlan | None) -> dict[str, Any] | None:
    """Serialize a shopping plan."""
    if plan is None:
        return None
    return {
        "plan_kind": plan.plan_kind,
        "store_ids": list(plan.store_ids),
        "store_brands": list(plan.store_brands),
        "total_bgn": round_money(plan.total_bgn),
        "is_complete": plan.is_complete,
        "missing_item_names": list(plan.missing_item_names),
        "distance_m": plan.distance_m,
        "eta_minutes": plan.eta_minutes,
        "assignments": [assignment_to_dict(item) for item in plan.assignments],
    }


def comparison_to_dict(result: SplitComparisonResult) -> dict[str, Any]:
    """Serialize full split comparison for the agent."""
    saved = result.money_saved_by_split_bgn
    return {
        "currency_code": result.currency_code,
        "baseline_cart_total_bgn": round_money(result.baseline_cart_total_bgn),
        "recommendation": result.recommendation,
        "money_saved_by_split_bgn": (
            round_money(saved) if saved is not None else None
        ),
        "extra_travel_minutes": result.extra_travel_minutes,
        "single_best": plan_to_dict(result.single_best),
        "split_best": plan_to_dict(result.split_best),
        "top_plans": [plan_to_dict(plan) for plan in result.top_plans],
    }


def build_store_distance_map(
    connection: Connection,
    offers: list[ProductOffer],
    latitude: float,
    longitude: float,
    radius_km: float,
) -> dict[str, float]:
    """Map each offer store_id → meters to nearest branch of that brand."""
    distances: dict[str, float] = {}
    for store_id in discover_store_ids(offers):
        brand = store_brand_for_id(store_id, offers)
        nearest = find_nearest_store_for_brand(
            connection=connection,
            brand=brand,
            latitude=latitude,
            longitude=longitude,
            radius_km=radius_km,
        )
        if nearest is not None:
            distances[store_id] = nearest.distance_m
    return distances


def format_plan_text(label: str, plan: ShoppingPlan | None) -> str:
    """One block of text for a plan."""
    if plan is None:
        return f"{label}: (none)"
    brands = " + ".join(plan.store_brands)
    travel = ""
    if plan.eta_minutes is not None and plan.distance_m is not None:
        travel = f" | travel ~{plan.eta_minutes} min ({plan.distance_m} m)"
    coverage = "complete" if plan.is_complete else "incomplete"
    lines = [
        f"{label}: {brands} — {plan.total_bgn:.2f} BGN [{coverage}]{travel}",
    ]
    for assignment in plan.assignments:
        lines.append(
            f"  - {assignment.item_name} @ {assignment.store_brand}: "
            f"{assignment.line_total_bgn:.2f} BGN"
        )
    return "\n".join(lines)


def format_comparison_text(result: SplitComparisonResult) -> str:
    """Human-readable single vs split comparison."""
    lines = [
        "Split-list comparison",
        f"Baseline cart: {result.baseline_cart_total_bgn:.2f} {result.currency_code}",
        f"Recommendation: {result.recommendation}",
    ]
    if result.money_saved_by_split_bgn is not None:
        lines.append(
            f"Money saved by split: {result.money_saved_by_split_bgn:.2f} "
            f"{result.currency_code}"
        )
    if result.extra_travel_minutes is not None:
        lines.append(
            f"Extra travel if split: ~{result.extra_travel_minutes:.1f} min"
        )
    lines.append(format_plan_text("Single best", result.single_best))
    lines.append(format_plan_text("Split best", result.split_best))
    return "\n".join(lines)


def run_split_cli(argv: list[str] | None = None) -> int:
    """Search catalog, optimize split, print comparison."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        validate_location_args(args.lat, args.lon)
        raw_list = json.loads(args.shopping_list_json)
        if not isinstance(raw_list, list):
            raise RequestParseError("--shopping-list-json must be a JSON array")
        shopping_list = parse_shopping_list(raw_list)

        with connection_context() as connection:
            from bg_brochure.db.migrate import apply_all_migrations
            from bg_brochure.ranking.brands import collapse_offers_to_brand_stores

            apply_all_migrations(connection)
            catalog = search_catalog_for_list(
                connection=connection,
                shopping_list=shopping_list,
                city=args.city,
                min_confidence=args.min_confidence,
            )
            city_offers = filter_offers_for_city(catalog.offers, args.city)
            offers = collapse_offers_to_brand_stores(city_offers)
            store_distance_m: dict[str, float] | None = None
            if args.lat is not None and args.lon is not None:
                store_distance_m = build_store_distance_map(
                    connection=connection,
                    offers=offers,
                    latitude=args.lat,
                    longitude=args.lon,
                    radius_km=args.radius_km,
                )

        result = optimize_split_list(
            shopping_list=shopping_list,
            offers=offers,
            baselines=catalog.baselines,
            store_distance_m=store_distance_m,
            candidate_limit=args.candidate_limit,
            top_plans=args.top_plans,
            currency_code=DEFAULT_CURRENCY_CODE,
        )

        if args.format == FORMAT_TEXT:
            sys.stdout.write(format_comparison_text(result))
            sys.stdout.write("\n")
            if catalog.unmatched_names:
                unmatched = ", ".join(catalog.unmatched_names)
                sys.stdout.write(f"Unmatched catalog items: {unmatched}\n")
        else:
            payload = comparison_to_dict(result)
            payload["unmatched_names"] = list(catalog.unmatched_names)
            payload["source"] = "database"
            write_json(payload, sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_split_cli())


if __name__ == "__main__":
    main()
