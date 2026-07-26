"""UPSERT ingested offers into promotions and optional baselines."""

from __future__ import annotations

from datetime import datetime, timezone

from psycopg import Connection

from bg_brochure.constants import (
    INGEST_CONFIDENCE_LIST_PRICE,
    INGEST_SOURCE_BROSHURA_LIST,
)
from bg_brochure.ingest.models import IngestBaselineDraft, IngestOfferDraft
from bg_brochure.ranking.brands import canonicalize_brand


def upsert_promotion(connection: Connection, draft: IngestOfferDraft) -> None:
    """Insert or update one promotion by (source, external_id)."""
    seller = None
    if draft.seller_name:
        seller = canonicalize_brand(draft.seller_name) or str(draft.seller_name).strip()

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id FROM promotions
            WHERE source = %s AND external_id = %s
            LIMIT 1
            """,
            (draft.source, draft.external_id),
        )
        existing = cursor.fetchone()
        if existing is None:
            cursor.execute(
                """
                INSERT INTO promotions (
                    product_name,
                    price_bgn,
                    unit_metric,
                    valid_until,
                    city_label,
                    specific_store_id,
                    source,
                    confidence,
                    external_id,
                    seller_name,
                    updated_at
                )
                VALUES (%s, %s, %s, %s, %s, NULL, %s, %s, %s, %s, NOW())
                """,
                (
                    draft.product_name,
                    draft.price_bgn,
                    draft.unit_metric,
                    draft.valid_until,
                    draft.city_label,
                    draft.source,
                    draft.confidence,
                    draft.external_id,
                    seller,
                ),
            )
        else:
            cursor.execute(
                """
                UPDATE promotions SET
                    product_name = %s,
                    price_bgn = %s,
                    unit_metric = %s,
                    valid_until = %s,
                    city_label = %s,
                    confidence = %s,
                    seller_name = COALESCE(%s, seller_name),
                    updated_at = NOW()
                WHERE id = %s
                """,
                (
                    draft.product_name,
                    draft.price_bgn,
                    draft.unit_metric,
                    draft.valid_until,
                    draft.city_label,
                    draft.confidence,
                    seller,
                    existing["id"],
                ),
            )


def upsert_baseline(connection: Connection, draft: IngestBaselineDraft) -> None:
    """Insert or update one baseline by (source, lower(product_name), city)."""
    city = draft.city_label
    with connection.cursor() as cursor:
        if city is None:
            cursor.execute(
                """
                SELECT id FROM baseline_prices
                WHERE source = %s
                  AND lower(product_name) = lower(%s)
                  AND city_label IS NULL
                LIMIT 1
                """,
                (draft.source, draft.product_name),
            )
        else:
            cursor.execute(
                """
                SELECT id FROM baseline_prices
                WHERE source = %s
                  AND lower(product_name) = lower(%s)
                  AND city_label = %s
                LIMIT 1
                """,
                (draft.source, draft.product_name, city),
            )
        existing = cursor.fetchone()
        last_seen = (
            draft.last_seen_price
            if draft.last_seen_price is not None
            else draft.price_bgn
        )
        now = datetime.now(timezone.utc)
        if existing is None:
            cursor.execute(
                """
                INSERT INTO baseline_prices (
                    product_name,
                    price_bgn,
                    unit_metric,
                    city_label,
                    source,
                    confidence,
                    last_seen_price,
                    last_updated
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    draft.product_name,
                    draft.price_bgn,
                    draft.unit_metric,
                    city,
                    draft.source,
                    draft.confidence,
                    last_seen,
                    now,
                ),
            )
        else:
            cursor.execute(
                """
                UPDATE baseline_prices SET
                    price_bgn = %s,
                    unit_metric = %s,
                    confidence = %s,
                    last_seen_price = %s,
                    last_updated = %s
                WHERE id = %s
                """,
                (
                    draft.price_bgn,
                    draft.unit_metric,
                    draft.confidence,
                    last_seen,
                    now,
                    existing["id"],
                ),
            )


def baseline_from_offer_list_price(
    draft: IngestOfferDraft,
    source: str = INGEST_SOURCE_BROSHURA_LIST,
    confidence: float = INGEST_CONFIDENCE_LIST_PRICE,
) -> IngestBaselineDraft | None:
    """Build a baseline draft from an offer's list_price_bgn when present."""
    if draft.list_price_bgn is None or draft.list_price_bgn <= 0:
        return None
    return IngestBaselineDraft(
        product_name=draft.product_name,
        price_bgn=float(draft.list_price_bgn),
        unit_metric=draft.unit_metric,
        source=source,
        confidence=confidence,
        city_label=draft.city_label,
        last_seen_price=float(draft.list_price_bgn),
    )


def upsert_offers(
    connection: Connection,
    drafts: list[IngestOfferDraft],
    *,
    upsert_list_price_baselines: bool = True,
) -> tuple[int, int]:
    """UPSERT many offer drafts; optionally write list-price baselines.

    Returns (offers_written, baselines_written).
    """
    baselines_written = 0
    for draft in drafts:
        upsert_promotion(connection, draft)
        if upsert_list_price_baselines:
            baseline = baseline_from_offer_list_price(draft)
            if baseline is not None:
                upsert_baseline(connection, baseline)
                baselines_written += 1
    connection.commit()
    return len(drafts), baselines_written


def upsert_baselines(
    connection: Connection,
    drafts: list[IngestBaselineDraft],
) -> int:
    """UPSERT many baseline drafts; returns count written."""
    for draft in drafts:
        upsert_baseline(connection, draft)
    connection.commit()
    return len(drafts)
