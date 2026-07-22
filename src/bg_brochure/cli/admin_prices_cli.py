"""CLI: paste multi-line chain prices into inbox (+ optional ingest)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from bg_brochure.catalog.admin_prices import write_admin_price_pack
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
        prog="bg-brochure-admin-prices",
        description=(
            "Parse admin price paste into data/inbox/*.json. "
            "Line format: Seller | product | price_bgn [| list_price]"
        ),
    )
    parser.add_argument(
        "--text",
        type=str,
        default="",
        help="Multi-line paste body (or use --file / stdin).",
    )
    parser.add_argument(
        "--file",
        type=str,
        default=None,
        help="Read paste from a text file.",
    )
    parser.add_argument(
        "--ingest",
        action="store_true",
        help="Immediately UPSERT into Postgres and embed.",
    )
    parser.add_argument(
        "--no-embed",
        action="store_true",
        help="With --ingest, skip embedding.",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    return parser


def run_admin_prices_cli(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        text = args.text or ""
        if args.file:
            text = Path(args.file).read_text(encoding="utf-8")
        elif not text.strip() and not sys.stdin.isatty():
            text = sys.stdin.read()
        if not text.strip():
            raise ValueError(
                "Provide --text, --file, or pipe lines. "
                "Example: Lidl | мляко 1л | 2.19 | 2.49"
            )
        result = write_admin_price_pack(
            text,
            ingest=args.ingest,
            embed=not args.no_embed,
        )
        payload = {
            "ok": bool(result.offers),
            "parsed_lines": result.parsed_lines,
            "path": result.path,
            "ingested": result.ingested,
            "upserted": result.upserted,
            "offers": result.offers,
            "errors": result.errors,
            "final_answer": (
                f"Записах {result.parsed_lines} оферти"
                + (f" → {result.path}" if result.path else "")
                + (
                    f", upserted={result.upserted}."
                    if result.ingested
                    else ". Пусни inbox ingest или --ingest."
                )
            ),
        }
        if args.format == FORMAT_TEXT:
            sys.stdout.write(str(payload["final_answer"]) + "\n")
            for err in result.errors[:5]:
                sys.stdout.write(f"  ! {err}\n")
        else:
            write_json(payload, sys.stdout, pretty=args.pretty)
        return success_code() if result.offers else 1
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    raise SystemExit(run_admin_prices_cli())


if __name__ == "__main__":
    main()
