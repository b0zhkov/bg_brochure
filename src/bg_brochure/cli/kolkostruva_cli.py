"""CLI: ingest kolkostruva.bg's official daily price feed."""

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
from bg_brochure.constants import FORMAT_JSON, FORMAT_TEXT, KOLKOSTRUVA_BACKFILL_DAYS
from bg_brochure.db.connection import connection_context
from bg_brochure.ingest.kolkostruva import run_kolkostruva_ingest
from bg_brochure.ingest.report import result_to_report_dict


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bg-brochure-kolkostruva",
        description=(
            "Ingest the КЗП чл. 55б official daily price feed republished at "
            "kolkostruva.bg/opendata — Lidl/Kaufland/Billa per-store prices, "
            "aggregated to city-level baselines + promotions. Government open "
            "data: plain HTTP GET, no scraping. ZIPs are cached locally so a "
            "daily cron run only fetches the new day."
        ),
    )
    parser.add_argument(
        "--days",
        type=int,
        default=KOLKOSTRUVA_BACKFILL_DAYS,
        help=(
            "How many days back to try (default backfills the whole rolling "
            f"archive window, {KOLKOSTRUVA_BACKFILL_DAYS}). Use 1-2 for a "
            "daily cron run once backfilled."
        ),
    )
    parser.add_argument(
        "--embed",
        action="store_true",
        help="Run local embedding pass for new rows after upsert.",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    return parser


def run_kolkostruva_cli(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        with connection_context() as connection:
            result = run_kolkostruva_ingest(
                connection=connection,
                days=args.days,
                run_embed=args.embed,
            )
        payload = result_to_report_dict(result)
        if args.format == FORMAT_TEXT:
            lines = [
                f"source={result.source}",
                f"fetched_days={result.fetched} rows={result.discovered}",
                f"drafts={result.extracted} promos_upserted={result.upserted} "
                f"baselines_upserted={result.baselines_upserted}",
                f"note: {result.note}",
            ]
            if result.errors:
                lines.append(f"errors={len(result.errors)}")
                lines.extend(f"  - {err}" for err in result.errors[:5])
            sys.stdout.write("\n".join(lines) + "\n")
        else:
            write_json(payload, sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    raise SystemExit(run_kolkostruva_cli())


if __name__ == "__main__":
    main()
