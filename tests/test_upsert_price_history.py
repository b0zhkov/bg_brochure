"""Integration tests: upsert_promotion/upsert_baseline write price_history."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from bg_brochure.config import get_database_url
from bg_brochure.constants import INGEST_SOURCE_BROSHURA, INGEST_SOURCE_INBOX_BASELINE
from bg_brochure.db.connection import connection_context
from bg_brochure.db.schema import apply_schema
from bg_brochure.ingest.models import IngestBaselineDraft, IngestOfferDraft
from bg_brochure.ingest.upsert import upsert_baseline, upsert_promotion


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


def _history_rows(connection, entity_type: str, external_id: str | None = None) -> list[dict]:
    with connection.cursor() as cursor:
        if external_id is not None:
            cursor.execute(
                "SELECT * FROM price_history WHERE entity_type = %s AND external_id = %s ORDER BY id",
                (entity_type, external_id),
            )
        else:
            cursor.execute(
                "SELECT * FROM price_history WHERE entity_type = %s ORDER BY id",
                (entity_type,),
            )
        return list(cursor.fetchall())


@pytest.fixture
def clean_schema() -> None:
    with connection_context() as connection:
        apply_schema(connection)
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM price_history")
            cursor.execute("DELETE FROM promotions")
            cursor.execute("DELETE FROM baseline_prices")
        connection.commit()


def test_upsert_promotion_first_insert_writes_insert_history(clean_schema: None) -> None:
    draft = IngestOfferDraft(
        external_id="test:history:promo:1",
        product_name="Тест мляко 1л",
        price_bgn=2.5,
        unit_metric="l",
        valid_until=datetime.now(timezone.utc) + timedelta(days=1),
        source=INGEST_SOURCE_BROSHURA,
        confidence=0.9,
    )
    with connection_context() as connection:
        upsert_promotion(connection, draft)
        connection.commit()
        rows = _history_rows(connection, "promotion", draft.external_id)

    assert len(rows) == 1
    assert rows[0]["change_kind"] == "insert"
    assert rows[0]["old_price_bgn"] is None
    assert float(rows[0]["new_price_bgn"]) == 2.5


def test_upsert_promotion_price_change_writes_price_update(clean_schema: None) -> None:
    draft = IngestOfferDraft(
        external_id="test:history:promo:2",
        product_name="Тест мляко 1л",
        price_bgn=2.5,
        unit_metric="l",
        valid_until=datetime.now(timezone.utc) + timedelta(days=1),
        source=INGEST_SOURCE_BROSHURA,
        confidence=0.9,
    )
    with connection_context() as connection:
        upsert_promotion(connection, draft)
        connection.commit()

        changed_draft = IngestOfferDraft(
            external_id=draft.external_id,
            product_name=draft.product_name,
            price_bgn=2.2,
            unit_metric=draft.unit_metric,
            valid_until=draft.valid_until,
            source=draft.source,
            confidence=draft.confidence,
        )
        upsert_promotion(connection, changed_draft)
        connection.commit()
        rows = _history_rows(connection, "promotion", draft.external_id)

    assert len(rows) == 2
    assert rows[1]["change_kind"] == "price_update"
    assert float(rows[1]["old_price_bgn"]) == 2.5
    assert float(rows[1]["new_price_bgn"]) == 2.2


def test_upsert_promotion_same_price_writes_no_new_history(clean_schema: None) -> None:
    draft = IngestOfferDraft(
        external_id="test:history:promo:3",
        product_name="Тест мляко 1л",
        price_bgn=2.5,
        unit_metric="l",
        valid_until=datetime.now(timezone.utc) + timedelta(days=1),
        source=INGEST_SOURCE_BROSHURA,
        confidence=0.9,
    )
    with connection_context() as connection:
        upsert_promotion(connection, draft)
        connection.commit()
        upsert_promotion(connection, draft)  # identical re-upsert, e.g. daily re-ingest
        connection.commit()
        rows = _history_rows(connection, "promotion", draft.external_id)

    assert len(rows) == 1
    assert rows[0]["change_kind"] == "insert"


def test_upsert_baseline_history_insert_then_price_update(clean_schema: None) -> None:
    draft = IngestBaselineDraft(
        product_name="Тест ориз 1кг",
        price_bgn=3.0,
        unit_metric="kg",
        source=INGEST_SOURCE_INBOX_BASELINE,
        confidence=0.9,
        city_label="Sofia",
        seller_name="TestChain",
    )
    with connection_context() as connection:
        upsert_baseline(connection, draft)
        connection.commit()

        cheaper = IngestBaselineDraft(
            product_name=draft.product_name,
            price_bgn=2.7,
            unit_metric=draft.unit_metric,
            source=draft.source,
            confidence=draft.confidence,
            city_label=draft.city_label,
            seller_name=draft.seller_name,
        )
        upsert_baseline(connection, cheaper)
        connection.commit()

        same = IngestBaselineDraft(
            product_name=draft.product_name,
            price_bgn=2.7,
            unit_metric=draft.unit_metric,
            source=draft.source,
            confidence=draft.confidence,
            city_label=draft.city_label,
            seller_name=draft.seller_name,
        )
        upsert_baseline(connection, same)
        connection.commit()

        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT * FROM price_history
                WHERE entity_type = 'baseline' AND product_name = %s AND seller_name = %s
                ORDER BY id
                """,
                (draft.product_name, draft.seller_name),
            )
            rows = list(cursor.fetchall())

    assert len(rows) == 2
    assert rows[0]["change_kind"] == "insert"
    assert float(rows[0]["new_price_bgn"]) == 3.0
    assert rows[1]["change_kind"] == "price_update"
    assert float(rows[1]["old_price_bgn"]) == 3.0
    assert float(rows[1]["new_price_bgn"]) == 2.7
