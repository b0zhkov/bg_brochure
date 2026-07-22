"""CLI: user wrong-price feedback → quarantine promotions."""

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
from bg_brochure.db.feedback import FeedbackResult, quarantine_wrong_price
from bg_brochure.db.migrate import apply_all_migrations


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bg-brochure-feedback",
        description=(
            "Report a wrong catalog price: soft-expire matching promotions "
            "so they stop ranking."
        ),
    )
    parser.add_argument(
        "--product",
        type=str,
        default="",
        help="Product name fragment (e.g. мляко, телевизор Samsung).",
    )
    parser.add_argument(
        "--store",
        type=str,
        default=None,
        help="Optional seller/chain (e.g. Lidl, Zora).",
    )
    parser.add_argument(
        "--promo-id",
        type=int,
        default=None,
        help="Optional exact promotions.id to quarantine.",
    )
    parser.add_argument(
        "--user-id",
        type=str,
        default=None,
        help="Telegram peer id (audit log).",
    )
    parser.add_argument(
        "--note",
        type=str,
        default=None,
        help="Optional free-text note from the user.",
    )
    parser.add_argument(
        "--reason",
        type=str,
        default="user_feedback",
        help="Reason tag (default: user_feedback).",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    return parser


def result_to_dict(result: FeedbackResult) -> dict[str, Any]:
    return {
        "ok": result.quarantined > 0 or (result.dry_run and bool(result.matched_ids)),
        "quarantined": result.quarantined,
        "matched_ids": list(result.matched_ids),
        "product_query": result.product_query,
        "store_query": result.store_query,
        "reason": result.reason,
        "dry_run": result.dry_run,
        "final_answer": result.message,
        "message": result.message,
    }


def run_feedback_cli(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        product = (args.product or "").strip()
        if args.promo_id is None and not product:
            raise ValueError("Provide --product and/or --promo-id")
        with connection_context() as connection:
            apply_all_migrations(connection)
            result = quarantine_wrong_price(
                connection,
                product_query=product or f"id:{args.promo_id}",
                store_query=args.store,
                promo_id=args.promo_id,
                dry_run=args.dry_run,
                reason=args.reason,
                user_id=args.user_id,
                note=args.note,
            )
        payload = result_to_dict(result)
        if args.format == FORMAT_TEXT:
            sys.stdout.write(str(payload["final_answer"]) + "\n")
        else:
            write_json(payload, sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    raise SystemExit(run_feedback_cli())


if __name__ == "__main__":
    main()
