"""CLI: search catalog then rank stores (one-shot agent path)."""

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
from bg_brochure.cli.io_models import (
    RequestParseError,
    parse_shopping_list,
    ranking_result_to_dict,
)
from bg_brochure.cli.nearby_cli import nearby_store_to_dict
from bg_brochure.cli.search_cli import baseline_to_dict, product_offer_to_dict
from bg_brochure.constants import (
    DEFAULT_CURRENCY_CODE,
    DEFAULT_MIN_CONFIDENCE,
    DEFAULT_NEARBY_RADIUS_KM,
    DEFAULT_TOP_N,
    FORMAT_JSON,
    FORMAT_TEXT,
)
from bg_brochure.db.connection import connection_context
from bg_brochure.db.nearby import find_nearest_store_for_brand
from bg_brochure.db.search import search_catalog_for_list
from bg_brochure.geo.availability import filter_offers_for_city
from bg_brochure.geo.models import NearbyStore
from bg_brochure.models.results import StoreRankingResult
from bg_brochure.ranking.demo import format_ranking_report
from bg_brochure.ranking.rank import rank_stores


def build_parser() -> argparse.ArgumentParser:
    """Create the quote (search+rank) CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-quote",
        description=(
            "Search active DB deals for a shopping list and rank single stores. "
            "Optional lat/lon attaches nearest branch distance (PostGIS)."
        ),
    )
    parser.add_argument(
        "--shopping-list-json",
        type=str,
        required=True,
        help="JSON array of shopping items.",
    )
    parser.add_argument(
        "--city",
        type=str,
        default=None,
        help="Optional city filter.",
    )
    parser.add_argument(
        "--min-confidence",
        type=float,
        default=DEFAULT_MIN_CONFIDENCE,
        help="Minimum confidence for catalog rows.",
    )
    parser.add_argument(
        "--top-n",
        type=int,
        default=DEFAULT_TOP_N,
        help=f"How many stores to return (default: {DEFAULT_TOP_N}).",
    )
    parser.add_argument(
        "--lat",
        type=float,
        default=None,
        help="Optional user latitude for nearest-branch annotation.",
    )
    parser.add_argument(
        "--lon",
        type=float,
        default=None,
        help="Optional user longitude for nearest-branch annotation.",
    )
    parser.add_argument(
        "--radius-km",
        type=float,
        default=DEFAULT_NEARBY_RADIUS_KM,
        help=f"Geo search radius in km (default: {DEFAULT_NEARBY_RADIUS_KM}).",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
        help="Output format (default: json).",
    )
    parser.add_argument(
        "--pretty",
        action="store_true",
        help="Pretty-print JSON output.",
    )
    parser.add_argument(
        "--use-vector",
        action="store_true",
        help="Enable vector hybrid search (loads embed model; slower cold start).",
    )
    return parser


def validate_location_args(lat: float | None, lon: float | None) -> None:
    """Require both lat and lon together, or neither."""
    if (lat is None) != (lon is None):
        raise RequestParseError("Provide both --lat and --lon, or neither.")


def build_quote_payload(
    ranking_dict: dict[str, Any],
    unmatched_names: list[str],
    offer_count: int,
    baseline_count: int,
    active_as_of: str,
) -> dict[str, Any]:
    """Combine ranking JSON with search metadata for the agent."""
    payload = dict(ranking_dict)
    payload["unmatched_names"] = unmatched_names
    payload["offer_count"] = offer_count
    payload["baseline_count"] = baseline_count
    payload["active_as_of"] = active_as_of
    payload["source"] = "database"
    return payload


def annotate_baskets_with_geo(
    connection: Connection,
    ranking: StoreRankingResult,
    latitude: float,
    longitude: float,
    radius_km: float,
) -> dict[str, NearbyStore | None]:
    """Map store_id → nearest OSM branch of the same brand within radius."""
    annotations: dict[str, NearbyStore | None] = {}
    for basket in ranking.ranked_baskets:
        nearest = find_nearest_store_for_brand(
            connection=connection,
            brand=basket.store_brand,
            latitude=latitude,
            longitude=longitude,
            radius_km=radius_km,
        )
        annotations[basket.store_id] = nearest
    return annotations


def attach_geo_to_ranking_dict(
    ranking_dict: dict[str, Any],
    annotations: dict[str, NearbyStore | None],
    latitude: float,
    longitude: float,
    radius_km: float,
) -> dict[str, Any]:
    """Add nearest_store / distance fields onto ranked_baskets in-place copy."""
    payload = dict(ranking_dict)
    payload["origin"] = {"lat": latitude, "lon": longitude}
    payload["radius_km"] = radius_km
    annotated_baskets: list[dict[str, Any]] = []
    for basket in payload.get("ranked_baskets", []):
        basket_copy = dict(basket)
        nearest = annotations.get(basket_copy.get("store_id"))
        if nearest is None:
            basket_copy["nearest_store"] = None
            basket_copy["distance_m"] = None
            basket_copy["eta_minutes"] = None
            basket_copy["google_maps_url"] = None
        else:
            basket_copy["nearest_store"] = nearby_store_to_dict(nearest)
            basket_copy["distance_m"] = nearest.distance_m
            basket_copy["eta_minutes"] = nearest.eta_minutes
            basket_copy["google_maps_url"] = nearest.google_maps_url
        annotated_baskets.append(basket_copy)
    payload["ranked_baskets"] = annotated_baskets
    return payload


def format_quote_text_with_geo(
    ranking: StoreRankingResult,
    annotations: dict[str, NearbyStore | None],
    unmatched_names: list[str],
) -> str:
    """Text report with optional distance lines."""
    lines = [format_ranking_report(ranking)]
    for basket in ranking.ranked_baskets:
        nearest = annotations.get(basket.store_id)
        if nearest is None:
            continue
        lines.append(
            f"  → {basket.store_brand} nearest branch: "
            f"{nearest.distance_m} m / ~{nearest.eta_minutes} min "
            f"({nearest.google_maps_url})"
        )
    if unmatched_names:
        unmatched = ", ".join(unmatched_names)
        lines.append(f"Unmatched items: {unmatched}")
    return "\n".join(lines)


def run_quote_cli(argv: list[str] | None = None) -> int:
    """Search Postgres, rank stores, optionally annotate with geo."""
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

            apply_all_migrations(connection)
            catalog = search_catalog_for_list(
                connection=connection,
                shopping_list=shopping_list,
                city=args.city,
                min_confidence=args.min_confidence,
                use_vector=True if args.use_vector else None,
            )
            city_offers = filter_offers_for_city(catalog.offers, args.city)
            ranking = rank_stores(
                shopping_list=shopping_list,
                offers=city_offers,
                baselines=catalog.baselines,
                top_n=args.top_n,
                currency_code=DEFAULT_CURRENCY_CODE,
            )
            annotations: dict[str, NearbyStore | None] = {}
            if args.lat is not None and args.lon is not None:
                annotations = annotate_baskets_with_geo(
                    connection=connection,
                    ranking=ranking,
                    latitude=args.lat,
                    longitude=args.lon,
                    radius_km=args.radius_km,
                )

        if args.format == FORMAT_TEXT:
            if annotations:
                report = format_quote_text_with_geo(
                    ranking, annotations, list(catalog.unmatched_names)
                )
            else:
                report = format_ranking_report(ranking)
                if catalog.unmatched_names:
                    unmatched = ", ".join(catalog.unmatched_names)
                    report = f"{report}\nUnmatched items: {unmatched}"
            sys.stdout.write(report)
            sys.stdout.write("\n")
            return success_code()

        ranking_dict = ranking_result_to_dict(ranking)
        ranking_dict["offers"] = [
            product_offer_to_dict(offer) for offer in catalog.offers
        ]
        ranking_dict["baselines"] = [
            baseline_to_dict(baseline) for baseline in catalog.baselines
        ]
        payload = build_quote_payload(
            ranking_dict=ranking_dict,
            unmatched_names=list(catalog.unmatched_names),
            offer_count=len(catalog.offers),
            baseline_count=len(catalog.baselines),
            active_as_of=catalog.active_as_of.isoformat(),
        )
        if args.lat is not None and args.lon is not None:
            payload = attach_geo_to_ranking_dict(
                ranking_dict=payload,
                annotations=annotations,
                latitude=args.lat,
                longitude=args.lon,
                radius_km=args.radius_km,
            )
        write_json(payload, sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_quote_cli())


if __name__ == "__main__":
    main()
