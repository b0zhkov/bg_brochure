"""Catalog health snapshot for operators and cron checks."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from psycopg import Connection

from bg_brochure.config import PROJECT_ROOT
from bg_brochure.constants import (
    INGEST_REPORT_RELATIVE_PATH,
    KOLKOSTRUVA_REPORT_RELATIVE_PATH,
    WATCH_CHECK_REPORT_RELATIVE_PATH,
)
from bg_brochure.ingest.extract_product_page import is_known_retail_seller
from bg_brochure.ranking.brands import canonicalize_brand


# Sources treated as demo/seed (not live brochure or inbox)
_FIXTURE_SOURCE_MARKERS: tuple[str, ...] = (
    "fixture",
    "seed",
    "sample",
    "demo",
)

# Chains we expect to fill for a healthy multi-domain free catalog
_EXPECTED_FOOD_CHAINS: tuple[str, ...] = (
    "Lidl",
    "Kaufland",
    "Billa",
    "Fantastico",
    "T-Market",
)
_EXPECTED_ELECTRONICS_CHAINS: tuple[str, ...] = (
    "Technopolis",
    "Zora",
    "Technomarket",
    "Maxxmart",
    "TeMax",
)

# Coverage SLOs (env-overridable) for free-tier production beta
DEFAULT_SLO_MIN_LIVE_PROMOS = 50
DEFAULT_SLO_MIN_FOOD_CHAIN = 5  # min active promos per core food chain
DEFAULT_SLO_MIN_ELECTRONICS_PEER = 3  # min per electronics chain before "thin"
DEFAULT_SLO_MAX_INGEST_AGE_HOURS = 96  # fail strict if last ingest older
DEFAULT_SLO_MAX_KOLKOSTRUVA_AGE_HOURS = 48  # official feed publishes daily
DEFAULT_SLO_MAX_MISSING_VECTOR_RATIO = 0.15  # 15% of active


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


@dataclass
class CatalogStatus:
    """Point-in-time catalog health."""

    active_promotions: int = 0
    expired_promotions: int = 0
    baselines: int = 0
    stores: int = 0
    active_missing_vectors: int = 0
    active_grocery_promotions: int = 0  # known retail sellers (all domains)
    active_live_promotions: int = 0  # non-fixture sources
    active_fixture_promotions: int = 0
    by_seller: dict[str, int] = field(default_factory=dict)
    by_source: dict[str, int] = field(default_factory=dict)
    by_canonical_brand: dict[str, int] = field(default_factory=dict)
    zero_fill_chains: list[str] = field(default_factory=list)
    thin_electronics_chains: list[str] = field(default_factory=list)
    thin_food_chains: list[str] = field(default_factory=list)
    last_ingest_report: dict[str, Any] | None = None
    ingest_age_hours: float | None = None
    last_kolkostruva_report: dict[str, Any] | None = None
    kolkostruva_age_hours: float | None = None
    last_watch_check_report: dict[str, Any] | None = None
    watch_check_age_hours: float | None = None
    checked_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    healthy: bool = False
    slo_ok: bool = False
    slo_violations: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def collect_catalog_status(connection: Connection) -> CatalogStatus:
    """Query Postgres for promotion/baseline/store health."""
    status = CatalogStatus()
    now = datetime.now(timezone.utc)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) AS n FROM promotions WHERE valid_until >= %s",
            (now,),
        )
        status.active_promotions = int(cursor.fetchone()["n"])

        cursor.execute(
            "SELECT COUNT(*) AS n FROM promotions WHERE valid_until < %s",
            (now,),
        )
        status.expired_promotions = int(cursor.fetchone()["n"])

        cursor.execute("SELECT COUNT(*) AS n FROM baseline_prices")
        status.baselines = int(cursor.fetchone()["n"])

        cursor.execute("SELECT COUNT(*) AS n FROM stores")
        status.stores = int(cursor.fetchone()["n"])

        cursor.execute(
            """
            SELECT COUNT(*) AS n FROM promotions
            WHERE valid_until >= %s AND product_vector IS NULL
            """,
            (now,),
        )
        status.active_missing_vectors = int(cursor.fetchone()["n"])

        cursor.execute(
            """
            SELECT COALESCE(seller_name, '(null)') AS seller, COUNT(*) AS n
            FROM promotions
            WHERE valid_until >= %s
            GROUP BY 1
            ORDER BY n DESC
            LIMIT 20
            """,
            (now,),
        )
        for row in cursor.fetchall():
            seller = str(row["seller"])
            count = int(row["n"])
            status.by_seller[seller] = count
            if is_known_retail_seller(seller if seller != "(null)" else None):
                status.active_grocery_promotions += count
            brand = canonicalize_brand(seller if seller != "(null)" else None)
            if brand:
                status.by_canonical_brand[brand] = (
                    status.by_canonical_brand.get(brand, 0) + count
                )

        cursor.execute(
            """
            SELECT COALESCE(source, '(null)') AS source, COUNT(*) AS n
            FROM promotions
            WHERE valid_until >= %s
            GROUP BY 1
            ORDER BY n DESC
            """,
            (now,),
        )
        for row in cursor.fetchall():
            source = str(row["source"])
            count = int(row["n"])
            status.by_source[source] = count
            low = source.casefold()
            if any(marker in low for marker in _FIXTURE_SOURCE_MARKERS):
                status.active_fixture_promotions += count
            else:
                status.active_live_promotions += count

    # Zero-fill / thin-chain health (expected multi-domain coverage)
    food_floor = _env_int("BG_BROCHURE_SLO_MIN_FOOD_CHAIN", DEFAULT_SLO_MIN_FOOD_CHAIN)
    electronics_floor = _env_int(
        "BG_BROCHURE_SLO_MIN_ELECTRONICS_PEER", DEFAULT_SLO_MIN_ELECTRONICS_PEER
    )
    brand_counts = {
        key.casefold(): value for key, value in status.by_canonical_brand.items()
    }
    for chain in _EXPECTED_FOOD_CHAINS + _EXPECTED_ELECTRONICS_CHAINS:
        count = brand_counts.get(chain.casefold(), 0)
        if count <= 0:
            status.zero_fill_chains.append(chain)
        elif chain in _EXPECTED_FOOD_CHAINS and count < food_floor:
            status.thin_food_chains.append(f"{chain}:{count}")
        elif chain in _EXPECTED_ELECTRONICS_CHAINS and count < electronics_floor:
            status.thin_electronics_chains.append(f"{chain}:{count}")

    report_path = PROJECT_ROOT / INGEST_REPORT_RELATIVE_PATH
    if report_path.is_file():
        try:
            status.last_ingest_report = json.loads(
                report_path.read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError, TypeError):
            status.warnings.append(f"could not read {report_path}")

    kolkostruva_report_path = PROJECT_ROOT / KOLKOSTRUVA_REPORT_RELATIVE_PATH
    if kolkostruva_report_path.is_file():
        try:
            status.last_kolkostruva_report = json.loads(
                kolkostruva_report_path.read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError, TypeError):
            status.warnings.append(f"could not read {kolkostruva_report_path}")

    watch_check_report_path = PROJECT_ROOT / WATCH_CHECK_REPORT_RELATIVE_PATH
    if watch_check_report_path.is_file():
        try:
            status.last_watch_check_report = json.loads(
                watch_check_report_path.read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError, TypeError):
            status.warnings.append(f"could not read {watch_check_report_path}")

    # Ingest age: freshest of broshura report, brochure extracts, catalog activity
    age_candidates: list[datetime] = []
    if status.last_ingest_report:
        finished = status.last_ingest_report.get("finished_at")
        if finished:
            try:
                finished_dt = datetime.fromisoformat(
                    str(finished).replace("Z", "+00:00")
                )
                if finished_dt.tzinfo is None:
                    finished_dt = finished_dt.replace(tzinfo=timezone.utc)
                age_candidates.append(finished_dt.astimezone(timezone.utc))
            except (TypeError, ValueError):
                status.warnings.append("could not parse last ingest finished_at")
    # Brochure extract mtimes
    extracted_dir = PROJECT_ROOT / "data" / "brochures" / "extracted"
    if extracted_dir.is_dir():
        for path in extracted_dir.glob("*.json"):
            try:
                mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
                age_candidates.append(mtime)
            except OSError:
                pass
    # Latest promotion touch
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT MAX(created_at) AS t FROM promotions WHERE valid_until >= %s",
                (now,),
            )
            row = cursor.fetchone()
            if row and row.get("t"):
                ts = row["t"]
                if getattr(ts, "tzinfo", None) is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                age_candidates.append(ts)
    except Exception:
        pass
    if age_candidates:
        newest = max(age_candidates)
        status.ingest_age_hours = (now - newest).total_seconds() / 3600.0
    elif status.last_ingest_report is None:
        status.warnings.append("no recent catalog activity timestamp")

    # kolkostruva is tracked separately from the generic ingest age above:
    # it's the primary/authoritative source, and pooling it into the same
    # "freshest of any source" figure would hide it going stale behind a
    # same-day broshura/brochure refresh.
    if status.last_kolkostruva_report:
        finished = status.last_kolkostruva_report.get("finished_at")
        if finished:
            try:
                finished_dt = datetime.fromisoformat(
                    str(finished).replace("Z", "+00:00")
                )
                if finished_dt.tzinfo is None:
                    finished_dt = finished_dt.replace(tzinfo=timezone.utc)
                status.kolkostruva_age_hours = (
                    now - finished_dt.astimezone(timezone.utc)
                ).total_seconds() / 3600.0
            except (TypeError, ValueError):
                status.warnings.append("could not parse last kolkostruva finished_at")
    else:
        status.warnings.append("no kolkostruva ingest report — official feed never ran")

    # Watch-check going stale is not flagged as a warning the way kolkostruva
    # is — it's opt-in (no watches saved yet is a normal, common state) and
    # not on the ranking critical path, unlike the official feed above.
    if status.last_watch_check_report:
        finished = status.last_watch_check_report.get("finished_at")
        if finished:
            try:
                finished_dt = datetime.fromisoformat(
                    str(finished).replace("Z", "+00:00")
                )
                if finished_dt.tzinfo is None:
                    finished_dt = finished_dt.replace(tzinfo=timezone.utc)
                status.watch_check_age_hours = (
                    now - finished_dt.astimezone(timezone.utc)
                ).total_seconds() / 3600.0
            except (TypeError, ValueError):
                status.warnings.append("could not parse last watch-check finished_at")

    if status.active_promotions == 0:
        status.warnings.append("no active promotions — reseed or ingest")
    if status.active_grocery_promotions == 0 and status.active_promotions > 0:
        status.warnings.append(
            "active promos but none match known retail sellers (food/tech/DIY/…)"
        )
    if status.active_live_promotions == 0 and status.active_promotions > 0:
        status.warnings.append(
            "active promos are fixture/demo only — run broshura or inbox ingest"
        )
    if (
        status.active_fixture_promotions > 0
        and status.active_live_promotions > 0
        and status.active_live_promotions < status.active_fixture_promotions
    ):
        status.warnings.append(
            f"live promos ({status.active_live_promotions}) < fixture "
            f"({status.active_fixture_promotions}) — catalog still demo-heavy"
        )
    if status.baselines == 0:
        status.warnings.append("no baselines — savings claims will be weak")
    if status.stores == 0:
        status.warnings.append("no stores — run bg-brochure-stores-seed")
    if status.active_missing_vectors > 0:
        status.warnings.append(
            f"{status.active_missing_vectors} active promos missing product_vector"
        )
    if status.zero_fill_chains:
        status.warnings.append(
            "zero-fill chains: " + ", ".join(status.zero_fill_chains)
        )
    if status.thin_food_chains:
        status.warnings.append(
            "thin food chains: " + ", ".join(status.thin_food_chains)
        )
    if status.thin_electronics_chains:
        status.warnings.append(
            "thin electronics: " + ", ".join(status.thin_electronics_chains)
        )

    # Base health: catalog is usable at all
    status.healthy = (
        status.active_promotions > 0
        and status.stores > 0
        and status.baselines > 0
    )
    # Production SLOs (used by --strict and admin alerts)
    status.slo_violations = evaluate_slo_violations(status)
    status.slo_ok = len(status.slo_violations) == 0
    if status.slo_violations:
        for violation in status.slo_violations:
            if violation not in status.warnings:
                status.warnings.append(f"SLO: {violation}")
    status.checked_at = now
    return status


def evaluate_slo_violations(status: CatalogStatus) -> list[str]:
    """Return human-readable SLO failures for production gates."""
    violations: list[str] = []
    min_live = _env_int("BG_BROCHURE_SLO_MIN_LIVE_PROMOS", DEFAULT_SLO_MIN_LIVE_PROMOS)
    max_age = _env_float(
        "BG_BROCHURE_SLO_MAX_INGEST_AGE_HOURS", DEFAULT_SLO_MAX_INGEST_AGE_HOURS
    )
    max_kolkostruva_age = _env_float(
        "BG_BROCHURE_SLO_MAX_KOLKOSTRUVA_AGE_HOURS",
        DEFAULT_SLO_MAX_KOLKOSTRUVA_AGE_HOURS,
    )
    max_missing_ratio = _env_float(
        "BG_BROCHURE_SLO_MAX_MISSING_VECTOR_RATIO",
        DEFAULT_SLO_MAX_MISSING_VECTOR_RATIO,
    )
    food_floor = _env_int("BG_BROCHURE_SLO_MIN_FOOD_CHAIN", DEFAULT_SLO_MIN_FOOD_CHAIN)

    if status.active_live_promotions < min_live:
        violations.append(
            f"live promos {status.active_live_promotions} < min {min_live}"
        )
    if status.active_live_promotions <= 0:
        violations.append("no live (non-fixture) promotions")
    # Core food chains must each meet floor (Kaufland/Lidl/Billa at least)
    brand_counts = {
        key.casefold(): value for key, value in status.by_canonical_brand.items()
    }
    core_food = ("Lidl", "Kaufland", "Billa")
    for chain in core_food:
        count = brand_counts.get(chain.casefold(), 0)
        if count < food_floor:
            violations.append(f"food chain {chain} has {count} < floor {food_floor}")
    if status.ingest_age_hours is None:
        violations.append("no last ingest report (never ran or missing file)")
    elif status.ingest_age_hours > max_age:
        violations.append(
            f"last ingest age {status.ingest_age_hours:.1f}h > max {max_age:.0f}h"
        )
    if status.kolkostruva_age_hours is None:
        violations.append("no kolkostruva ingest report (never ran or missing file)")
    elif status.kolkostruva_age_hours > max_kolkostruva_age:
        violations.append(
            f"kolkostruva feed age {status.kolkostruva_age_hours:.1f}h "
            f"> max {max_kolkostruva_age:.0f}h"
        )
    # Last ingest extracted nothing is a hard failure signal
    report = status.last_ingest_report or {}
    if report:
        extracted = report.get("extracted")
        upserted = report.get("upserted")
        if extracted == 0 and upserted == 0:
            violations.append("last ingest extracted=0 upserted=0")
    if status.active_promotions > 0 and status.active_missing_vectors > 0:
        ratio = status.active_missing_vectors / max(1, status.active_promotions)
        if ratio > max_missing_ratio:
            violations.append(
                f"missing vectors {status.active_missing_vectors}/"
                f"{status.active_promotions} ({ratio:.0%}) > {max_missing_ratio:.0%}"
            )
    # Electronics diversity: optional hard SLO (default off — free-tier catalog
    # is often Zora-heavy). Enable with BG_BROCHURE_SLO_REQUIRE_ELECTRONICS_DIVERSITY=1
    require_elec = os.environ.get(
        "BG_BROCHURE_SLO_REQUIRE_ELECTRONICS_DIVERSITY", "0"
    ).strip().lower() in {"1", "true", "yes", "on"}
    electronics_counts = [
        brand_counts.get(c.casefold(), 0) for c in _EXPECTED_ELECTRONICS_CHAINS
    ]
    peers_ok = sum(1 for c in electronics_counts if c >= 3)
    if peers_ok < 2:
        msg = (
            f"electronics diversity low: only {peers_ok} chain(s) with ≥3 promos "
            f"(want ≥2 among Technopolis/Zora/Technomarket/…)"
        )
        if require_elec:
            violations.append(msg)
        # Always already in warnings via thin_electronics_chains
    return violations


def status_to_dict(status: CatalogStatus) -> dict[str, Any]:
    """Serialize catalog status for JSON CLI output."""
    return {
        "healthy": status.healthy,
        "slo_ok": status.slo_ok,
        "slo_violations": list(status.slo_violations),
        "active_promotions": status.active_promotions,
        "active_grocery_promotions": status.active_grocery_promotions,
        "active_live_promotions": status.active_live_promotions,
        "active_fixture_promotions": status.active_fixture_promotions,
        "expired_promotions": status.expired_promotions,
        "baselines": status.baselines,
        "stores": status.stores,
        "active_missing_vectors": status.active_missing_vectors,
        "by_seller": dict(status.by_seller),
        "by_source": dict(status.by_source),
        "by_canonical_brand": dict(status.by_canonical_brand),
        "zero_fill_chains": list(status.zero_fill_chains),
        "thin_food_chains": list(status.thin_food_chains),
        "thin_electronics_chains": list(status.thin_electronics_chains),
        "last_ingest_report": status.last_ingest_report,
        "ingest_age_hours": status.ingest_age_hours,
        "last_kolkostruva_report": status.last_kolkostruva_report,
        "kolkostruva_age_hours": status.kolkostruva_age_hours,
        "last_watch_check_report": status.last_watch_check_report,
        "watch_check_age_hours": status.watch_check_age_hours,
        "warnings": list(status.warnings),
        "checked_at": status.checked_at.isoformat(),
    }


def format_status_text(status: CatalogStatus) -> str:
    """Human-readable catalog health."""
    lines = [
        f"healthy={'yes' if status.healthy else 'no'} "
        f"slo_ok={'yes' if status.slo_ok else 'no'}",
        f"active_promotions={status.active_promotions} "
        f"(grocery_sellers≈{status.active_grocery_promotions})",
        f"live={status.active_live_promotions} "
        f"fixture={status.active_fixture_promotions}",
        f"expired={status.expired_promotions} baselines={status.baselines} "
        f"stores={status.stores}",
        f"missing_vectors={status.active_missing_vectors}",
    ]
    if status.ingest_age_hours is not None:
        lines.append(f"ingest_age_hours={status.ingest_age_hours:.1f}")
    if status.kolkostruva_age_hours is not None:
        lines.append(f"kolkostruva_age_hours={status.kolkostruva_age_hours:.1f}")
    if status.watch_check_age_hours is not None:
        lines.append(f"watch_check_age_hours={status.watch_check_age_hours:.1f}")
    if status.by_seller:
        top = list(status.by_seller.items())[:8]
        lines.append(
            "sellers: " + ", ".join(f"{name}={count}" for name, count in top)
        )
    if status.by_canonical_brand:
        top_b = sorted(
            status.by_canonical_brand.items(), key=lambda kv: (-kv[1], kv[0])
        )[:10]
        lines.append(
            "brands: " + ", ".join(f"{name}={count}" for name, count in top_b)
        )
    if status.zero_fill_chains:
        lines.append("zero_fill: " + ", ".join(status.zero_fill_chains))
    if status.thin_food_chains:
        lines.append("thin_food: " + ", ".join(status.thin_food_chains))
    if status.thin_electronics_chains:
        lines.append("thin_electronics: " + ", ".join(status.thin_electronics_chains))
    if status.by_source:
        top_src = list(status.by_source.items())[:6]
        lines.append(
            "sources: " + ", ".join(f"{name}={count}" for name, count in top_src)
        )
    if status.last_ingest_report:
        report = status.last_ingest_report
        lines.append(
            "last_ingest: "
            f"upserted={report.get('upserted')} "
            f"sanity_skip={report.get('skipped_sanity')} "
            f"at={report.get('finished_at')}"
        )
    for violation in status.slo_violations:
        lines.append(f"slo_fail: {violation}")
    for warning in status.warnings:
        lines.append(f"warning: {warning}")
    return "\n".join(lines)
