"""Write product_vector embeddings into promotions and baselines."""

from __future__ import annotations

from dataclasses import dataclass

from psycopg import Connection

from bg_brochure.constants import EMBED_BATCH_SIZE
from bg_brochure.embeddings.client import EmbedBackendInfo, embed_texts


@dataclass(frozen=True, slots=True)
class EmbedStoreResult:
    """Counts from an embedding update run."""

    promotions_updated: int
    baselines_updated: int
    backend: str
    model: str


def fetch_product_names_for_table(
    connection: Connection,
    table_name: str,
    missing_only: bool,
) -> list[tuple[int, str]]:
    """Return (id, product_name) rows to embed for promotions or baselines."""
    if table_name not in {"promotions", "baseline_prices"}:
        raise ValueError(f"Unsupported table: {table_name}")
    sql = f"SELECT id, product_name FROM {table_name}"
    if missing_only:
        sql += " WHERE product_vector IS NULL"
    sql += " ORDER BY id"
    with connection.cursor() as cursor:
        cursor.execute(sql)
        rows = cursor.fetchall()
    return [(int(row["id"]), str(row["product_name"])) for row in rows]


def vector_to_pg_literal(vector: list[float]) -> str:
    """Format a float list as a pgvector input string."""
    return "[" + ",".join(str(value) for value in vector) + "]"


def update_row_vector(
    connection: Connection,
    table_name: str,
    row_id: int,
    vector: list[float],
) -> None:
    """SET product_vector for one row."""
    if table_name not in {"promotions", "baseline_prices"}:
        raise ValueError(f"Unsupported table: {table_name}")
    sql = f"UPDATE {table_name} SET product_vector = %s::vector WHERE id = %s"
    literal = vector_to_pg_literal(vector)
    with connection.cursor() as cursor:
        cursor.execute(sql, (literal, row_id))


def embed_table_rows(
    connection: Connection,
    table_name: str,
    missing_only: bool,
    preferred_backend: str | None,
    batch_size: int = EMBED_BATCH_SIZE,
) -> tuple[int, EmbedBackendInfo | None]:
    """Embed and UPDATE rows for one table; return (count, backend_info)."""
    rows = fetch_product_names_for_table(connection, table_name, missing_only)
    if not rows:
        return 0, None

    updated = 0
    backend_info: EmbedBackendInfo | None = None
    for start in range(0, len(rows), batch_size):
        chunk = rows[start : start + batch_size]
        names = [name for _row_id, name in chunk]
        vectors, backend_info = embed_texts(names, preferred_backend=preferred_backend)
        for (row_id, _name), vector in zip(chunk, vectors, strict=True):
            update_row_vector(connection, table_name, row_id, vector)
            updated += 1
    connection.commit()
    return updated, backend_info


def embed_catalog(
    connection: Connection,
    missing_only: bool = True,
    preferred_backend: str | None = None,
) -> EmbedStoreResult:
    """Embed promotions and baselines product names into product_vector."""
    promo_count, promo_info = embed_table_rows(
        connection,
        "promotions",
        missing_only=missing_only,
        preferred_backend=preferred_backend,
    )
    base_count, base_info = embed_table_rows(
        connection,
        "baseline_prices",
        missing_only=missing_only,
        preferred_backend=preferred_backend,
    )
    info = promo_info or base_info
    backend = info.backend if info is not None else "none"
    model = info.model if info is not None else "none"
    return EmbedStoreResult(
        promotions_updated=promo_count,
        baselines_updated=base_count,
        backend=backend,
        model=model,
    )
