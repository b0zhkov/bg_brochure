"""Minimal structured logging for shop / ingest / GC CLIs."""

from __future__ import annotations

import json
import logging
import os
import sys
import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterator


def configure_logging(name: str = "bg_brochure") -> logging.Logger:
    """Configure a logger once; JSON lines to stderr when BG_BROCHURE_LOG_JSON=1."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    level_name = os.environ.get("BG_BROCHURE_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logger.setLevel(level)
    handler = logging.StreamHandler(sys.stderr)
    handler.setLevel(level)
    use_json = os.environ.get("BG_BROCHURE_LOG_JSON", "1").strip() not in {
        "0",
        "false",
        "off",
        "no",
    }
    if use_json:
        handler.setFormatter(_JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )
    logger.addHandler(handler)
    logger.propagate = False
    return logger


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
            + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        extra = getattr(record, "structured", None)
        if isinstance(extra, dict):
            payload.update(extra)
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def new_request_id() -> str:
    """Short request id for correlating logs."""
    return uuid.uuid4().hex[:12]


def log_event(
    logger: logging.Logger,
    msg: str,
    *,
    level: int = logging.INFO,
    **fields: Any,
) -> None:
    """Log a structured event (fields become JSON keys)."""
    # Drop Nones for cleaner lines
    structured = {k: v for k, v in fields.items() if v is not None}
    logger.log(level, msg, extra={"structured": structured})


@contextmanager
def timed_operation(
    logger: logging.Logger,
    msg: str,
    **fields: Any,
) -> Iterator[dict[str, Any]]:
    """Context manager that logs start/end with latency_ms."""
    request_id = fields.get("request_id") or new_request_id()
    fields = {**fields, "request_id": request_id}
    start = time.perf_counter()
    log_event(logger, f"{msg}.start", **fields)
    ctx: dict[str, Any] = {"request_id": request_id, "fields": fields}
    try:
        yield ctx
        latency_ms = int((time.perf_counter() - start) * 1000)
        outcome = ctx.get("outcome", "ok")
        extra = {k: v for k, v in ctx.items() if k not in {"request_id", "fields", "outcome"}}
        log_event(
            logger,
            f"{msg}.end",
            latency_ms=latency_ms,
            outcome=outcome,
            **fields,
            **extra,
        )
    except Exception as exc:
        latency_ms = int((time.perf_counter() - start) * 1000)
        log_event(
            logger,
            f"{msg}.error",
            level=logging.ERROR,
            latency_ms=latency_ms,
            outcome="error",
            error=str(exc)[:300],
            **fields,
        )
        raise
