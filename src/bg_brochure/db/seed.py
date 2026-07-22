"""Seed stores, promotions, and baselines from sample fixtures."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg import Connection

from bg_brochure.constants import (
    DEFAULT_CITY_LABEL,
    DEFAULT_PROMO_VALID_DAYS,
    EXPIRED_PROMO_DAYS_AGO,
    SOURCE_UNKNOWN,
)
from bg_brochure.ranking.fixtures_loader import load_fixture_document


@dataclass(frozen=True, slots=True)
class SeedResult:
    """Counts of rows written by a seed run."""

    stores_upserted: int
    promotions_inserted: int
    baselines_inserted: int
    expired_promotions_inserted: int


def utc_now() -> datetime:
    """Current UTC timestamp with timezone info."""
    return datetime.now(timezone.utc)


def seed_sample_catalog(
    connection: Connection,
    city_label: str | None = None,
    clear_existing: bool = True,
) -> SeedResult:
    """Load sample fixture offers/baselines into Postgres.

    Default ``city_label=None`` makes demo promos city-wide so quote works
    in Sofia, Plovdiv, Varna, and Burgas until real ingestion exists.

    When ``clear_existing`` is False, fixture promos are UPSERTed by
    (source, external_id) so live broshura rows are kept.
    """
    document = load_fixture_document()
    if clear_existing:
        clear_catalog_tables(connection)

    store_city = city_label if city_label is not None else DEFAULT_CITY_LABEL
    stores_upserted = upsert_stores_from_offers(
        connection=connection,
        raw_offers=document.get("offers", []),
        city_label=store_city,
    )
    valid_until = utc_now() + timedelta(days=DEFAULT_PROMO_VALID_DAYS)
    promotions_inserted = insert_promotions(
        connection=connection,
        raw_offers=document.get("offers", []),
        valid_until=valid_until,
        city_label=city_label,
        merge=not clear_existing,
    )
    baselines_inserted = insert_baselines(
        connection=connection,
        raw_baselines=document.get("baselines", []),
        city_label=city_label,
        merge=not clear_existing,
    )
    expired_promotions_inserted = 0
    if clear_existing:
        expired_promotions_inserted = insert_expired_test_promotion(
            connection=connection,
            city_label=city_label,
        )
    connection.commit()
    return SeedResult(
        stores_upserted=stores_upserted,
        promotions_inserted=promotions_inserted,
        baselines_inserted=baselines_inserted,
        expired_promotions_inserted=expired_promotions_inserted,
    )


def clear_catalog_tables(connection: Connection) -> None:
    """Remove fixture/demo promotion and baseline rows only.

    Never deletes:
    - live broshura/inbox promotions
    - store pins (multi-city fixture IDs also use a ``demo-`` prefix, so
      wiping stores would destroy geo data used for Maps/nearby)

    Safe for pytest and ``bg-brochure-seed`` against a production catalog.
    """
    # psycopg treats % as placeholders — escape wildcards as %%
    fixture_source_sql = """
        source ILIKE '%%fixture%%'
        OR source ILIKE '%%seed%%'
        OR source ILIKE '%%sample%%'
        OR source = 'demo'
    """
    with connection.cursor() as cursor:
        cursor.execute(f"DELETE FROM promotions WHERE {fixture_source_sql}")
        cursor.execute(f"DELETE FROM baseline_prices WHERE {fixture_source_sql}")
    connection.commit()


def upsert_stores_from_offers(
    connection: Connection,
    raw_offers: list[Any],
    city_label: str,
) -> int:
    """Insert distinct stores discovered in offer rows."""
    seen_store_ids: set[str] = set()
    upserted = 0
    for raw_offer in raw_offers:
        store_id = str(raw_offer["store_id"])
        if store_id in seen_store_ids:
            continue
        seen_store_ids.add(store_id)
        brand = str(raw_offer["store_brand"])
        write_store(
            connection=connection,
            store_id=store_id,
            brand=brand,
            city=city_label,
        )
        upserted += 1
    return upserted


def write_store(
    connection: Connection,
    store_id: str,
    brand: str,
    city: str,
) -> None:
    """Upsert one store row."""
    sql = """
        INSERT INTO stores (id, brand, city)
        VALUES (%s, %s, %s)
        ON CONFLICT (id) DO UPDATE
        SET brand = EXCLUDED.brand,
            city = EXCLUDED.city
    """
    with connection.cursor() as cursor:
        cursor.execute(sql, (store_id, brand, city))


def insert_promotions(
    connection: Connection,
    raw_offers: list[Any],
    valid_until: datetime,
    city_label: str | None,
    merge: bool = False,
) -> int:
    """Insert or merge active promotions from fixture offer objects."""
    inserted = 0
    for raw_offer in raw_offers:
        brand = str(raw_offer.get("store_brand") or "").strip() or None
        store_id = str(raw_offer["store_id"])
        product_name = str(raw_offer["product_name"])
        source = str(raw_offer.get("source", "fixture_promo"))
        external_id = str(
            raw_offer.get("external_id")
            or f"seed:{store_id}:{product_name}"
        )
        write_promotion(
            connection=connection,
            product_name=product_name,
            price_bgn=float(raw_offer["price_bgn"]),
            unit_metric=str(raw_offer["unit_metric"]),
            valid_until=valid_until,
            city_label=city_label,
            store_id=store_id,
            source=source,
            confidence=float(raw_offer.get("confidence", 0.0)),
            seller_name=brand,
            external_id=external_id,
            merge=merge,
        )
        inserted += 1
    return inserted


def write_promotion(
    connection: Connection,
    product_name: str,
    price_bgn: float,
    unit_metric: str,
    valid_until: datetime,
    city_label: str | None,
    store_id: str | None,
    source: str,
    confidence: float,
    seller_name: str | None = None,
    external_id: str | None = None,
    merge: bool = False,
) -> None:
    """Insert one promotion row (or UPSERT by source+external_id when merge)."""
    if merge and external_id:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id FROM promotions
                WHERE source = %s AND external_id = %s
                LIMIT 1
                """,
                (source, external_id),
            )
            existing = cursor.fetchone()
            if existing is not None:
                cursor.execute(
                    """
                    UPDATE promotions SET
                        product_name = %s,
                        price_bgn = %s,
                        unit_metric = %s,
                        valid_until = %s,
                        city_label = %s,
                        specific_store_id = %s,
                        confidence = %s,
                        seller_name = COALESCE(%s, seller_name)
                    WHERE id = %s
                    """,
                    (
                        product_name,
                        price_bgn,
                        unit_metric,
                        valid_until,
                        city_label,
                        store_id,
                        confidence,
                        seller_name,
                        existing["id"],
                    ),
                )
                return

    sql = """
        INSERT INTO promotions (
            product_name,
            price_bgn,
            unit_metric,
            valid_until,
            city_label,
            specific_store_id,
            source,
            confidence,
            seller_name,
            external_id
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    with connection.cursor() as cursor:
        cursor.execute(
            sql,
            (
                product_name,
                price_bgn,
                unit_metric,
                valid_until,
                city_label,
                store_id,
                source,
                confidence,
                seller_name,
                external_id,
            ),
        )


def insert_baselines(
    connection: Connection,
    raw_baselines: list[Any],
    city_label: str | None,
    merge: bool = False,
) -> int:
    """Insert or merge baseline price rows from fixture objects."""
    inserted = 0
    for raw_baseline in raw_baselines:
        last_seen_raw = raw_baseline.get("last_seen_price")
        last_seen = float(last_seen_raw) if last_seen_raw is not None else None
        source = str(raw_baseline.get("source", SOURCE_UNKNOWN))
        product_name = str(raw_baseline["product_name"])
        write_baseline(
            connection=connection,
            product_name=product_name,
            price_bgn=float(raw_baseline["price_bgn"]),
            unit_metric=str(raw_baseline["unit_metric"]),
            city_label=city_label,
            source=source,
            confidence=float(raw_baseline.get("confidence", 0.0)),
            last_seen_price=last_seen,
            merge=merge,
        )
        inserted += 1
    return inserted


def write_baseline(
    connection: Connection,
    product_name: str,
    price_bgn: float,
    unit_metric: str,
    city_label: str | None,
    source: str,
    confidence: float,
    last_seen_price: float | None,
    merge: bool = False,
) -> None:
    """Insert one baseline_prices row (or update matching source+name when merge)."""
    if merge:
        with connection.cursor() as cursor:
            if city_label is None:
                cursor.execute(
                    """
                    SELECT id FROM baseline_prices
                    WHERE source = %s AND lower(product_name) = lower(%s)
                      AND city_label IS NULL
                    LIMIT 1
                    """,
                    (source, product_name),
                )
            else:
                cursor.execute(
                    """
                    SELECT id FROM baseline_prices
                    WHERE source = %s AND lower(product_name) = lower(%s)
                      AND city_label = %s
                    LIMIT 1
                    """,
                    (source, product_name, city_label),
                )
            existing = cursor.fetchone()
            if existing is not None:
                cursor.execute(
                    """
                    UPDATE baseline_prices SET
                        price_bgn = %s,
                        unit_metric = %s,
                        confidence = %s,
                        last_seen_price = %s,
                        last_updated = NOW()
                    WHERE id = %s
                    """,
                    (
                        price_bgn,
                        unit_metric,
                        confidence,
                        last_seen_price if last_seen_price is not None else price_bgn,
                        existing["id"],
                    ),
                )
                return

    sql = """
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
        VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
    """
    with connection.cursor() as cursor:
        cursor.execute(
            sql,
            (
                product_name,
                price_bgn,
                unit_metric,
                city_label,
                source,
                confidence,
                last_seen_price,
            ),
        )


def insert_expired_test_promotion(
    connection: Connection,
    city_label: str | None,
) -> int:
    """Insert one already-expired promo so GC can be smoke-tested."""
    expired_at = utc_now() - timedelta(days=EXPIRED_PROMO_DAYS_AGO)
    write_promotion(
        connection=connection,
        product_name="expired-test-item",
        price_bgn=0.99,
        unit_metric="1 pcs",
        valid_until=expired_at,
        city_label=city_label,
        store_id="lidl-demo-1",
        source="seed_expired_fixture",
        confidence=1.0,
        external_id="seed:expired-test-item",
        merge=False,
    )
    return 1
