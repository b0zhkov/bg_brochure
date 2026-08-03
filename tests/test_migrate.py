"""Tests for the schema_migrations ledger in db/migrate.py."""

from __future__ import annotations

import pytest

from bg_brochure.config import get_database_url
from bg_brochure.db.connection import connection_context
from bg_brochure.db.migrate import apply_all_migrations, list_migration_files


def postgres_is_reachable() -> bool:
    try:
        with connection_context() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 AS ok")
                row = cursor.fetchone()
        return row is not None and int(row["ok"]) == 1
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not postgres_is_reachable(),
    reason=f"Postgres not reachable at {get_database_url()}",
)


def test_apply_all_migrations_is_idempotent_via_ledger() -> None:
    """A second call with nothing new must execute (and apply) nothing."""
    with connection_context() as connection:
        apply_all_migrations(connection)
        second = apply_all_migrations(connection)
        assert second == []


def test_schema_migrations_ledger_records_every_file() -> None:
    with connection_context() as connection:
        apply_all_migrations(connection)
        with connection.cursor() as cursor:
            cursor.execute("SELECT filename FROM schema_migrations")
            recorded = {row["filename"] for row in cursor.fetchall()}
    all_files = {p.name for p in list_migration_files()}
    assert all_files <= recorded


def test_apply_all_migrations_bootstraps_ledger_table() -> None:
    """The ledger table itself must exist after a call, with no numbered
    sql/*.sql file needed to create it (bootstrapped directly in Python)."""
    with connection_context() as connection:
        apply_all_migrations(connection)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT to_regclass('public.schema_migrations') AS reg"
            )
            row = cursor.fetchone()
    assert row["reg"] is not None
