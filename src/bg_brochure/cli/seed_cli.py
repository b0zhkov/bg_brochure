"""CLI: seed the grocery catalog database from sample fixtures."""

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
from bg_brochure.constants import DEFAULT_CITY_LABEL, FORMAT_JSON, FORMAT_TEXT
from bg_brochure.db.connection import connection_context
from bg_brochure.db.schema import apply_schema
from bg_brochure.db.seed import SeedResult, seed_sample_catalog


def build_parser() -> argparse.ArgumentParser:
    """Create the seed CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-seed",
        description="Seed stores, promotions, and baselines from sample fixtures.",
    )
    parser.add_argument(
        "--city",
        type=str,
        default=None,
        help=(
            "City label for seeded promotions/baselines. "
            "Default: city-wide (NULL) so demo deals work in all cities. "
            f"Pass e.g. --city {DEFAULT_CITY_LABEL} to scope seed data."
        ),
    )
    parser.add_argument(
        "--no-clear",
        action="store_true",
        help=(
            "Do not delete prior fixture rows before merge "
            "(always keeps broshura/inbox; default clear only removes fixture/demo)."
        ),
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


def seed_result_to_dict(result: SeedResult) -> dict[str, Any]:
    """Serialize seed counts for agent/operator JSON."""
    return {
        "stores_upserted": result.stores_upserted,
        "promotions_inserted": result.promotions_inserted,
        "baselines_inserted": result.baselines_inserted,
        "expired_promotions_inserted": result.expired_promotions_inserted,
    }


def format_seed_text(result: SeedResult) -> str:
    """Human-readable seed summary."""
    return (
        f"stores={result.stores_upserted} "
        f"promotions={result.promotions_inserted} "
        f"baselines={result.baselines_inserted} "
        f"expired_test={result.expired_promotions_inserted}"
    )


def run_seed_cli(argv: list[str] | None = None) -> int:
    """Apply schema, seed fixtures, print counts."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        with connection_context() as connection:
            apply_schema(connection)
            # Empty string from CLI means city-wide (None)
            city = args.city.strip() if args.city else None
            result = seed_sample_catalog(
                connection=connection,
                city_label=city,
                clear_existing=not args.no_clear,
            )
        if args.format == FORMAT_TEXT:
            sys.stdout.write(format_seed_text(result))
            sys.stdout.write("\n")
        else:
            write_json(seed_result_to_dict(result), sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_seed_cli())


if __name__ == "__main__":
    main()
