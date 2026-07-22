"""Admin paste-prices → inbox JSON pack (free curated fill)."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from bg_brochure.config import PROJECT_ROOT

_SOFIA = ZoneInfo("Europe/Sofia")
INBOX_DIR = PROJECT_ROOT / "data" / "inbox"

# Lidl | мляко 1л | 2.19 | 2.49
# Lidl, мляко, 2.19
# seller; product; price; list?
_LINE_SPLIT = re.compile(r"\s*[|;,]\s*")
_PRICE_RE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*(?:лв\.?|bgn|€|eur)?$", re.I)
# «цени:» / «admin prices:» / «price pack:»
_ADMIN_LEAD = re.compile(
    r"^\s*(?:"
    r"цени\s*:|"
    r"admin\s+prices?\s*:|"
    r"price\s+pack\s*:|"
    r"inbox\s*:|"
    r"оферти\s*:"
    r")\s*",
    re.IGNORECASE | re.UNICODE,
)


@dataclass
class AdminPriceLine:
    seller_name: str
    product_name: str
    price_bgn: float
    list_price_bgn: float | None = None
    unit_metric: str = "1 pcs"


@dataclass
class AdminPricePackResult:
    offers: list[dict[str, Any]] = field(default_factory=list)
    path: str | None = None
    parsed_lines: int = 0
    errors: list[str] = field(default_factory=list)
    ingested: bool = False
    upserted: int = 0


def is_admin_user(user_id: str | None) -> bool:
    """True when user_id is in BG_BROCHURE_ADMIN_USER_IDS (comma-separated)."""
    if not user_id:
        return False
    raw = os.environ.get("BG_BROCHURE_ADMIN_USER_IDS", "").strip()
    if not raw:
        # Fallback: alert telegram target is often the operator
        raw = os.environ.get("BG_BROCHURE_ALERT_TELEGRAM_TARGET", "").strip()
    if not raw:
        return False
    allowed = {part.strip() for part in raw.split(",") if part.strip()}
    return str(user_id).strip() in allowed


def strip_admin_lead_in(text: str) -> str:
    """Remove «цени:» prefix if present."""
    return _ADMIN_LEAD.sub("", text or "").strip()


def is_admin_price_message(text: str) -> bool:
    """True when message looks like an admin price pack."""
    if not text:
        return False
    if _ADMIN_LEAD.match(text.strip()):
        return True
    # Multi-line seller|product|price without lead-in still allowed for CLI
    return False


def _parse_price(token: str) -> float | None:
    token = token.strip()
    match = _PRICE_RE.match(token)
    if not match:
        # bare number with trailing junk
        m2 = re.match(r"^(\d+(?:[.,]\d+)?)", token)
        if not m2:
            return None
        raw = m2.group(1)
    else:
        raw = match.group(1)
    try:
        return float(raw.replace(",", "."))
    except ValueError:
        return None


def _guess_unit(product_name: str) -> str:
    low = product_name.casefold()
    if re.search(r"\b\d+\s*л\b|\b\d+\s*l\b|мляко|олио|вода", low):
        return "1 l"
    if re.search(r"\b\d+\s*кг\b|\bkg\b|ориз|брашно|захар|кайма|пиле", low):
        return "1 kg"
    if re.search(r"яйц|egg", low):
        return "pack of 10"
    if re.search(r"хляб|bread", low):
        return "1 pcs"
    return "1 pcs"


def parse_admin_price_line(line: str) -> AdminPriceLine | None:
    """Parse one admin price line; return None if not parseable."""
    text = line.strip()
    if not text or text.startswith("#"):
        return None
    text = strip_admin_lead_in(text)
    if not text:
        return None
    parts = _LINE_SPLIT.split(text)
    parts = [p.strip() for p in parts if p.strip()]
    if len(parts) < 3:
        return None
    seller = parts[0]
    product = parts[1]
    price = _parse_price(parts[2])
    if price is None or price <= 0:
        return None
    list_price = _parse_price(parts[3]) if len(parts) >= 4 else None
    return AdminPriceLine(
        seller_name=seller,
        product_name=product,
        price_bgn=price,
        list_price_bgn=list_price,
        unit_metric=_guess_unit(product),
    )


def parse_admin_price_lines(text: str) -> tuple[list[AdminPriceLine], list[str]]:
    """Parse multi-line admin paste; return (lines, errors)."""
    body = strip_admin_lead_in(text or "")
    offers: list[AdminPriceLine] = []
    errors: list[str] = []
    for index, raw_line in enumerate(body.splitlines(), start=1):
        if not raw_line.strip() or raw_line.strip().startswith("#"):
            continue
        parsed = parse_admin_price_line(raw_line)
        if parsed is None:
            errors.append(f"line {index}: could not parse {raw_line[:80]!r}")
            continue
        offers.append(parsed)
    return offers, errors


def default_valid_until(days: int = 14) -> str:
    """ISO valid_until in Sofia time."""
    end = datetime.now(_SOFIA) + timedelta(days=days)
    end = end.replace(hour=23, minute=59, second=59, microsecond=0)
    return end.isoformat()


def lines_to_inbox_document(
    lines: list[AdminPriceLine],
    *,
    valid_until: str | None = None,
    source: str = "inbox_admin",
) -> dict[str, Any]:
    """Build inbox JSON document from parsed admin lines."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    until = valid_until or default_valid_until()
    offers: list[dict[str, Any]] = []
    baselines: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        external_id = f"inbox:admin:{stamp}:{index}"
        offers.append(
            {
                "external_id": external_id,
                "product_name": line.product_name,
                "price_bgn": line.price_bgn,
                "list_price_bgn": line.list_price_bgn,
                "unit_metric": line.unit_metric,
                "valid_until": until,
                "source": source,
                "confidence": 0.95,
                "seller_name": line.seller_name,
            }
        )
        if line.list_price_bgn is not None:
            baselines.append(
                {
                    "product_name": line.product_name,
                    "price_bgn": line.list_price_bgn,
                    "unit_metric": line.unit_metric,
                    "source": "inbox_admin_baseline",
                    "confidence": 0.9,
                }
            )
    return {
        "meta": {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": "admin_paste",
            "count": len(offers),
        },
        "offers": offers,
        "baselines": baselines,
    }


def write_admin_price_pack(
    text: str,
    *,
    inbox_dir: Path | None = None,
    ingest: bool = False,
    embed: bool = True,
) -> AdminPricePackResult:
    """Parse admin text, write inbox JSON, optionally ingest immediately."""
    result = AdminPricePackResult()
    lines, errors = parse_admin_price_lines(text)
    result.errors = errors
    result.parsed_lines = len(lines)
    if not lines:
        result.errors.append("no valid price lines")
        return result

    document = lines_to_inbox_document(lines)
    result.offers = list(document["offers"])
    directory = inbox_dir or INBOX_DIR
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = directory / f"admin-prices-{stamp}.json"
    path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    result.path = str(path)

    if ingest:
        from bg_brochure.db.connection import connection_context
        from bg_brochure.db.migrate import apply_all_migrations
        from bg_brochure.ingest.pipeline import run_inbox_ingest

        with connection_context() as connection:
            apply_all_migrations(connection)
            run = run_inbox_ingest(
                connection=connection,
                json_path=path,
                run_embed=embed,
            )
            result.upserted = run.upserted
            result.ingested = run.upserted > 0
            if run.errors:
                result.errors.extend(run.errors[:5])
            # Move to processed like inbox dir would
            processed = directory / "processed"
            processed.mkdir(parents=True, exist_ok=True)
            try:
                dest = processed / path.name
                path.replace(dest)
                result.path = str(dest)
            except OSError:
                pass
    return result
