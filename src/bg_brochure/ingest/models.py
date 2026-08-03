"""Ingest DTOs before DB write."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True, slots=True)
class IngestOfferDraft:
    """One normalized offer ready for promotions UPSERT."""

    external_id: str
    product_name: str
    price_bgn: float
    unit_metric: str
    valid_until: datetime
    source: str
    confidence: float
    seller_name: str | None = None
    city_label: str | None = None
    product_url: str | None = None
    # Optional pre-discount list price (BGN) → baseline_prices when present
    list_price_bgn: float | None = None


@dataclass(frozen=True, slots=True)
class IngestBaselineDraft:
    """One normalized baseline row ready for baseline_prices UPSERT."""

    product_name: str
    price_bgn: float
    unit_metric: str
    source: str
    confidence: float
    city_label: str | None = None
    last_seen_price: float | None = None
    seller_name: str | None = None


@dataclass
class IngestRunResult:
    """Counts from one ingest CLI run."""

    source: str
    discovered: int = 0
    fetched: int = 0
    extracted: int = 0
    upserted: int = 0
    baselines_upserted: int = 0
    skipped: int = 0
    skipped_expired: int = 0
    skipped_non_grocery: int = 0
    skipped_no_extract: int = 0
    skipped_sanity: int = 0
    price_eur_reinterpreted: int = 0
    validity_defaulted: int = 0
    embedded: bool = False
    discovery_sources: dict[str, int] = field(default_factory=dict)
    sellers_seen: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    note: str = ""
