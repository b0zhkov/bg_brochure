"""Apply ordered SQL migration files from the sql/ directory."""

from __future__ import annotations

from pathlib import Path

from psycopg import Connection

from bg_brochure.config import PROJECT_ROOT
from bg_brochure.constants import SQL_DIRECTORY_RELATIVE_PATH

_LEDGER_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    filename    TEXT PRIMARY KEY,
    applied_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
)
"""


def sql_directory() -> Path:
    """Absolute path to the sql migrations directory."""
    return PROJECT_ROOT / SQL_DIRECTORY_RELATIVE_PATH


def list_migration_files() -> list[Path]:
    """Return *.sql files sorted by filename (001_, 002_, …)."""
    directory = sql_directory()
    return sorted(directory.glob("*.sql"))


def apply_all_migrations(connection: Connection) -> list[str]:
    """Execute migration files not yet recorded in the schema_migrations
    ledger; return the filenames actually applied this call.

    Every hot Telegram-facing CLI path calls this before doing any real work
    (search, ranking, feedback, ...), so the common case — nothing new to
    apply — must be cheap. Before this ledger existed, every single call
    re-executed all migration files (including CREATE INDEX round trips)
    regardless of whether anything had changed; the ledger table is
    bootstrapped here directly (not as a numbered sql/*.sql file) so there is
    no chicken-and-egg problem querying a ledger that might not exist yet.
    """
    with connection.cursor() as cursor:
        cursor.execute(_LEDGER_TABLE_SQL)
        cursor.execute("SELECT filename FROM schema_migrations")
        already_applied = {row["filename"] for row in cursor.fetchall()}

    applied: list[str] = []
    for path in list_migration_files():
        if path.name in already_applied:
            continue
        sql_text = path.read_text(encoding="utf-8")
        with connection.cursor() as cursor:
            cursor.execute(sql_text)
            cursor.execute(
                "INSERT INTO schema_migrations (filename) VALUES (%s) "
                "ON CONFLICT (filename) DO NOTHING",
                (path.name,),
            )
        applied.append(path.name)
    connection.commit()
    return applied
