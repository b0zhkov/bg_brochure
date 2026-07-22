"""Agent-facing CLI: rank stores for a shopping list (JSON in / JSON out).

This is the executable surface OpenClaw skills call via ``exec``. It does not
invent prices — the agent must pass a catalog or use ``--use-sample-catalog``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, TextIO

from bg_brochure.cli.io_models import (
    RequestParseError,
    parse_rank_request,
    ranking_result_to_dict,
)
from bg_brochure.constants import DEFAULT_CURRENCY_CODE, DEFAULT_TOP_N
from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.results import StoreRankingResult
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.ranking.demo import format_ranking_report
from bg_brochure.ranking.fixtures_loader import load_sample_catalog
from bg_brochure.ranking.rank import rank_stores

STDIN_PATH_TOKEN = "-"
FORMAT_JSON = "json"
FORMAT_TEXT = "text"
EXIT_OK = 0
EXIT_USAGE_ERROR = 2
EXIT_RUNTIME_ERROR = 1


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-rank",
        description=(
            "Rank Bulgarian grocery stores for a shopping list using "
            "deterministic unit math. Outputs JSON for agent tools."
        ),
    )
    parser.add_argument(
        "--request",
        type=str,
        default=None,
        help="Path to ranking request JSON, or '-' for stdin.",
    )
    parser.add_argument(
        "--shopping-list-json",
        type=str,
        default=None,
        help="Inline JSON array of shopping items (requires a catalog source).",
    )
    parser.add_argument(
        "--use-sample-catalog",
        action="store_true",
        help="Use the built-in sample offers/baselines fixture when omitted.",
    )
    parser.add_argument(
        "--top-n",
        type=int,
        default=DEFAULT_TOP_N,
        help=f"How many stores to return (default: {DEFAULT_TOP_N}).",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=FORMAT_JSON,
        help="Output format (default: json).",
    )
    parser.add_argument(
        "--pretty",
        action="store_true",
        help="Pretty-print JSON output.",
    )
    return parser


def load_json_from_path(path_value: str) -> Any:
    """Load JSON from a file path or stdin when path is '-'."""
    if path_value == STDIN_PATH_TOKEN:
        return json.load(sys.stdin)
    path = Path(path_value)
    return json.loads(path.read_text(encoding="utf-8"))


def load_json_from_string(raw_json: str) -> Any:
    """Parse an inline JSON string."""
    return json.loads(raw_json)


def resolve_catalog(
    offers: list[ProductOffer] | None,
    baselines: list[BaselinePrice] | None,
    use_sample_catalog: bool,
) -> tuple[list[ProductOffer], list[BaselinePrice]]:
    """Fill missing offers/baselines from the sample catalog when requested."""
    _sample_list, sample_offers, sample_baselines = load_sample_catalog()

    resolved_offers = offers
    resolved_baselines = baselines

    if resolved_offers is None:
        if not use_sample_catalog:
            raise RequestParseError(
                "offers missing: pass them in the request or use --use-sample-catalog"
            )
        resolved_offers = sample_offers

    if resolved_baselines is None:
        if not use_sample_catalog:
            raise RequestParseError(
                "baselines missing: pass them in the request or use --use-sample-catalog"
            )
        resolved_baselines = sample_baselines

    return resolved_offers, resolved_baselines


def build_request_document(
    request_path: str | None,
    shopping_list_json: str | None,
    top_n: int,
) -> dict[str, Any]:
    """Assemble a request document from CLI flags."""
    if request_path is not None:
        document = load_json_from_path(request_path)
        if not isinstance(document, dict):
            raise RequestParseError("request JSON root must be an object")
        return document

    if shopping_list_json is not None:
        shopping_list = load_json_from_string(shopping_list_json)
        if not isinstance(shopping_list, list):
            raise RequestParseError("--shopping-list-json must be a JSON array")
        return {
            "shopping_list": shopping_list,
            "top_n": top_n,
            "currency_code": DEFAULT_CURRENCY_CODE,
        }

    raise RequestParseError(
        "provide --request <file|-> or --shopping-list-json '[...]'"
    )


def execute_ranking(
    shopping_list: list[ShoppingItem],
    offers: list[ProductOffer],
    baselines: list[BaselinePrice],
    top_n: int,
    currency_code: str,
) -> StoreRankingResult:
    """Run the pure ranking engine."""
    return rank_stores(
        shopping_list=shopping_list,
        offers=offers,
        baselines=baselines,
        top_n=top_n,
        currency_code=currency_code,
    )


def render_output(
    result: StoreRankingResult,
    output_format: str,
    pretty: bool,
    stream: TextIO,
) -> None:
    """Write ranking result as JSON or text to the given stream."""
    if output_format == FORMAT_TEXT:
        stream.write(format_ranking_report(result))
        stream.write("\n")
        return

    payload = ranking_result_to_dict(result)
    if pretty:
        stream.write(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        stream.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    stream.write("\n")


def run_rank_cli(argv: list[str] | None = None) -> int:
    """CLI entry: parse args, rank, print. Returns a process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        document = build_request_document(
            request_path=args.request,
            shopping_list_json=args.shopping_list_json,
            top_n=args.top_n,
        )
        shopping_list, offers, baselines, top_n, currency_code = parse_rank_request(
            document
        )
        if args.top_n != DEFAULT_TOP_N:
            top_n = args.top_n
        resolved_offers, resolved_baselines = resolve_catalog(
            offers=offers,
            baselines=baselines,
            use_sample_catalog=args.use_sample_catalog,
        )
        result = execute_ranking(
            shopping_list=shopping_list,
            offers=resolved_offers,
            baselines=resolved_baselines,
            top_n=top_n,
            currency_code=currency_code,
        )
        render_output(
            result=result,
            output_format=args.format,
            pretty=args.pretty,
            stream=sys.stdout,
        )
        return EXIT_OK
    except (RequestParseError, json.JSONDecodeError, OSError, ValueError) as error:
        error_payload = {"error": str(error), "type": type(error).__name__}
        sys.stderr.write(json.dumps(error_payload, ensure_ascii=False))
        sys.stderr.write("\n")
        return EXIT_USAGE_ERROR
    except Exception as error:  # pragma: no cover - safety net for agent tooling
        error_payload = {"error": str(error), "type": type(error).__name__}
        sys.stderr.write(json.dumps(error_payload, ensure_ascii=False))
        sys.stderr.write("\n")
        return EXIT_RUNTIME_ERROR


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_rank_cli())


if __name__ == "__main__":
    main()
