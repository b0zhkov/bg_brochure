"""Shared CLI helpers for JSON I/O and error reporting."""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from bg_brochure.constants import EXIT_OK, EXIT_RUNTIME_ERROR, EXIT_USAGE_ERROR, FORMAT_JSON


def write_json(payload: dict[str, Any], stream: TextIO, pretty: bool) -> None:
    """Write a JSON object to a stream with a trailing newline."""
    if pretty:
        stream.write(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    else:
        stream.write(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str)
        )
    stream.write("\n")


def write_error_json(error: BaseException, stream: TextIO = sys.stderr) -> None:
    """Write a structured error object to stderr."""
    payload = {"error": str(error), "type": type(error).__name__}
    stream.write(json.dumps(payload, ensure_ascii=False, default=str))
    stream.write("\n")


def exit_code_for_error(error: BaseException) -> int:
    """Map exception types to process exit codes."""
    if isinstance(error, (ValueError, json.JSONDecodeError, OSError, KeyError)):
        return EXIT_USAGE_ERROR
    return EXIT_RUNTIME_ERROR


def success_code() -> int:
    """Standard success exit code."""
    return EXIT_OK


def default_format() -> str:
    """Default CLI output format."""
    return FORMAT_JSON
