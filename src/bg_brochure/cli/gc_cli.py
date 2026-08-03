"""CLI: delete expired promotions from the grocery catalog."""

from __future__ import annotations

import argparse
import os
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
from bg_brochure.db.gc import (
    DEFAULT_PRICE_HISTORY_RETENTION_DAYS,
    GcResult,
    delete_expired_promotions,
    prune_price_history,
    quarantine_uncredible_promotions,
)


def build_parser() -> argparse.ArgumentParser:
    """Create the GC CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-gc",
        description="Delete expired promotions; optionally quarantine uncredible prices.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Count expired rows without deleting.",
    )
    parser.add_argument(
        "--quarantine-uncredible",
        action="store_true",
        help="Soft-expire active promotions that fail price sanity (food + tech).",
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


def gc_result_to_dict(result: GcResult) -> dict[str, Any]:
    """Serialize GC outcome for agent/cron JSON."""
    return {
        "deleted_promotions": result.deleted_promotions,
        "remaining_active_promotions": result.remaining_active_promotions,
        "ran_at": result.ran_at.isoformat(),
        "dry_run": result.dry_run,
    }


def format_gc_text(result: GcResult) -> str:
    """Human-readable GC summary."""
    mode = "dry-run" if result.dry_run else "deleted"
    return (
        f"{mode}: expired={result.deleted_promotions} "
        f"active_remaining={result.remaining_active_promotions} "
        f"at={result.ran_at.isoformat()}"
    )


def _price_history_retention_days() -> int:
    raw = os.environ.get("BG_BROCHURE_PRICE_HISTORY_RETENTION_DAYS", "").strip()
    if not raw:
        return DEFAULT_PRICE_HISTORY_RETENTION_DAYS
    try:
        return int(raw)
    except ValueError:
        return DEFAULT_PRICE_HISTORY_RETENTION_DAYS


def run_gc_cli(argv: list[str] | None = None) -> int:
    """Run garbage collection and print counts."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        with connection_context() as connection:
            quarantine_info: dict[str, int] | None = None
            if args.quarantine_uncredible:
                quarantine_info = quarantine_uncredible_promotions(
                    connection,
                    dry_run=args.dry_run,
                )
            result = delete_expired_promotions(
                connection=connection,
                dry_run=args.dry_run,
            )
            pruned_price_history = prune_price_history(
                connection,
                retention_days=_price_history_retention_days(),
                dry_run=args.dry_run,
            )
        payload = gc_result_to_dict(result)
        payload["price_history_pruned"] = pruned_price_history
        if quarantine_info is not None:
            payload["quarantine"] = quarantine_info
        if args.format == FORMAT_TEXT:
            sys.stdout.write(format_gc_text(result))
            sys.stdout.write(f" price_history_pruned={pruned_price_history}")
            if quarantine_info is not None:
                sys.stdout.write(
                    f" quarantine: scanned={quarantine_info.get('scanned')} "
                    f"quarantined={quarantine_info.get('quarantined')}"
                )
            sys.stdout.write("\n")
        else:
            write_json(payload, sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_gc_cli())


if __name__ == "__main__":
    main()
