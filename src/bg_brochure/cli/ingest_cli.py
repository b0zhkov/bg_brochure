"""CLI: ingest deals from broshura.bg or offline JSON into promotions."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from bg_brochure.cli.common import (
    default_format,
    exit_code_for_error,
    success_code,
    write_error_json,
    write_json,
)
from bg_brochure.constants import (
    BROSHURA_DEFAULT_CHAINS,
    FORMAT_JSON,
    FORMAT_TEXT,
    INGEST_DEFAULT_DELAY_MS,
    INGEST_DEFAULT_MAX_PRODUCTS,
    INGEST_DISCOVER_OVERSAMPLE,
)
from bg_brochure.db.connection import connection_context
from bg_brochure.ingest.models import IngestRunResult
from bg_brochure.ingest.pipeline import (
    run_broshura_ingest,
    run_inbox_dir_ingest,
    run_inbox_ingest,
)
from bg_brochure.ingest.report import result_to_report_dict


def build_parser() -> argparse.ArgumentParser:
    """Create the ingest CLI parser."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-ingest",
        description=(
            "Ingest grocery offers into Postgres from broshura.bg "
            "(hubs + RSS + sitemap, grocery-filtered) or offline JSON. "
            "VM-safe: HTTP only, no browsers."
        ),
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--source",
        choices=("broshura",),
        help="Live broshura.bg HTML/XML discovery.",
    )
    source.add_argument(
        "--from-json",
        type=str,
        metavar="PATH",
        help="Offline JSON file of offers (stable fallback).",
    )
    source.add_argument(
        "--from-inbox-dir",
        nargs="?",
        const="__DEFAULT_INBOX__",
        metavar="DIR",
        help=(
            "Ingest all *.json in DIR (default: project data/inbox/). "
            "Successful files move to data/inbox/processed/."
        ),
    )
    parser.add_argument(
        "--chains",
        type=str,
        default=",".join(BROSHURA_DEFAULT_CHAINS),
        help=(
            "Comma-separated chains for hub discovery "
            f"(default: {','.join(BROSHURA_DEFAULT_CHAINS)})."
        ),
    )
    parser.add_argument(
        "--max-products",
        type=int,
        default=INGEST_DEFAULT_MAX_PRODUCTS,
        help=(
            "Max grocery offers to keep "
            f"(default {INGEST_DEFAULT_MAX_PRODUCTS})."
        ),
    )
    parser.add_argument(
        "--delay-ms",
        type=int,
        default=INGEST_DEFAULT_DELAY_MS,
        help=f"Delay between HTTP requests in ms (default {INGEST_DEFAULT_DELAY_MS}).",
    )
    parser.add_argument(
        "--oversample",
        type=int,
        default=INGEST_DISCOVER_OVERSAMPLE,
        help=(
            "When grocery-only, discover this many × max-products IDs "
            f"(default {INGEST_DISCOVER_OVERSAMPLE})."
        ),
    )
    parser.add_argument(
        "--embed",
        action="store_true",
        help="Run local embedding pass for new rows after upsert.",
    )
    parser.add_argument(
        "--include-expired",
        action="store_true",
        help="Keep offers past valid_until (debug only; GC will remove them).",
    )
    parser.add_argument(
        "--grocery-only",
        action=argparse.BooleanOptionalAction,
        default=False,
        help=(
            "Keep food/supermarket sellers only (default: false = all retail: "
            "food, tech, DIY, home, …)."
        ),
    )
    parser.add_argument(
        "--electronics-only",
        action=argparse.BooleanOptionalAction,
        default=False,
        help=(
            "Keep electronics specialists only (Technopolis, Zora, "
            "Technomarket, Maxxmart, TeMax, Interserviz, …)."
        ),
    )
    parser.add_argument(
        "--use-sitemap",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Discover product IDs from broshura product sitemap (default: true).",
    )
    parser.add_argument(
        "--use-rss",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Discover product IDs from update.rss (default: true).",
    )
    parser.add_argument(
        "--use-search-seeds",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Discover via grocery search queries (default: false; noisy).",
    )
    parser.add_argument(
        "--discover-only",
        action="store_true",
        help="Only collect product IDs; do not fetch product pages or write DB.",
    )
    parser.add_argument(
        "--grace-hours",
        type=int,
        default=None,
        help="Soft keep offers expired within N hours (default: constant 36).",
    )
    parser.add_argument(
        "--write-report",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Write data/raw/ingest-last.json after broshura runs (default: true).",
    )
    parser.add_argument(
        "--report-path",
        type=str,
        default=None,
        help="Optional custom report JSON path.",
    )
    parser.add_argument(
        "--no-move-processed",
        action="store_true",
        help="With --from-inbox-dir, leave files in place after success.",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    return parser


def result_to_dict(result: IngestRunResult) -> dict[str, Any]:
    """Serialize ingest run counts for agent/cron JSON."""
    return result_to_report_dict(result)


def format_result_text(result: IngestRunResult) -> str:
    """Human-readable ingest summary."""
    lines = [
        f"source={result.source}",
        f"discovered={result.discovered} fetched={result.fetched}",
        f"extracted={result.extracted} upserted={result.upserted} "
        f"baselines={result.baselines_upserted}",
        f"skipped={result.skipped} "
        f"(expired={result.skipped_expired} "
        f"non_grocery={result.skipped_non_grocery} "
        f"no_extract={result.skipped_no_extract} "
        f"sanity={result.skipped_sanity})",
        f"eur_reinterpreted={result.price_eur_reinterpreted} "
        f"validity_defaulted={result.validity_defaulted} embedded={result.embedded}",
    ]
    if result.discovery_sources:
        parts = [f"{key}={value}" for key, value in result.discovery_sources.items()]
        lines.append("discovery: " + " ".join(parts))
    if result.sellers_seen:
        top = list(result.sellers_seen.items())[:8]
        lines.append(
            "sellers: " + ", ".join(f"{name}={count}" for name, count in top)
        )
    if result.note:
        lines.append(f"note: {result.note}")
    if result.errors:
        lines.append(f"errors={len(result.errors)}")
        for err in result.errors[:5]:
            lines.append(f"  - {err}")
    return "\n".join(lines)


def parse_chains(chains_csv: str) -> list[str]:
    """Split chain list CSV."""
    return [part.strip() for part in chains_csv.split(",") if part.strip()]


def run_ingest_cli(argv: list[str] | None = None) -> int:
    """Run inbox or broshura ingest and print counts."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        report_path = Path(args.report_path) if args.report_path else None

        with connection_context() as connection:
            if args.from_json is not None:
                result = run_inbox_ingest(
                    connection=connection,
                    json_path=Path(args.from_json),
                    run_embed=args.embed,
                )
            elif args.from_inbox_dir is not None:
                inbox_dir = (
                    None
                    if args.from_inbox_dir == "__DEFAULT_INBOX__"
                    else Path(args.from_inbox_dir)
                )
                result = run_inbox_dir_ingest(
                    connection=connection,
                    inbox_dir=inbox_dir,
                    run_embed=args.embed,
                    move_processed=not args.no_move_processed,
                )
            else:
                if args.grocery_only and args.electronics_only:
                    raise ValueError(
                        "Use only one of --grocery-only or --electronics-only"
                    )
                result = run_broshura_ingest(
                    connection=connection,
                    chains=parse_chains(args.chains),
                    max_products=args.max_products,
                    delay_ms=args.delay_ms,
                    run_embed=args.embed,
                    include_expired=args.include_expired,
                    grocery_only=args.grocery_only,
                    electronics_only=args.electronics_only,
                    use_sitemap=args.use_sitemap,
                    use_rss=args.use_rss,
                    use_search_seeds=args.use_search_seeds,
                    grace_hours=args.grace_hours,
                    discover_only=args.discover_only,
                    oversample=args.oversample,
                    write_report=args.write_report,
                    report_path=report_path,
                )

        if args.format == FORMAT_TEXT:
            sys.stdout.write(format_result_text(result))
            sys.stdout.write("\n")
        else:
            write_json(result_to_dict(result), sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_ingest_cli())


if __name__ == "__main__":
    main()
