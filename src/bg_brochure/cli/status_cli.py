"""CLI: catalog health snapshot (promos, baselines, stores, last ingest)."""

from __future__ import annotations

import argparse
import sys

from bg_brochure.cli.common import (
    default_format,
    exit_code_for_error,
    success_code,
    write_error_json,
    write_json,
)
from bg_brochure.constants import FORMAT_JSON, FORMAT_TEXT
from bg_brochure.db.catalog_status import (
    collect_catalog_status,
    format_status_text,
    status_to_dict,
)
from bg_brochure.db.connection import connection_context
from bg_brochure.db.migrate import apply_all_migrations


def build_parser() -> argparse.ArgumentParser:
    """Parser for bg-brochure-status."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-status",
        description="Show grocery catalog health (active promos, baselines, stores).",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    parser.add_argument(
        "--strict",
        action="store_true",
        help=(
            "Exit non-zero when base health fails or production SLOs fail "
            "(live promos, food floors, ingest age, vectors, electronics diversity)."
        ),
    )
    return parser


def run_status_cli(argv: list[str] | None = None) -> int:
    """Print catalog status; default exit 0; --strict fails on SLO violations."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        with connection_context() as connection:
            apply_all_migrations(connection)
            status = collect_catalog_status(connection)
        if args.format == FORMAT_TEXT:
            sys.stdout.write(format_status_text(status))
            sys.stdout.write("\n")
        else:
            write_json(status_to_dict(status), sys.stdout, pretty=args.pretty)
        if args.strict:
            if not status.healthy:
                return 1
            if status.active_live_promotions <= 0:
                return 2
            if not status.slo_ok:
                return 3
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_status_cli())


if __name__ == "__main__":
    main()
