"""CLI: embed catalog product names into product_vector."""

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
from bg_brochure.constants import (
    EMBED_BACKEND_AUTO,
    EMBED_BACKEND_LOCAL,
    EMBED_BACKEND_OLLAMA,
    FORMAT_JSON,
    FORMAT_TEXT,
)
from bg_brochure.db.connection import connection_context
from bg_brochure.db.embed_store import EmbedStoreResult, embed_catalog


def build_parser() -> argparse.ArgumentParser:
    """Create the embed CLI parser."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-embed",
        description="Fill product_vector on promotions and baselines (768-d).",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--missing-only",
        action="store_true",
        default=True,
        help="Only rows with NULL product_vector (default).",
    )
    mode.add_argument(
        "--all",
        action="store_true",
        help="Re-embed all rows.",
    )
    parser.add_argument(
        "--backend",
        choices=(EMBED_BACKEND_AUTO, EMBED_BACKEND_OLLAMA, EMBED_BACKEND_LOCAL),
        default=EMBED_BACKEND_AUTO,
        help="Embedding backend (default: auto).",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    return parser


def result_to_dict(result: EmbedStoreResult) -> dict[str, Any]:
    """Serialize embed run counts."""
    return {
        "promotions_updated": result.promotions_updated,
        "baselines_updated": result.baselines_updated,
        "backend": result.backend,
        "model": result.model,
    }


def run_embed_cli(argv: list[str] | None = None) -> int:
    """Embed catalog rows and print counts."""
    parser = build_parser()
    args = parser.parse_args(argv)
    missing_only = not args.all
    try:
        with connection_context() as connection:
            result = embed_catalog(
                connection,
                missing_only=missing_only,
                preferred_backend=args.backend,
            )
        if args.format == FORMAT_TEXT:
            sys.stdout.write(
                f"promotions={result.promotions_updated} "
                f"baselines={result.baselines_updated} "
                f"backend={result.backend} model={result.model}\n"
            )
        else:
            write_json(result_to_dict(result), sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_embed_cli())


if __name__ == "__main__":
    main()
