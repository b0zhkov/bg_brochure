"""Postgres connection helpers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg import Connection
from psycopg.rows import dict_row

from bg_brochure.config import get_database_url, get_db_connect_timeout_seconds


def connect(database_url: str | None = None) -> Connection:
    """Open a Postgres connection using dict rows."""
    url = database_url if database_url is not None else get_database_url()
    timeout_seconds = get_db_connect_timeout_seconds()
    return psycopg.connect(
        url,
        row_factory=dict_row,
        connect_timeout=timeout_seconds,
    )


@contextmanager
def connection_context(database_url: str | None = None) -> Iterator[Connection]:
    """Yield a connection and close it when the block exits."""
    connection = connect(database_url)
    try:
        yield connection
    finally:
        connection.close()
