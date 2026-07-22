"""CLI: list grocery stores near a lat/lon via PostGIS."""

from __future__ import annotations

import argparse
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
    DEFAULT_NEARBY_LIMIT,
    DEFAULT_NEARBY_RADIUS_KM,
    FORMAT_JSON,
    FORMAT_TEXT,
)
from bg_brochure.db.connection import connection_context
from bg_brochure.db.nearby import find_nearby_stores
from bg_brochure.geo.models import NearbyStore


def build_parser() -> argparse.ArgumentParser:
    """Create the nearby CLI parser."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-nearby",
        description="Find nearest grocery stores to a lat/lon (PostGIS).",
    )
    parser.add_argument("--lat", type=float, required=True, help="Origin latitude.")
    parser.add_argument("--lon", type=float, required=True, help="Origin longitude.")
    parser.add_argument(
        "--radius-km",
        type=float,
        default=DEFAULT_NEARBY_RADIUS_KM,
        help=f"Search radius in km (default: {DEFAULT_NEARBY_RADIUS_KM}).",
    )
    parser.add_argument(
        "--brand",
        type=str,
        default=None,
        help="Optional brand filter (e.g. Lidl).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_NEARBY_LIMIT,
        help=f"Max results (default: {DEFAULT_NEARBY_LIMIT}).",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    return parser


def nearby_store_to_dict(store: NearbyStore) -> dict[str, Any]:
    """Serialize one nearby store for agent JSON."""
    return {
        "id": store.id,
        "brand": store.brand,
        "city": store.city,
        "latitude": store.latitude,
        "longitude": store.longitude,
        "google_maps_url": store.google_maps_url,
        "distance_m": store.distance_m,
        "eta_minutes": store.eta_minutes,
        "osm_id": store.osm_id,
    }


def format_nearby_text(stores: list[NearbyStore], lat: float, lon: float) -> str:
    """Human-readable nearby summary."""
    lines = [f"Origin: {lat}, {lon}", f"Results: {len(stores)}"]
    for index, store in enumerate(stores, start=1):
        lines.append(
            f"  {index}. {store.brand} ({store.city}) — "
            f"{store.distance_m} m / ~{store.eta_minutes} min"
        )
    return "\n".join(lines)


def run_nearby_cli(argv: list[str] | None = None) -> int:
    """Query PostGIS and print nearby stores."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        with connection_context() as connection:
            stores = find_nearby_stores(
                connection=connection,
                latitude=args.lat,
                longitude=args.lon,
                radius_km=args.radius_km,
                brand=args.brand,
                limit=args.limit,
            )
        if args.format == FORMAT_TEXT:
            sys.stdout.write(format_nearby_text(stores, args.lat, args.lon))
            sys.stdout.write("\n")
        else:
            payload = {
                "origin": {"lat": args.lat, "lon": args.lon},
                "radius_km": args.radius_km,
                "count": len(stores),
                "stores": [nearby_store_to_dict(store) for store in stores],
            }
            write_json(payload, sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_nearby_cli())


if __name__ == "__main__":
    main()
