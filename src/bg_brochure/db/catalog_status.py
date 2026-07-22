"""Catalog health snapshot for operators and cron checks."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from psycopg import Connection

from bg_brochure.config import PROJECT_ROOT
from bg_brochure.constants import (
    BROSHURA_ELECTRONICS_SELLER_MARKERS,
    INGEST_REPORT_RELATIVE_PATH,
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
    last_ingest_report: dict[str, Any] | None = None
    checked_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    healthy: bool = False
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
    brand_counts = {
        key.casefold(): value for key, value in status.by_canonical_brand.items()
    }
    for chain in _EXPECTED_FOOD_CHAINS + _EXPECTED_ELECTRONICS_CHAINS:
        count = brand_counts.get(chain.casefold(), 0)
        if count <= 0:
            status.zero_fill_chains.append(chain)
        elif (
            chain in _EXPECTED_ELECTRONICS_CHAINS
            and count < 3
            and any(
                marker in chain.casefold()
                for marker in (
                    m.casefold() for m in BROSHURA_ELECTRONICS_SELLER_MARKERS[:6]
                )
            )
        ):
            status.thin_electronics_chains.append(f"{chain}:{count}")
        elif chain in _EXPECTED_ELECTRONICS_CHAINS and count < 3:
            status.thin_electronics_chains.append(f"{chain}:{count}")

    report_path = PROJECT_ROOT / INGEST_REPORT_RELATIVE_PATH
    if report_path.is_file():
        try:
            status.last_ingest_report = json.loads(
                report_path.read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError, TypeError):
            status.warnings.append(f"could not read {report_path}")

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
    if status.thin_electronics_chains:
        status.warnings.append(
            "thin electronics: " + ", ".join(status.thin_electronics_chains)
        )

    status.healthy = (
        status.active_promotions > 0
        and status.stores > 0
        and status.baselines > 0
    )
    status.checked_at = now
    return status


def status_to_dict(status: CatalogStatus) -> dict[str, Any]:
    """Serialize catalog status for JSON CLI output."""
    return {
        "healthy": status.healthy,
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
        "thin_electronics_chains": list(status.thin_electronics_chains),
        "last_ingest_report": status.last_ingest_report,
        "warnings": list(status.warnings),
        "checked_at": status.checked_at.isoformat(),
    }


def format_status_text(status: CatalogStatus) -> str:
    """Human-readable catalog health."""
    lines = [
        f"healthy={'yes' if status.healthy else 'no'}",
        f"active_promotions={status.active_promotions} "
        f"(grocery_sellers≈{status.active_grocery_promotions})",
        f"live={status.active_live_promotions} "
        f"fixture={status.active_fixture_promotions}",
        f"expired={status.expired_promotions} baselines={status.baselines} "
        f"stores={status.stores}",
        f"missing_vectors={status.active_missing_vectors}",
    ]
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
    for warning in status.warnings:
        lines.append(f"warning: {warning}")
    return "\n".join(lines)
