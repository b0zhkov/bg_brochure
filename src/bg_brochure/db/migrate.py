"""Apply ordered SQL migration files from the sql/ directory."""

from __future__ import annotations

from pathlib import Path

from psycopg import Connection

from bg_brochure.config import PROJECT_ROOT
from bg_brochure.constants import SQL_DIRECTORY_RELATIVE_PATH


def sql_directory() -> Path:
    """Absolute path to the sql migrations directory."""
    return PROJECT_ROOT / SQL_DIRECTORY_RELATIVE_PATH


def list_migration_files() -> list[Path]:
    """Return *.sql files sorted by filename (001_, 002_, …)."""
    directory = sql_directory()
    return sorted(directory.glob("*.sql"))


def apply_all_migrations(connection: Connection) -> list[str]:
    """Execute every migration file in order; return applied filenames."""
    applied: list[str] = []
    for path in list_migration_files():
        sql_text = path.read_text(encoding="utf-8")
        with connection.cursor() as cursor:
            cursor.execute(sql_text)
        applied.append(path.name)
    connection.commit()
    return applied
