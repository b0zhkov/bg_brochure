"""User price feedback → soft quarantine + audit log."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from psycopg import Connection

from bg_brochure.config import PROJECT_ROOT
from bg_brochure.ranking.brands import canonicalize_brand

DEFAULT_FEEDBACK_LOG = PROJECT_ROOT / "data" / "raw" / "price-feedback.jsonl"


@dataclass(frozen=True, slots=True)
class FeedbackResult:
    """Outcome of a wrong-price quarantine request."""

    quarantined: int
    matched_ids: tuple[int, ...]
    product_query: str
    store_query: str | None
    reason: str
    dry_run: bool
    message: str


def feedback_log_path() -> Path:
    override = os.environ.get("BG_BROCHURE_FEEDBACK_LOG", "").strip()
    if override:
        return Path(override)
    return DEFAULT_FEEDBACK_LOG


def append_feedback_log(payload: dict[str, Any]) -> None:
    path = feedback_log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except OSError:
        return


def quarantine_promotions_by_ids(
    connection: Connection,
    promo_ids: list[int],
    *,
    dry_run: bool = False,
    reason: str = "user_feedback",
) -> int:
    """Soft-expire promotion rows by primary key (valid_until = now - 1s)."""
    if not promo_ids:
        return 0
    as_of = datetime.now(timezone.utc) - timedelta(seconds=1)
    if dry_run:
        return len(promo_ids)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE promotions
            SET valid_until = %s,
                confidence = LEAST(confidence, 0.15),
                source = CASE
                    WHEN source ILIKE '%%user_feedback%%' THEN source
                    ELSE source || '|user_feedback'
                END
            WHERE id = ANY(%s) AND valid_until >= NOW()
            """,
            (as_of, list(promo_ids)),
        )
        count = int(cursor.rowcount)
    connection.commit()
    return count


def find_active_promotions(
    connection: Connection,
    *,
    product_query: str,
    store_query: str | None = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Find active promos matching product name (and optional store/brand)."""
    product = (product_query or "").strip()
    if not product:
        return []
    store = (store_query or "").strip() or None
    brand = canonicalize_brand(store) if store else None

    sql = """
        SELECT id, product_name, price_bgn, seller_name, source, valid_until
        FROM promotions
        WHERE valid_until >= NOW()
          AND lower(product_name) LIKE lower(%s)
    """
    params: list[Any] = [f"%{product}%"]
    if store:
        # Match seller_name or brand tokens
        sql += " AND (lower(COALESCE(seller_name,'')) LIKE lower(%s)"
        params.append(f"%{store}%")
        if brand and brand.casefold() != store.casefold():
            sql += " OR lower(COALESCE(seller_name,'')) LIKE lower(%s)"
            params.append(f"%{brand}%")
        sql += ")"
    sql += " ORDER BY price_bgn ASC NULLS LAST LIMIT %s"
    params.append(limit)

    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()
    return [dict(row) for row in rows]


def quarantine_wrong_price(
    connection: Connection,
    *,
    product_query: str,
    store_query: str | None = None,
    promo_id: int | None = None,
    dry_run: bool = False,
    reason: str = "user_feedback",
    user_id: str | None = None,
    note: str | None = None,
) -> FeedbackResult:
    """Quarantine one promo by id, or active matches for product(+store).

    Free-text reports (no explicit promo_id) are capped tightly — 5 when a
    store is named, 1 when it isn't — since a single report currently has no
    way to confirm the reporter actually saw every matched row; the previous
    unconditional limit=50 (with *no* store filter at all when store_query
    was empty) let one message void up to 50 promotions across every chain.
    """
    matched_ids: list[int] = []
    previous_valid_until: dict[int, Any] = {}
    if promo_id is not None:
        matched_ids = [int(promo_id)]
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT valid_until FROM promotions WHERE id = %s", (promo_id,)
            )
            row = cursor.fetchone()
        if row is not None:
            previous_valid_until[int(promo_id)] = row["valid_until"]
    else:
        cap = 5 if (store_query or "").strip() else 1
        rows = find_active_promotions(
            connection,
            product_query=product_query,
            store_query=store_query,
            limit=cap,
        )
        matched_ids = [int(r["id"]) for r in rows]
        previous_valid_until = {int(r["id"]): r["valid_until"] for r in rows}

    quarantined = quarantine_promotions_by_ids(
        connection,
        matched_ids,
        dry_run=dry_run,
        reason=reason,
    )

    message = (
        f"Отбелязано: {quarantined} оферти скрити (грешна цена)."
        if quarantined
        else "Не намерих активна оферта за тази грешна цена."
    )
    if dry_run and matched_ids:
        message = f"dry-run: would quarantine {len(matched_ids)} row(s)."

    result = FeedbackResult(
        quarantined=quarantined if not dry_run else 0,
        matched_ids=tuple(matched_ids),
        product_query=product_query,
        store_query=store_query,
        reason=reason,
        dry_run=dry_run,
        message=message,
    )
    append_feedback_log(
        {
            "ts": datetime.now(timezone.utc).isoformat(),
            "product_query": product_query,
            "store_query": store_query,
            "promo_id": promo_id,
            "matched_ids": list(matched_ids),
            # Original expiry per row, so a wrongly-quarantined promo can be
            # restored by an operator — quarantine_promotions_by_ids overwrites
            # valid_until with no other record of what it was.
            "previous_valid_until": {
                str(pid): (dt.isoformat() if dt is not None else None)
                for pid, dt in previous_valid_until.items()
            },
            "quarantined": quarantined if not dry_run else 0,
            "dry_run": dry_run,
            "reason": reason,
            "user_id": user_id,
            "note": note,
        }
    )
    return result
