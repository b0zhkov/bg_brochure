"""CLI: generate broshura seeds + admin drafts from unmatched queries."""

from __future__ import annotations

import argparse
import sys

from bg_brochure.catalog.seeds import generate_from_unmatched
from bg_brochure.cli.common import (
    default_format,
    exit_code_for_error,
    success_code,
    write_error_json,
    write_json,
)
from bg_brochure.constants import FORMAT_JSON, FORMAT_TEXT


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bg-brochure-seeds",
        description=(
            "Aggregate unmatched shopper queries into broshura search seeds "
            "and admin draft price stubs (data/inbox/drafts/)."
        ),
    )
    parser.add_argument("--min-count", type=int, default=1)
    parser.add_argument(
        "--draft-min-count",
        type=int,
        default=2,
        help="Min hits before writing a draft stub row (default 2).",
    )
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument(
        "--no-seeds",
        action="store_true",
        help="Do not write data/raw/extra-search-seeds.txt",
    )
    parser.add_argument(
        "--no-drafts",
        action="store_true",
        help="Do not write data/inbox/drafts/*.json",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    return parser


def run_seeds_cli(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = generate_from_unmatched(
            min_count=args.min_count,
            draft_min_count=args.draft_min_count,
            limit=args.limit,
            write_seeds=not args.no_seeds,
            write_drafts=not args.no_drafts,
        )
        payload = {
            "ok": True,
            "events": result.total_events,
            "unique_names": result.unique_names,
            "top": result.top[:20],
            "seeds_written": result.seeds_written,
            "seeds_path": result.seeds_path,
            "drafts_written": result.drafts_written,
            "drafts_path": result.drafts_path,
            "report_path": result.report_path,
        }
        if args.format == FORMAT_TEXT:
            lines = [
                f"events={result.total_events} unique={result.unique_names}",
                f"seeds={result.seeds_written} path={result.seeds_path}",
                f"drafts={result.drafts_written} path={result.drafts_path}",
            ]
            for row in result.top[:10]:
                lines.append(f"  {row['count']:3d}  {row['name']}")
            sys.stdout.write("\n".join(lines) + "\n")
        else:
            write_json(payload, sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    raise SystemExit(run_seeds_cli())


if __name__ == "__main__":
    main()
