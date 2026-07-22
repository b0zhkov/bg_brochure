"""CLI: run golden shopping-query evaluation suite."""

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
from bg_brochure.eval.harness import (
    DEFAULT_GOLDEN_PATH,
    run_golden_suite,
    suite_to_dict,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bg-brochure-eval",
        description="Run golden query suite against the live catalog.",
    )
    parser.add_argument(
        "--golden",
        type=str,
        default=str(DEFAULT_GOLDEN_PATH),
        help="Path to golden_queries.json",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    return parser


def run_eval_cli(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        import os

        os.environ.setdefault("BG_BROCHURE_USE_VECTOR", "0")
        suite = run_golden_suite(Path(args.golden))
        payload = suite_to_dict(suite)
        if args.format == FORMAT_TEXT:
            lines = [
                f"ok={'yes' if suite.ok else 'no'} "
                f"passed={suite.passed}/{suite.total} failed={suite.failed}",
            ]
            for case in suite.cases:
                mark = "PASS" if case.ok else "FAIL"
                lines.append(f"  [{mark}] {case.case_id} stage={case.stage}")
                for failure in case.failures:
                    lines.append(f"       - {failure}")
            sys.stdout.write("\n".join(lines) + "\n")
        else:
            write_json(payload, sys.stdout, pretty=args.pretty)
        return success_code() if suite.ok else 1
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    raise SystemExit(run_eval_cli())


if __name__ == "__main__":
    main()
