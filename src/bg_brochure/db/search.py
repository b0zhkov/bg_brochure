"""Hybrid catalog search: exact keyword + optional vector similarity."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from psycopg import Connection

from bg_brochure.constants import (
    DEFAULT_MIN_CONFIDENCE,
    SOURCE_PRIORITY_OTHER,
    SOURCE_PRIORITY_PREFIXES,
    SOURCE_UNKNOWN,
    VECTOR_MAX_DISTANCE,
    VECTOR_SEARCH_LIMIT,
)
from bg_brochure.db.embed_store import vector_to_pg_literal
from bg_brochure.embeddings.client import embed_texts
from bg_brochure.ingest.price_sanity import (
    filter_credible_baselines,
    filter_credible_offers,
)
from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.ranking.units import (
    normalize_product_name,
    product_name_matches_query,
)


@dataclass(frozen=True, slots=True)
class CatalogSearchResult:
    """Offers and baselines matched for a shopping list from the DB."""

    offers: list[ProductOffer]
    baselines: list[BaselinePrice]
    unmatched_names: list[str]
    active_as_of: datetime


def utc_now() -> datetime:
    """Current UTC timestamp with timezone info."""
    return datetime.now(timezone.utc)


def default_use_vector() -> bool:
    """Whether hybrid vector search is enabled (env BG_BROCHURE_USE_VECTOR).

    Default **False** for agent quote/run paths so each CLI process does not
    load sentence-transformers. Set BG_BROCHURE_USE_VECTOR=1 or pass
    use_vector=True for fuzzy product matching.
    """
    import os

    raw = os.environ.get("BG_BROCHURE_USE_VECTOR", "0").strip().casefold()
    return raw in {"1", "true", "yes", "on"}


def search_catalog_for_list(
    connection: Connection,
    shopping_list: list[ShoppingItem],
    city: str | None = None,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    use_vector: bool | None = None,
) -> CatalogSearchResult:
    """Find active promotions and baselines for each list item (hybrid)."""
    if use_vector is None:
        use_vector = default_use_vector()
    active_as_of = utc_now()
    all_offers: list[ProductOffer] = []
    all_baselines: list[BaselinePrice] = []
    unmatched_names: list[str] = []

    for item in shopping_list:
        raw_offers = filter_credible_offers(
            fetch_offers_hybrid(
                connection=connection,
                product_name=item.name,
                city=city,
                min_confidence=min_confidence,
                active_as_of=active_as_of,
                use_vector=use_vector,
            )
        )
        # Drop SQL substring false friends early (кисело for «мляко», cheese, …)
        # and enforce model/SKU identity when the query is specific.
        from bg_brochure.ranking.product_identity import (
            filter_offers_by_query_identity,
        )

        from bg_brochure.ranking.offer_quality import filter_rankable_offers

        item_offers = [
            offer
            for offer in raw_offers
            if product_name_matches_query(offer.product_name, item.name)
        ]
        item_offers = filter_rankable_offers(item_offers)
        item_offers = filter_offers_by_query_identity(item_offers, item.name)
        raw_baselines = filter_credible_baselines(
            fetch_baselines_hybrid(
                connection=connection,
                product_name=item.name,
                city=city,
                min_confidence=min_confidence,
                use_vector=use_vector,
            )
        )
        item_baselines = [
            baseline
            for baseline in raw_baselines
            if product_name_matches_query(baseline.product_name, item.name)
        ]
        all_offers.extend(item_offers)
        all_baselines.extend(item_baselines)
        if not item_offers and not item_baselines:
            unmatched_names.append(item.name)

    return CatalogSearchResult(
        offers=dedupe_offers(all_offers),
        baselines=dedupe_baselines(all_baselines),
        unmatched_names=unmatched_names,
        active_as_of=active_as_of,
    )


def fetch_offers_hybrid(
    connection: Connection,
    product_name: str,
    city: str | None,
    min_confidence: float,
    active_as_of: datetime,
    use_vector: bool,
) -> list[ProductOffer]:
    """Exact + substring (pack variants / tech titles); optional vector if empty.

    Exact-only miss would drop «яйца M размер» when «яйца» exact rows exist,
    so substring results are always merged with exact hits.
    """
    exact = fetch_active_offers_for_name(
        connection=connection,
        product_name=product_name,
        city=city,
        min_confidence=min_confidence,
        active_as_of=active_as_of,
    )
    substring = fetch_active_offers_substring(
        connection=connection,
        product_name=product_name,
        city=city,
        min_confidence=min_confidence,
        active_as_of=active_as_of,
    )
    merged = dedupe_offers(exact + substring)
    if merged:
        return merged
    if not use_vector:
        return []
    return fetch_active_offers_by_vector(
        connection=connection,
        product_name=product_name,
        city=city,
        min_confidence=min_confidence,
        active_as_of=active_as_of,
    )


def fetch_baselines_hybrid(
    connection: Connection,
    product_name: str,
    city: str | None,
    min_confidence: float,
    use_vector: bool,
) -> list[BaselinePrice]:
    """Exact → substring → optional vector for baselines.

    City-scoped miss falls back to city-wide (NULL city_label) baselines so
    savings still work when promo is local but baseline is national/demo.
    """
    exact = fetch_baselines_for_name(
        connection=connection,
        product_name=product_name,
        city=city,
        min_confidence=min_confidence,
    )
    if not exact and city:
        exact = fetch_baselines_for_name(
            connection=connection,
            product_name=product_name,
            city=None,
            min_confidence=min_confidence,
        )
    if exact:
        return exact
    sub = fetch_baselines_substring(
        connection=connection,
        product_name=product_name,
        city=city,
        min_confidence=min_confidence,
    )
    if not sub and city:
        sub = fetch_baselines_substring(
            connection=connection,
            product_name=product_name,
            city=None,
            min_confidence=min_confidence,
        )
    if sub:
        return sub
    if not use_vector:
        return []
    vector_hits = fetch_baselines_by_vector(
        connection=connection,
        product_name=product_name,
        city=city,
        min_confidence=min_confidence,
    )
    if vector_hits or not city:
        return vector_hits
    return fetch_baselines_by_vector(
        connection=connection,
        product_name=product_name,
        city=None,
        min_confidence=min_confidence,
    )


_OFFER_SELECT = """
        SELECT
            p.product_name,
            p.price_bgn,
            p.unit_metric,
            p.source,
            p.confidence,
            p.valid_until,
            p.specific_store_id,
            p.seller_name,
            s.brand AS joined_brand,
            COALESCE(s.brand, p.specific_store_id, 'unknown') AS store_brand,
            COALESCE(p.specific_store_id, 'city-wide') AS store_id
        FROM promotions p
        LEFT JOIN stores s ON s.id = p.specific_store_id
"""


def fetch_active_offers_for_name(
    connection: Connection,
    product_name: str,
    city: str | None,
    min_confidence: float,
    active_as_of: datetime,
) -> list[ProductOffer]:
    """Query active promotions for one product name (exact)."""
    normalized_name = normalize_product_name(product_name)
    sql = _OFFER_SELECT + """
        WHERE lower(trim(p.product_name)) = %s
          AND p.valid_until >= %s
          AND p.confidence >= %s
    """
    params: list[object] = [normalized_name, active_as_of, min_confidence]
    sql, params = append_city_filter(sql, params, city, column="p.city_label")

    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()
    return [row_to_product_offer(row) for row in rows]


def fetch_active_offers_substring(
    connection: Connection,
    product_name: str,
    city: str | None,
    min_confidence: float,
    active_as_of: datetime,
    limit: int = 80,
) -> list[ProductOffer]:
    """Query promotions whose title *contains* the query (tech / long catalog names).

    Example: query «телевизор» matches «Телевизор Crown 43FB12AWF SMART TV…».
    Higher limit so multiple major chains (Kaufland, Billa, Lidl, …) all appear.
    """
    needle = normalize_product_name(product_name).strip()
    if len(needle) < 3:
        return []
    # Avoid super-short accidental matches; escape LIKE wildcards in user text
    escaped = (
        needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    )
    pattern = f"%{escaped}%"
    sql = _OFFER_SELECT + """
        WHERE lower(p.product_name) LIKE %s ESCAPE '\\'
          AND p.valid_until >= %s
          AND p.confidence >= %s
    """
    params: list[object] = [pattern, active_as_of, min_confidence]
    sql, params = append_city_filter(sql, params, city, column="p.city_label")
    sql += " ORDER BY p.price_bgn ASC LIMIT %s"
    params.append(limit)

    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()
    return [row_to_product_offer(row) for row in rows]


def fetch_active_offers_by_vector(
    connection: Connection,
    product_name: str,
    city: str | None,
    min_confidence: float,
    active_as_of: datetime,
) -> list[ProductOffer]:
    """Nearest promotions by product_vector cosine distance."""
    try:
        vectors, _info = embed_texts([product_name])
    except Exception:
        return []
    if not vectors:
        return []
    literal = vector_to_pg_literal(vectors[0])
    sql = """
        SELECT
            p.product_name,
            p.price_bgn,
            p.unit_metric,
            p.source,
            p.confidence,
            p.valid_until,
            p.specific_store_id,
            p.seller_name,
            s.brand AS joined_brand,
            COALESCE(s.brand, p.specific_store_id, 'unknown') AS store_brand,
            COALESCE(p.specific_store_id, 'city-wide') AS store_id,
            (p.product_vector <=> %s::vector) AS distance
        FROM promotions p
        LEFT JOIN stores s ON s.id = p.specific_store_id
        WHERE p.product_vector IS NOT NULL
          AND p.valid_until >= %s
          AND p.confidence >= %s
          AND (p.product_vector <=> %s::vector) <= %s
    """
    params: list[object] = [
        literal,
        active_as_of,
        min_confidence,
        literal,
        VECTOR_MAX_DISTANCE,
    ]
    sql, params = append_city_filter(sql, params, city, column="p.city_label")
    sql += " ORDER BY distance ASC LIMIT %s"
    params.append(VECTOR_SEARCH_LIMIT)

    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()
    return [row_to_product_offer(row) for row in rows]


def fetch_baselines_for_name(
    connection: Connection,
    product_name: str,
    city: str | None,
    min_confidence: float,
) -> list[BaselinePrice]:
    """Query baseline prices for one product name (exact)."""
    normalized_name = normalize_product_name(product_name)
    sql = """
        SELECT
            product_name,
            price_bgn,
            unit_metric,
            source,
            confidence,
            last_seen_price
        FROM baseline_prices
        WHERE lower(trim(product_name)) = %s
          AND confidence >= %s
    """
    params: list[object] = [normalized_name, min_confidence]
    sql, params = append_city_filter(sql, params, city, column="city_label")

    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()
    return [row_to_baseline(row) for row in rows]


def fetch_baselines_substring(
    connection: Connection,
    product_name: str,
    city: str | None,
    min_confidence: float,
    limit: int = 20,
) -> list[BaselinePrice]:
    """Baselines whose product_name contains the query string."""
    needle = normalize_product_name(product_name).strip()
    if len(needle) < 3:
        return []
    escaped = (
        needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    )
    pattern = f"%{escaped}%"
    sql = """
        SELECT
            product_name,
            price_bgn,
            unit_metric,
            source,
            confidence,
            last_seen_price
        FROM baseline_prices
        WHERE lower(product_name) LIKE %s ESCAPE '\\'
          AND confidence >= %s
    """
    params: list[object] = [pattern, min_confidence]
    sql, params = append_city_filter(sql, params, city, column="city_label")
    sql += " ORDER BY price_bgn ASC LIMIT %s"
    params.append(limit)
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()
    return [row_to_baseline(row) for row in rows]


def fetch_baselines_by_vector(
    connection: Connection,
    product_name: str,
    city: str | None,
    min_confidence: float,
) -> list[BaselinePrice]:
    """Nearest baselines by product_vector distance."""
    try:
        vectors, _info = embed_texts([product_name])
    except Exception:
        return []
    if not vectors:
        return []
    literal = vector_to_pg_literal(vectors[0])
    sql = """
        SELECT
            product_name,
            price_bgn,
            unit_metric,
            source,
            confidence,
            last_seen_price,
            (product_vector <=> %s::vector) AS distance
        FROM baseline_prices
        WHERE product_vector IS NOT NULL
          AND confidence >= %s
          AND (product_vector <=> %s::vector) <= %s
    """
    params: list[object] = [
        literal,
        min_confidence,
        literal,
        VECTOR_MAX_DISTANCE,
    ]
    sql, params = append_city_filter(sql, params, city, column="city_label")
    sql += " ORDER BY distance ASC LIMIT %s"
    params.append(VECTOR_SEARCH_LIMIT)

    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()
    return [row_to_baseline(row) for row in rows]


def append_city_filter(
    sql: str,
    params: list[object],
    city: str | None,
    column: str,
) -> tuple[str, list[object]]:
    """Append optional city_label filter (NULL = city-wide)."""
    if city is None or city.strip() == "":
        return sql, params
    sql += f" AND ({column} IS NULL OR lower({column}) = lower(%s))"
    params.append(city.strip())
    return sql, params


def row_to_product_offer(row: dict) -> ProductOffer:
    """Map a promotions join row to a ProductOffer model."""
    from bg_brochure.ranking.brands import resolve_store_identity

    valid_until = row.get("valid_until")
    valid_date = valid_until.date() if valid_until is not None else None
    source = str(row.get("source") or SOURCE_UNKNOWN)
    specific = row.get("specific_store_id")
    store_id, store_brand = resolve_store_identity(
        specific_store_id=str(specific) if specific else None,
        joined_brand=(
            str(row["joined_brand"])
            if row.get("joined_brand")
            else (str(row["store_brand"]) if row.get("store_brand") else None)
        ),
        source=source,
        seller_name=str(row["seller_name"]) if row.get("seller_name") else None,
    )
    return ProductOffer(
        product_name=str(row["product_name"]),
        store_id=store_id,
        store_brand=store_brand,
        price_bgn=float(row["price_bgn"]),
        unit_metric=str(row["unit_metric"]),
        source=source,
        confidence=float(row.get("confidence") or 0.0),
        valid_until=valid_date,
    )


def row_to_baseline(row: dict) -> BaselinePrice:
    """Map a baseline_prices row to a BaselinePrice model."""
    last_seen_raw = row.get("last_seen_price")
    last_seen = float(last_seen_raw) if last_seen_raw is not None else None
    return BaselinePrice(
        product_name=str(row["product_name"]),
        price_bgn=float(row["price_bgn"]),
        unit_metric=str(row["unit_metric"]),
        source=str(row.get("source") or SOURCE_UNKNOWN),
        confidence=float(row.get("confidence") or 0.0),
        last_seen_price=last_seen,
    )


def source_priority(source: str | None) -> int:
    """Trust tier for a price source — lower wins dedup ties.

    kolkostruva.bg (official government feed) is treated as the primary
    source: for the same store/product it always wins over scraped or
    demo/inbox data, regardless of which happens to be cheaper. Chains
    kolkostruva doesn't cover (e.g. T-Market, Zora) have no competing
    kolkostruva row, so they still fall back to whatever else is available.
    """
    low = (source or "").casefold()
    for prefix, tier in SOURCE_PRIORITY_PREFIXES:
        if low.startswith(prefix):
            return tier
    return SOURCE_PRIORITY_OTHER


def dedupe_baselines(baselines: list[BaselinePrice]) -> list[BaselinePrice]:
    """Keep the most-trusted baseline per normalized product name.

    Within the same trust tier, keep the first one seen (stable order).
    """
    best: dict[str, BaselinePrice] = {}
    for baseline in baselines:
        key = normalize_product_name(baseline.product_name)
        existing = best.get(key)
        if existing is None or source_priority(baseline.source) < source_priority(
            existing.source
        ):
            best[key] = baseline
    return list(best.values())


def dedupe_offers(offers: list[ProductOffer]) -> list[ProductOffer]:
    """Dedupe offers by store_id + product name.

    Picks the most-trusted source first (kolkostruva over scraped/demo data),
    and the cheapest price as the tiebreaker within the same trust tier.
    """
    best: dict[tuple[str, str], ProductOffer] = {}
    for offer in offers:
        key = (offer.store_id, normalize_product_name(offer.product_name))
        existing = best.get(key)
        if existing is None:
            best[key] = offer
            continue
        offer_tier = source_priority(offer.source)
        existing_tier = source_priority(existing.source)
        if offer_tier < existing_tier:
            best[key] = offer
        elif offer_tier == existing_tier and offer.price_bgn < existing.price_bgn:
            best[key] = offer
    return list(best.values())
