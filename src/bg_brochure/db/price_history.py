"""Read-path queries against the price_history ledger (sql/008_price_history.sql).

Everything else that touches this table (db/gc.py, ingest/upsert.py,
ingest/price_sanity.py) only ever writes to it — this is the first reader,
added for bg-brochure-watch-check's "new low" detection.
"""

from __future__ import annotations

from datetime import timedelta

from psycopg import Connection

from bg_brochure.constants import WATCH_HISTORY_WINDOW_DAYS
from bg_brochure.db.gc import utc_now


def rolling_min_price(
    connection: Connection,
    product_name: str,
    *,
    window_days: int = WATCH_HISTORY_WINDOW_DAYS,
) -> float | None:
    """Lowest new_price_bgn recorded for product_name in the trailing window.

    Matches on lower(trim(product_name)) — the same normalization used
    elsewhere for grocery items (ranking/units.py normalize_product_name);
    price_history has no canonical product id to join on instead. Excludes
    quarantine_soft_expire rows so a price flagged as wrong by user feedback
    doesn't count as a legitimate historical low.
    """
    normalized = " ".join(product_name.split()).strip().lower()
    if not normalized:
        return None
    cutoff = utc_now() - timedelta(days=window_days)
    sql = """
        SELECT MIN(new_price_bgn) AS min_price
        FROM price_history
        WHERE lower(trim(product_name)) = %s
          AND recorded_at >= %s
          AND change_kind != 'quarantine_soft_expire'
    """
    with connection.cursor() as cursor:
        cursor.execute(sql, (normalized, cutoff))
        row = cursor.fetchone()
    if row is None or row["min_price"] is None:
        return None
    return float(row["min_price"])
