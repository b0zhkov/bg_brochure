"""Append unmatched product queries for catalog seed expansion."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bg_brochure.config import PROJECT_ROOT

DEFAULT_UNMATCHED_LOG = PROJECT_ROOT / "data" / "raw" / "unmatched-queries.jsonl"


def unmatched_log_path() -> Path:
    """Path for unmatched query JSONL (env override)."""
    override = os.environ.get("BG_BROCHURE_UNMATCHED_LOG", "").strip()
    if override:
        return Path(override)
    return DEFAULT_UNMATCHED_LOG


def log_unmatched_queries(
    names: list[str],
    *,
    city: str | None = None,
    user_id: str | None = None,
    message: str | None = None,
) -> None:
    """Append unmatched product names to a JSONL file (best-effort)."""
    cleaned = [str(n).strip() for n in names if str(n).strip()]
    if not cleaned:
        return
    path = unmatched_log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        row: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "unmatched": cleaned,
            "city": city,
            "user_id": user_id,
        }
        if message:
            row["message"] = message[:200]
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        # Never fail the shop path because of logging
        return
