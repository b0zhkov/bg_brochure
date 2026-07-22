"""CLI: seed store geography from Overpass or a local JSON fixture."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from bg_brochure.cli.common import (
    default_format,
    exit_code_for_error,
    success_code,
    write_error_json,
    write_json,
)
from bg_brochure.config import PROJECT_ROOT
from bg_brochure.constants import (
    CITY_BBOXES,
    DEFAULT_CITY_LABEL,
    FORMAT_JSON,
    FORMAT_TEXT,
    OVERPASS_INTER_CITY_DELAY_SECONDS,
    SAMPLE_STORE_LOCATIONS_MULTI_CITY_RELATIVE_PATH,
    SAMPLE_STORE_LOCATIONS_RELATIVE_PATH,
    SUPPORTED_CITIES,
)
from bg_brochure.db.connection import connection_context
from bg_brochure.db.migrate import apply_all_migrations
from bg_brochure.db.stores import upsert_store_locations
from bg_brochure.geo.models import StoreLocation
from bg_brochure.geo.availability import brand_available_in_city
from bg_brochure.geo.overpass import (
    fetch_overpass_elements,
    load_store_locations_from_json_document,
    parse_store_locations,
)


def build_parser() -> argparse.ArgumentParser:
    """Create the stores-seed CLI parser."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-stores-seed",
        description=(
            "UPSERT supermarket locations into stores (Overpass or JSON). "
            "Does not touch promotions. Supports Sofia, Plovdiv, Varna, Burgas."
        ),
    )
    parser.add_argument(
        "--city",
        type=str,
        default=None,
        help="Single city for Overpass bbox (e.g. Plovdiv).",
    )
    parser.add_argument(
        "--cities",
        type=str,
        default=None,
        help="Comma-separated cities for Overpass (e.g. Sofia,Plovdiv,Varna,Burgas).",
    )
    parser.add_argument(
        "--bbox",
        type=str,
        default=None,
        help="Override bbox south,west,north,east (single city only).",
    )
    parser.add_argument(
        "--from-json",
        type=str,
        default=None,
        help="Load stores from JSON file instead of Overpass.",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    return parser


def resolve_bbox(city: str, bbox_text: str | None) -> tuple[float, float, float, float]:
    """Resolve south,west,north,east from flag or city map."""
    if bbox_text is not None:
        parts = [part.strip() for part in bbox_text.split(",")]
        if len(parts) != 4:
            raise ValueError("--bbox must be south,west,north,east")
        return (
            float(parts[0]),
            float(parts[1]),
            float(parts[2]),
            float(parts[3]),
        )
    key = city.strip().casefold()
    if key not in CITY_BBOXES:
        known = ", ".join(sorted(CITY_BBOXES))
        raise ValueError(f"Unknown city {city!r}; known: {known} or pass --bbox")
    return CITY_BBOXES[key]


def parse_cities_argument(cities_csv: str) -> list[str]:
    """Split and validate a comma-separated city list."""
    raw_parts = [part.strip() for part in cities_csv.split(",") if part.strip()]
    if not raw_parts:
        raise ValueError("--cities must list at least one city")
    validated: list[str] = []
    supported_lookup = {name.casefold(): name for name in SUPPORTED_CITIES}
    for part in raw_parts:
        key = part.casefold()
        if key not in CITY_BBOXES and key not in supported_lookup:
            known = ", ".join(SUPPORTED_CITIES)
            raise ValueError(f"Unknown city {part!r}; supported: {known}")
        display = supported_lookup.get(key, part.title())
        validated.append(display)
    return validated


def load_stores_from_overpass_city(city: str) -> list[StoreLocation]:
    """Fetch and parse Overpass POIs for one city bbox."""
    south, west, north, east = resolve_bbox(city, bbox_text=None)
    elements = fetch_overpass_elements(south, west, north, east)
    return parse_store_locations(elements, default_city=city)


def load_stores_from_json_path(path_text: str) -> list[StoreLocation]:
    """Load store locations from a fixture JSON file."""
    path = Path(path_text)
    document = json.loads(path.read_text(encoding="utf-8"))
    stores = load_store_locations_from_json_document(document)
    return filter_stores_by_availability(stores)


def filter_stores_by_availability(stores: list[StoreLocation]) -> list[StoreLocation]:
    """Drop pins for brand×city pairs not listed as available."""
    return [
        store
        for store in stores
        if brand_available_in_city(store.brand, store.city)
    ]


def seed_overpass_cities(cities: list[str]) -> tuple[list[StoreLocation], dict[str, int]]:
    """Query Overpass for each city; return stores and per-city counts."""
    all_stores: list[StoreLocation] = []
    per_city: dict[str, int] = {}
    for index, city in enumerate(cities):
        if index > 0:
            time.sleep(OVERPASS_INTER_CITY_DELAY_SECONDS)
        city_stores = load_stores_from_overpass_city(city)
        per_city[city] = len(city_stores)
        all_stores.extend(city_stores)
    return all_stores, per_city


def run_stores_seed_cli(argv: list[str] | None = None) -> int:
    """Seed store geography and print counts."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.from_json is not None:
            stores = load_stores_from_json_path(args.from_json)
            source = "json"
            per_city = count_stores_by_city(stores)
            city_label = "multi"
        elif args.cities is not None:
            cities = parse_cities_argument(args.cities)
            stores, per_city = seed_overpass_cities(cities)
            source = "overpass"
            city_label = ",".join(cities)
        else:
            city = args.city if args.city is not None else DEFAULT_CITY_LABEL
            if args.bbox is not None:
                south, west, north, east = resolve_bbox(city, args.bbox)
                elements = fetch_overpass_elements(south, west, north, east)
                stores = parse_store_locations(elements, default_city=city)
            else:
                stores = load_stores_from_overpass_city(city)
            per_city = {city: len(stores)}
            source = "overpass"
            city_label = city

        # Always respect chain×city availability (CSV) for Overpass too
        stores = filter_stores_by_availability(stores)
        per_city = count_stores_by_city(stores)

        with connection_context() as connection:
            apply_all_migrations(connection)
            result = upsert_store_locations(connection, stores)

        payload: dict[str, Any] = {
            "upserted": result.upserted,
            "source": source,
            "city": city_label,
            "cities": per_city,
        }
        if args.format == FORMAT_TEXT:
            sys.stdout.write(
                f"upserted={result.upserted} source={source} cities={per_city}\n"
            )
        else:
            write_json(payload, sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def count_stores_by_city(stores: list[StoreLocation]) -> dict[str, int]:
    """Count stores grouped by city label."""
    counts: dict[str, int] = {}
    for store in stores:
        counts[store.city] = counts.get(store.city, 0) + 1
    return counts


def default_sample_json_path() -> Path:
    """Path to the offline multi-city sample store locations fixture."""
    return PROJECT_ROOT / SAMPLE_STORE_LOCATIONS_MULTI_CITY_RELATIVE_PATH


def default_sofia_sample_json_path() -> Path:
    """Path to the legacy Sofia-only sample fixture."""
    return PROJECT_ROOT / SAMPLE_STORE_LOCATIONS_RELATIVE_PATH


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_stores_seed_cli())


if __name__ == "__main__":
    main()
