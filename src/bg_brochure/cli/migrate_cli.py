"""CLI: apply SQL migrations (schema + PostGIS)."""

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
from bg_brochure.constants import FORMAT_JSON, FORMAT_TEXT
from bg_brochure.db.connection import connection_context
from bg_brochure.db.migrate import apply_all_migrations


def build_parser() -> argparse.ArgumentParser:
    """Create the migrate CLI parser."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-migrate",
        description="Apply ordered SQL migrations under sql/.",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    return parser


def run_migrate_cli(argv: list[str] | None = None) -> int:
    """Apply migrations and print applied file names."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        with connection_context() as connection:
            applied = apply_all_migrations(connection)
        payload: dict[str, Any] = {
            "applied": applied,
            "count": len(applied),
        }
        if args.format == FORMAT_TEXT:
            sys.stdout.write("Applied: " + ", ".join(applied) + "\n")
        else:
            write_json(payload, sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_migrate_cli())


if __name__ == "__main__":
    main()
