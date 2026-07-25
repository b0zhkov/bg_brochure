"""CLI: download direct-link brochure PDFs into data/brochures/raw/{chain}/."""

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
from bg_brochure.constants import BROCHURE_DOWNLOAD_SOURCES, FORMAT_JSON, FORMAT_TEXT
from bg_brochure.ingest.download_brochures import (
    download_all_brochures,
    write_download_report,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bg-brochure-download-brochures",
        description=(
            "Check direct-link chain flyer pages and download any new PDF "
            "into data/brochures/raw/{chain}/. See BROCHURE_DOWNLOAD_SOURCES "
            "in constants.py for current per-chain coverage."
        ),
    )
    parser.add_argument(
        "--chain",
        type=str,
        default=None,
        help="Only check this chain (folder name, e.g. temax).",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    return parser


def run_download_brochures_cli(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        sources = BROCHURE_DOWNLOAD_SOURCES
        if args.chain:
            sources = tuple(s for s in sources if s["chain"] == args.chain)

        run = download_all_brochures(sources)
        write_download_report(run)

        payload = {
            "ok": True,
            "downloaded": run.downloaded,
            "unchanged": run.unchanged,
            "skipped": run.skipped,
            "errors": run.errors,
            "results": [
                {
                    "chain": r.chain,
                    "status": r.status,
                    "url": r.url,
                    "pdf_path": r.pdf_path,
                    "note": r.note,
                }
                for r in run.results
            ],
        }
        if args.format == FORMAT_TEXT:
            lines = [
                f"downloaded={run.downloaded} unchanged={run.unchanged} "
                f"skipped={run.skipped} errors={run.errors}",
            ]
            for r in run.results:
                lines.append(f"  {r.chain}: {r.status} — {r.note}")
            sys.stdout.write("\n".join(lines) + "\n")
        else:
            write_json(payload, sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    raise SystemExit(run_download_brochures_cli())


if __name__ == "__main__":
    main()
