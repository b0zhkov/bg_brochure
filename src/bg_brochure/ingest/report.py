"""Serialize and persist ingest run reports."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bg_brochure.config import PROJECT_ROOT
from bg_brochure.constants import INGEST_REPORT_RELATIVE_PATH
from bg_brochure.ingest.models import IngestRunResult


def result_to_report_dict(result: IngestRunResult) -> dict[str, Any]:
    """JSON-serializable summary of one ingest run."""
    return {
        "source": result.source,
        "discovered": result.discovered,
        "fetched": result.fetched,
        "extracted": result.extracted,
        "upserted": result.upserted,
        "baselines_upserted": result.baselines_upserted,
        "skipped": result.skipped,
        "skipped_expired": result.skipped_expired,
        "skipped_non_grocery": result.skipped_non_grocery,
        "skipped_no_extract": result.skipped_no_extract,
        "skipped_sanity": result.skipped_sanity,
        "price_eur_reinterpreted": result.price_eur_reinterpreted,
        "validity_defaulted": result.validity_defaulted,
        "discovery_sources": dict(result.discovery_sources),
        "sellers_seen": dict(result.sellers_seen),
        "embedded": result.embedded,
        "note": result.note,
        "errors": list(result.errors),
        "finished_at": datetime.now(timezone.utc).isoformat(),
    }


def default_report_path() -> Path:
    """Project-relative path for the last ingest report."""
    return PROJECT_ROOT / INGEST_REPORT_RELATIVE_PATH


def write_ingest_report(
    result: IngestRunResult,
    path: Path | None = None,
) -> Path:
    """Write ingest report JSON; return the path written."""
    target = path if path is not None else default_report_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = result_to_report_dict(result)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target
