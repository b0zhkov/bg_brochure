"""Grow catalog discovery from unmatched shopper queries (free tier)."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bg_brochure.config import PROJECT_ROOT
from bg_brochure.db.unmatched_log import unmatched_log_path

EXTRA_SEEDS_PATH = PROJECT_ROOT / "data" / "raw" / "extra-search-seeds.txt"
UNMATCHED_TOP_PATH = PROJECT_ROOT / "data" / "raw" / "unmatched-top.json"
DRAFTS_DIR = PROJECT_ROOT / "data" / "inbox" / "drafts"

# Noise we never promote to broshura search seeds
_SKIP_NAMES = frozenset(
    {
        "list",
        "продукт",
        "product",
        "item",
        "unknown",
        "?",
    }
)


@dataclass
class SeedGenerationResult:
    """Outcome of unmatched → seeds/drafts generation."""

    total_events: int = 0
    unique_names: int = 0
    top: list[dict[str, Any]] = field(default_factory=list)
    seeds_written: int = 0
    drafts_written: int = 0
    seeds_path: str | None = None
    drafts_path: str | None = None
    report_path: str | None = None


def _normalize_name(name: str) -> str:
    text = " ".join(str(name).split()).strip()
    # Drop leading qty like "2 л "
    text = re.sub(
        r"^\d+(?:[.,]\d+)?\s*(?:кг|kg|г|g|л|l|ml|мл|бр\.?|pcs)?\s*",
        "",
        text,
        flags=re.I,
    )
    return text.strip(" :,-")


def aggregate_unmatched(
    log_path: Path | None = None,
    *,
    min_count: int = 1,
    limit: int = 50,
) -> tuple[list[tuple[str, int]], int]:
    """Return [(name, count), ...] sorted by frequency, plus event count."""
    path = log_path or unmatched_log_path()
    counts: Counter[str] = Counter()
    events = 0
    if not path.is_file():
        return [], 0
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return [], 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        events += 1
        for raw in row.get("unmatched") or []:
            name = _normalize_name(str(raw))
            if len(name) < 2:
                continue
            if name.casefold() in _SKIP_NAMES:
                continue
            counts[name] += 1
    ranked = [
        (name, count)
        for name, count in counts.most_common(limit * 2)
        if count >= min_count
    ][:limit]
    return ranked, events


def load_extra_search_seeds(path: Path | None = None) -> list[str]:
    """Load dynamic broshura search seeds (one query per line)."""
    seed_path = path or EXTRA_SEEDS_PATH
    if not seed_path.is_file():
        return []
    try:
        lines = seed_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for line in lines:
        q = line.strip()
        if not q or q.startswith("#"):
            continue
        key = q.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(q)
    return out


def write_extra_search_seeds(
    names: list[str],
    *,
    path: Path | None = None,
    merge_existing: bool = True,
) -> int:
    """Write/merge extra search seeds file; return total seed count."""
    seed_path = path or EXTRA_SEEDS_PATH
    existing = load_extra_search_seeds(seed_path) if merge_existing else []
    merged: list[str] = []
    seen: set[str] = set()
    for q in existing + names:
        key = q.casefold().strip()
        if not key or key in seen:
            continue
        seen.add(key)
        merged.append(q.strip())
    seed_path.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "# Auto-generated broshura search seeds from unmatched queries\n"
        f"# updated {datetime.now(timezone.utc).isoformat()}\n"
    )
    body = "\n".join(merged) + ("\n" if merged else "")
    seed_path.write_text(header + body, encoding="utf-8")
    return len(merged)


def write_draft_stubs(
    ranked: list[tuple[str, int]],
    *,
    drafts_dir: Path | None = None,
    min_count: int = 2,
) -> Path | None:
    """Write fill-in draft offers for admin (not auto-ingested).

    price_bgn is null — operator fills seller + price then moves to data/inbox/.
    """
    directory = drafts_dir or DRAFTS_DIR
    candidates = [(n, c) for n, c in ranked if c >= min_count]
    if not candidates:
        return None
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = directory / f"unmatched-drafts-{stamp}.json"
    offers = []
    for index, (name, count) in enumerate(candidates):
        offers.append(
            {
                "external_id": f"inbox:draft:unmatched:{stamp}:{index}",
                "product_name": name,
                "price_bgn": None,
                "list_price_bgn": None,
                "unit_metric": "1 pcs",
                "valid_until": "2026-12-31T23:59:59+02:00",
                "source": "inbox_draft",
                "confidence": 0.5,
                "seller_name": "TODO",
                "_hits": count,
                "_note": "FILL price_bgn + seller_name, then move file to data/inbox/",
            }
        )
    document = {
        "meta": {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source": "unmatched_queries",
            "instructions": (
                "1) Set price_bgn and seller_name for each offer. "
                "2) Remove offers you skip. "
                "3) Move this file to data/inbox/ and run "
                "bg-brochure-ingest --from-inbox-dir --embed."
            ),
        },
        "offers": offers,
        "baselines": [],
    }
    out_path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return out_path


def generate_from_unmatched(
    *,
    log_path: Path | None = None,
    min_count: int = 1,
    draft_min_count: int = 2,
    limit: int = 40,
    write_seeds: bool = True,
    write_drafts: bool = True,
) -> SeedGenerationResult:
    """Aggregate unmatched log → extra broshura seeds + admin draft stubs."""
    ranked, events = aggregate_unmatched(
        log_path, min_count=min_count, limit=limit
    )
    result = SeedGenerationResult(
        total_events=events,
        unique_names=len(ranked),
        top=[{"name": n, "count": c} for n, c in ranked],
    )

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "events": events,
        "top": result.top,
    }
    UNMATCHED_TOP_PATH.parent.mkdir(parents=True, exist_ok=True)
    UNMATCHED_TOP_PATH.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    result.report_path = str(UNMATCHED_TOP_PATH)

    if write_seeds and ranked:
        # Promote top names + chain-flavored variants for food/tech
        seed_names: list[str] = []
        for name, _count in ranked:
            seed_names.append(name)
            # light chain-targeted seeds for common staples/tech words
            low = name.casefold()
            if any(
                k in low
                for k in (
                    "мляко",
                    "яйц",
                    "ориз",
                    "хляб",
                    "телевизор",
                    "лаптоп",
                    "телефон",
                )
            ):
                for chain in ("lidl", "kaufland", "technopolis", "zora"):
                    seed_names.append(f"{chain} {name}")
        result.seeds_written = write_extra_search_seeds(seed_names)
        result.seeds_path = str(EXTRA_SEEDS_PATH)

    if write_drafts:
        draft_path = write_draft_stubs(ranked, min_count=draft_min_count)
        if draft_path is not None:
            result.drafts_written = 1
            result.drafts_path = str(draft_path)

    return result
