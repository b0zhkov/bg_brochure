"""Apply SQL schema migrations to the catalog database."""

from __future__ import annotations

from pathlib import Path

from psycopg import Connection

from bg_brochure.config import PROJECT_ROOT
from bg_brochure.constants import SCHEMA_SQL_RELATIVE_PATH
from bg_brochure.db.migrate import apply_all_migrations


def schema_sql_path() -> Path:
    """Absolute path to the primary schema SQL file."""
    return PROJECT_ROOT / SCHEMA_SQL_RELATIVE_PATH


def read_schema_sql() -> str:
    """Read schema SQL text from disk."""
    path = schema_sql_path()
    return path.read_text(encoding="utf-8")


def apply_schema(connection: Connection) -> None:
    """Execute all ordered SQL migrations (001 schema, 002 PostGIS, …)."""
    apply_all_migrations(connection)
