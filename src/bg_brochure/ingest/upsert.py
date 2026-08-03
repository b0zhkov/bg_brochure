"""UPSERT ingested offers into promotions and optional baselines."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from psycopg import Connection, Cursor

from bg_brochure.constants import (
    INGEST_CONFIDENCE_LIST_PRICE,
    INGEST_SOURCE_BROSHURA_LIST,
)
from bg_brochure.ingest.models import IngestBaselineDraft, IngestOfferDraft
from bg_brochure.ranking.brands import canonicalize_brand


def _price_changed(old_price_bgn: Decimal | float | None, new_price_bgn: float) -> bool:
    """True on first insert or when the price actually moved.

    Compares at the column's own NUMERIC(12,4) precision — no fuzzy
    tolerance — so float/Decimal round-tripping doesn't manufacture a
    history row for a price that didn't really change.
    """
    if old_price_bgn is None:
        return True
    return round(float(old_price_bgn), 4) != round(float(new_price_bgn), 4)


def _record_price_history(
    cursor: Cursor[Any],
    *,
    entity_type: str,
    entity_id: int,
    product_name: str,
    city_label: str | None,
    seller_name: str | None,
    specific_store_id: str | None,
    source: str,
    external_id: str | None,
    unit_metric: str,
    old_price_bgn: Decimal | float | None,
    new_price_bgn: float,
    old_valid_until: datetime | None,
    new_valid_until: datetime | None,
    change_kind: str,
) -> None:
    cursor.execute(
        """
        INSERT INTO price_history (
            entity_type, entity_id, product_name, city_label, seller_name,
            specific_store_id, source, external_id, unit_metric,
            old_price_bgn, new_price_bgn, old_valid_until, new_valid_until,
            change_kind
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            entity_type,
            entity_id,
            product_name,
            city_label,
            seller_name,
            specific_store_id,
            source,
            external_id,
            unit_metric,
            old_price_bgn,
            new_price_bgn,
            old_valid_until,
            new_valid_until,
            change_kind,
        ),
    )


def upsert_promotion(connection: Connection, draft: IngestOfferDraft) -> None:
    """Insert or update one promotion by (source, external_id).

    Writes a price_history row on first insert and on any real price/expiry
    change — not on a same-price re-upsert (kolkostruva re-upserts nearly all
    of its ~18k baselines daily even when nothing moved; logging every no-op
    refresh would balloon the history table for zero information).
    """
    seller = None
    if draft.seller_name:
        seller = canonicalize_brand(draft.seller_name) or str(draft.seller_name).strip()

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, price_bgn, valid_until, specific_store_id FROM promotions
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
                RETURNING id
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
            new_id = cursor.fetchone()["id"]
            _record_price_history(
                cursor,
                entity_type="promotion",
                entity_id=new_id,
                product_name=draft.product_name,
                city_label=draft.city_label,
                seller_name=seller,
                specific_store_id=None,
                source=draft.source,
                external_id=draft.external_id,
                unit_metric=draft.unit_metric,
                old_price_bgn=None,
                new_price_bgn=draft.price_bgn,
                old_valid_until=None,
                new_valid_until=draft.valid_until,
                change_kind="insert",
            )
        else:
            changed = _price_changed(existing["price_bgn"], draft.price_bgn) or (
                existing["valid_until"] != draft.valid_until
            )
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
            if changed:
                _record_price_history(
                    cursor,
                    entity_type="promotion",
                    entity_id=existing["id"],
                    product_name=draft.product_name,
                    city_label=draft.city_label,
                    seller_name=seller,
                    specific_store_id=existing["specific_store_id"],
                    source=draft.source,
                    external_id=draft.external_id,
                    unit_metric=draft.unit_metric,
                    old_price_bgn=existing["price_bgn"],
                    new_price_bgn=draft.price_bgn,
                    old_valid_until=existing["valid_until"],
                    new_valid_until=draft.valid_until,
                    change_kind="price_update",
                )


def upsert_baseline(connection: Connection, draft: IngestBaselineDraft) -> None:
    """Insert or update one baseline by (source, lower(name), city, seller).

    seller_name lets the same product/city carry one baseline per chain
    (kolkostruva's per-chain daily regular price) instead of colliding into
    a single store-agnostic row — city_label and seller_name both use
    NULL-safe comparison so older sources without a chain still dedupe.

    Writes a price_history row on first insert and on any real price change,
    same no-op-suppression reasoning as upsert_promotion.
    """
    city = draft.city_label
    seller = draft.seller_name
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, price_bgn FROM baseline_prices
            WHERE source = %s
              AND lower(product_name) = lower(%s)
              AND city_label IS NOT DISTINCT FROM %s
              AND lower(seller_name) IS NOT DISTINCT FROM lower(%s)
            LIMIT 1
            """,
            (draft.source, draft.product_name, city, seller),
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
                    last_updated,
                    seller_name
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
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
                    seller,
                ),
            )
            new_id = cursor.fetchone()["id"]
            _record_price_history(
                cursor,
                entity_type="baseline",
                entity_id=new_id,
                product_name=draft.product_name,
                city_label=city,
                seller_name=seller,
                specific_store_id=None,
                source=draft.source,
                external_id=None,
                unit_metric=draft.unit_metric,
                old_price_bgn=None,
                new_price_bgn=draft.price_bgn,
                old_valid_until=None,
                new_valid_until=None,
                change_kind="insert",
            )
        else:
            changed = _price_changed(existing["price_bgn"], draft.price_bgn)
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
            if changed:
                _record_price_history(
                    cursor,
                    entity_type="baseline",
                    entity_id=existing["id"],
                    product_name=draft.product_name,
                    city_label=city,
                    seller_name=seller,
                    specific_store_id=None,
                    source=draft.source,
                    external_id=None,
                    unit_metric=draft.unit_metric,
                    old_price_bgn=existing["price_bgn"],
                    new_price_bgn=draft.price_bgn,
                    old_valid_until=None,
                    new_valid_until=None,
                    change_kind="price_update",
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
