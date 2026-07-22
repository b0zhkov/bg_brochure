"""CLI: search active promotions and baselines for a shopping list."""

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
from bg_brochure.cli.io_models import RequestParseError, parse_shopping_list
from bg_brochure.constants import (
    DEFAULT_MIN_CONFIDENCE,
    FORMAT_JSON,
    FORMAT_TEXT,
)
from bg_brochure.db.connection import connection_context
from bg_brochure.db.search import CatalogSearchResult, search_catalog_for_list
from bg_brochure.models.offers import BaselinePrice, ProductOffer


def build_parser() -> argparse.ArgumentParser:
    """Create the search CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-search",
        description="Search active grocery promotions and baselines in Postgres.",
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
        help="Optional city filter (matches city_label).",
    )
    parser.add_argument(
        "--min-confidence",
        type=float,
        default=DEFAULT_MIN_CONFIDENCE,
        help="Minimum confidence for rows (default 0.0).",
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
    return parser


def product_offer_to_dict(offer: ProductOffer) -> dict[str, Any]:
    """Serialize a ProductOffer for agent JSON."""
    valid_until = offer.valid_until.isoformat() if offer.valid_until else None
    return {
        "product_name": offer.product_name,
        "store_id": offer.store_id,
        "store_brand": offer.store_brand,
        "price_bgn": offer.price_bgn,
        "unit_metric": offer.unit_metric,
        "source": offer.source,
        "confidence": offer.confidence,
        "valid_until": valid_until,
    }


def baseline_to_dict(baseline: BaselinePrice) -> dict[str, Any]:
    """Serialize a BaselinePrice for agent JSON."""
    return {
        "product_name": baseline.product_name,
        "price_bgn": baseline.price_bgn,
        "unit_metric": baseline.unit_metric,
        "source": baseline.source,
        "confidence": baseline.confidence,
        "last_seen_price": baseline.last_seen_price,
    }


def search_result_to_dict(result: CatalogSearchResult) -> dict[str, Any]:
    """Serialize a full catalog search result."""
    return {
        "offers": [product_offer_to_dict(offer) for offer in result.offers],
        "baselines": [baseline_to_dict(baseline) for baseline in result.baselines],
        "unmatched_names": list(result.unmatched_names),
        "active_as_of": result.active_as_of.isoformat(),
        "offer_count": len(result.offers),
        "baseline_count": len(result.baselines),
    }


def format_search_text(result: CatalogSearchResult) -> str:
    """Human-readable search summary."""
    lines = [
        f"Active as of: {result.active_as_of.isoformat()}",
        f"Offers: {len(result.offers)}",
        f"Baselines: {len(result.baselines)}",
    ]
    if result.unmatched_names:
        unmatched = ", ".join(result.unmatched_names)
        lines.append(f"Unmatched: {unmatched}")
    for offer in result.offers:
        lines.append(
            f"  - {offer.product_name} @ {offer.store_brand}: "
            f"{offer.price_bgn} BGN / {offer.unit_metric}"
        )
    return "\n".join(lines)


def run_search_cli(argv: list[str] | None = None) -> int:
    """Parse args, query Postgres, print results."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        raw_list = json.loads(args.shopping_list_json)
        if not isinstance(raw_list, list):
            raise RequestParseError("--shopping-list-json must be a JSON array")
        shopping_list = parse_shopping_list(raw_list)
        with connection_context() as connection:
            result = search_catalog_for_list(
                connection=connection,
                shopping_list=shopping_list,
                city=args.city,
                min_confidence=args.min_confidence,
            )
        if args.format == FORMAT_TEXT:
            sys.stdout.write(format_search_text(result))
            sys.stdout.write("\n")
        else:
            write_json(search_result_to_dict(result), sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_search_cli())


if __name__ == "__main__":
    main()
