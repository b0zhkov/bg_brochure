"""CLI: PDF brochure folder → extract → optional Postgres ingest."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from bg_brochure.cli.common import (
    default_format,
    exit_code_for_error,
    success_code,
    write_error_json,
    write_json,
)
from bg_brochure.constants import FORMAT_JSON, FORMAT_TEXT
from bg_brochure.ingest.brochure_pdf import (
    PROCESSED_DIR,
    RAW_DIR,
    discover_processed_pdfs,
    discover_raw_pdfs,
    process_all_processed_brochures,
    process_all_raw_brochures,
    process_brochure_pdf,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bg-brochure-brochures",
        description=(
            "Extract weekly PDF flyers from data/brochures/raw/{chain}/ "
            "into inbox JSON and optionally UPSERT into Postgres."
        ),
    )
    parser.add_argument(
        "--pdf",
        type=str,
        default=None,
        help="Single PDF path (default: all under data/brochures/raw/).",
    )
    parser.add_argument(
        "--raw-dir",
        type=str,
        default=str(RAW_DIR),
        help="Root folder of chain subdirs with PDFs.",
    )
    parser.add_argument(
        "--from-processed",
        action="store_true",
        help=f"Reprocess archived PDFs under {PROCESSED_DIR} (OCR-friendly).",
    )
    parser.add_argument(
        "--chain",
        type=str,
        default=None,
        help="Override seller/chain (else from parent folder name).",
    )
    parser.add_argument(
        "--ocr",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="OCR image-only pages when native text is thin (default: true).",
    )
    parser.add_argument(
        "--ingest",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="UPSERT extracted offers into Postgres (default: false).",
    )
    parser.add_argument(
        "--embed",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="With --ingest, run embeddings (default: true).",
    )
    parser.add_argument(
        "--move-processed",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Move PDF to data/brochures/processed/ after run (default: true).",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    return parser


def run_brochures_cli(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.pdf:
            results = [
                process_brochure_pdf(
                    Path(args.pdf),
                    chain=args.chain,
                    ingest=args.ingest,
                    embed=args.embed,
                    move_processed=args.move_processed and not args.from_processed,
                    use_ocr=args.ocr,
                )
            ]
        elif args.from_processed:
            pdfs = discover_processed_pdfs()
            if not pdfs:
                payload = {
                    "ok": True,
                    "files": 0,
                    "message": f"No PDFs under {PROCESSED_DIR}.",
                }
                if args.format == FORMAT_TEXT:
                    sys.stdout.write(payload["message"] + "\n")
                else:
                    write_json(payload, sys.stdout, pretty=args.pretty)
                return success_code()
            results = process_all_processed_brochures(
                ingest=args.ingest,
                embed=args.embed,
                use_ocr=args.ocr,
            )
        else:
            raw = Path(args.raw_dir)
            pdfs = discover_raw_pdfs(raw)
            if not pdfs:
                payload = {
                    "ok": True,
                    "files": 0,
                    "message": f"No PDFs under {raw}. Drop flyers in raw/{{chain}}/.",
                }
                if args.format == FORMAT_TEXT:
                    sys.stdout.write(payload["message"] + "\n")
                else:
                    write_json(payload, sys.stdout, pretty=args.pretty)
                return success_code()
            results = process_all_raw_brochures(
                raw_dir=raw,
                chain=args.chain,
                ingest=args.ingest,
                embed=args.embed,
                move_processed=args.move_processed,
                use_ocr=args.ocr,
            )

        total_offers = sum(len(r.offers) for r in results)
        total_upserted = sum(r.upserted for r in results)
        payload = {
            "ok": True,
            "files": len(results),
            "offers": total_offers,
            "upserted": total_upserted,
            "results": [
                {
                    "pdf": r.pdf_path,
                    "seller": r.seller_name,
                    "pages": r.pages,
                    "text_chars": r.text_chars,
                    "offers": len(r.offers),
                    "extracted_path": r.extracted_path,
                    "ingested": r.ingested,
                    "upserted": r.upserted,
                    "moved": r.moved_to_processed,
                    "note": r.note,
                    "errors": r.errors,
                }
                for r in results
            ],
        }
        if args.format == FORMAT_TEXT:
            lines = [
                f"files={len(results)} offers={total_offers} upserted={total_upserted}",
            ]
            for r in results:
                lines.append(
                    f"  {r.seller_name}: {len(r.offers)} offers "
                    f"pages={r.pages} text_chars={r.text_chars} "
                    f"ingest={r.upserted} — {r.note}"
                )
                if r.extracted_path:
                    lines.append(f"    json={r.extracted_path}")
                for err in r.errors[:3]:
                    lines.append(f"    ! {err}")
            sys.stdout.write("\n".join(lines) + "\n")
        else:
            write_json(payload, sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    raise SystemExit(run_brochures_cli())


if __name__ == "__main__":
    main()
