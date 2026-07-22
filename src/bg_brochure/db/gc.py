"""Garbage-collect expired promotions from the catalog."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from psycopg import Connection


@dataclass(frozen=True, slots=True)
class GcResult:
    """Outcome of an expired-promotion cleanup run."""

    deleted_promotions: int
    remaining_active_promotions: int
    ran_at: datetime
    dry_run: bool


def utc_now() -> datetime:
    """Current UTC timestamp with timezone info."""
    return datetime.now(timezone.utc)


def count_expired_promotions(connection: Connection, as_of: datetime) -> int:
    """Count promotions whose valid_until is strictly before as_of."""
    sql = "SELECT COUNT(*) AS count FROM promotions WHERE valid_until < %s"
    with connection.cursor() as cursor:
        cursor.execute(sql, (as_of,))
        row = cursor.fetchone()
    return int(row["count"]) if row is not None else 0


def count_active_promotions(connection: Connection, as_of: datetime | None = None) -> int:
    """Count promotions still active at as_of (default: now)."""
    active_time = as_of if as_of is not None else utc_now()
    sql = "SELECT COUNT(*) AS count FROM promotions WHERE valid_until >= %s"
    with connection.cursor() as cursor:
        cursor.execute(sql, (active_time,))
        row = cursor.fetchone()
    return int(row["count"]) if row is not None else 0


def delete_expired_promotions(
    connection: Connection,
    dry_run: bool = False,
) -> GcResult:
    """Delete (or count) promotions with valid_until < now()."""
    ran_at = utc_now()
    if dry_run:
        deleted_count = count_expired_promotions(connection, ran_at)
    else:
        deleted_count = execute_delete_expired(connection, ran_at)
        connection.commit()

    remaining_active = count_active_promotions(connection, ran_at)
    return GcResult(
        deleted_promotions=deleted_count,
        remaining_active_promotions=remaining_active,
        ran_at=ran_at,
        dry_run=dry_run,
    )


def execute_delete_expired(connection: Connection, as_of: datetime) -> int:
    """Run DELETE for expired promotions and return the rowcount."""
    sql = "DELETE FROM promotions WHERE valid_until < %s"
    with connection.cursor() as cursor:
        cursor.execute(sql, (as_of,))
        return int(cursor.rowcount)


def quarantine_uncredible_promotions(
    connection: Connection,
    *,
    dry_run: bool = False,
) -> dict[str, int]:
    """Soft-expire promotions that fail price sanity (food + tech)."""
    from bg_brochure.ingest.price_sanity import quarantine_insane_promotions

    return quarantine_insane_promotions(connection, dry_run=dry_run)
