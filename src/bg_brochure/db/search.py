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
from bg_brochure.logging_util import configure_logging
from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.ranking.units import (
    normalize_product_name,
    product_name_matches_query,
)

logger = configure_logging("bg_brochure.db.search")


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
    """Find active promotions and baselines for each list item (hybrid).

    Batches the exact/substring lookups across the whole list into a small,
    constant number of round trips (instead of up to 4 queries *per item*),
    since this runs on every Telegram message. The (rare, opt-in) vector
    fallback stays per-item — it only fires for items still unmatched after
    the batched exact+substring pass, exactly as before.
    """
    if use_vector is None:
        use_vector = default_use_vector()
    active_as_of = utc_now()
    all_offers: list[ProductOffer] = []
    all_baselines: list[BaselinePrice] = []
    unmatched_names: list[str] = []

    from bg_brochure.ingest.price_sanity import (
        detect_product_category,
        is_electronics_category,
    )
    from bg_brochure.ranking.offer_quality import filter_rankable_offers
    from bg_brochure.ranking.product_identity import filter_offers_by_query_identity

    rankable_items: list[ShoppingItem] = []
    for item in shopping_list:
        # Electronics has no legitimate price source (kolkostruva's mandate
        # is grocery/drugstore only, by law — see docs/tech_stores.md) and
        # was previously shown as a lower-confidence secondary category.
        # Product decision: don't show it at all, to keep every reply
        # backed by real data and avoid inventing/guessing tech prices.
        if is_electronics_category(detect_product_category(item.name)):
            unmatched_names.append(item.name)
            continue
        rankable_items.append(item)

    if not rankable_items:
        return CatalogSearchResult(
            offers=dedupe_offers(all_offers),
            baselines=dedupe_baselines(all_baselines),
            unmatched_names=unmatched_names,
            active_as_of=active_as_of,
        )

    keys_by_item = {id(item): normalize_product_name(item.name) for item in rankable_items}
    all_keys = list(keys_by_item.values())

    offer_exact = fetch_active_offers_exact_batch(
        connection=connection,
        normalized_names=all_keys,
        city=city,
        min_confidence=min_confidence,
        active_as_of=active_as_of,
    )
    offer_sub = fetch_active_offers_substring_batch(
        connection=connection,
        needles=all_keys,
        city=city,
        min_confidence=min_confidence,
        active_as_of=active_as_of,
    )
    baseline_exact = fetch_baselines_exact_batch(
        connection=connection,
        normalized_names=all_keys,
        city=city,
        min_confidence=min_confidence,
    )
    baseline_sub = fetch_baselines_substring_batch(
        connection=connection,
        needles=all_keys,
        city=city,
        min_confidence=min_confidence,
    )

    # Same rule as the old fetch_baselines_hybrid: an item with no city-scoped
    # baseline match falls back to city-wide (NULL city_label) — batched here
    # for just the items that actually need it, not the whole list again.
    wide_needed: set[str] = set()
    if city:
        for key in all_keys:
            merged = dedupe_baselines(baseline_exact.get(key, []) + baseline_sub.get(key, []))
            if not merged:
                wide_needed.add(key)
    baseline_exact_wide: dict[str, list[BaselinePrice]] = {}
    baseline_sub_wide: dict[str, list[BaselinePrice]] = {}
    if wide_needed:
        baseline_exact_wide = fetch_baselines_exact_batch(
            connection=connection,
            normalized_names=list(wide_needed),
            city=None,
            min_confidence=min_confidence,
        )
        baseline_sub_wide = fetch_baselines_substring_batch(
            connection=connection,
            needles=list(wide_needed),
            city=None,
            min_confidence=min_confidence,
        )

    for item in rankable_items:
        key = keys_by_item[id(item)]

        merged_offers = dedupe_offers(offer_exact.get(key, []) + offer_sub.get(key, []))
        if not merged_offers and use_vector:
            merged_offers = fetch_active_offers_by_vector(
                connection=connection,
                product_name=item.name,
                city=city,
                min_confidence=min_confidence,
                active_as_of=active_as_of,
            )
        raw_offers = filter_credible_offers(merged_offers)
        # Drop SQL substring false friends early (кисело for «мляко», cheese, …)
        # and enforce model/SKU identity when the query is specific.
        item_offers = [
            offer
            for offer in raw_offers
            if product_name_matches_query(offer.product_name, item.name)
        ]
        item_offers = filter_rankable_offers(item_offers)
        item_offers = filter_offers_by_query_identity(item_offers, item.name)

        merged_baselines = dedupe_baselines(
            baseline_exact.get(key, []) + baseline_sub.get(key, [])
        )
        if not merged_baselines and city:
            merged_baselines = dedupe_baselines(
                baseline_exact_wide.get(key, []) + baseline_sub_wide.get(key, [])
            )
        if not merged_baselines and use_vector:
            vector_hits = fetch_baselines_by_vector(
                connection=connection,
                product_name=item.name,
                city=city,
                min_confidence=min_confidence,
            )
            if not vector_hits and city:
                vector_hits = fetch_baselines_by_vector(
                    connection=connection,
                    product_name=item.name,
                    city=None,
                    min_confidence=min_confidence,
                )
            merged_baselines = vector_hits
        raw_baselines = filter_credible_baselines(merged_baselines)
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


def _like_escape(text: str) -> str:
    """Escape LIKE wildcards in user text (backslash is the default LIKE escape)."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def fetch_active_offers_exact_batch(
    connection: Connection,
    normalized_names: list[str],
    city: str | None,
    min_confidence: float,
    active_as_of: datetime,
) -> dict[str, list[ProductOffer]]:
    """Exact-name offer fetch for a whole shopping list in one round trip."""
    unique_names = sorted(set(normalized_names))
    if not unique_names:
        return {}
    sql = _OFFER_SELECT + """
        WHERE lower(trim(p.product_name)) = ANY(%s)
          AND p.valid_until >= %s
          AND p.confidence >= %s
    """
    params: list[object] = [unique_names, active_as_of, min_confidence]
    sql, params = append_city_filter(sql, params, city, column="p.city_label")

    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()

    by_name: dict[str, list[ProductOffer]] = {name: [] for name in unique_names}
    for row in rows:
        key = str(row["product_name"]).strip().casefold()
        if key in by_name:
            by_name[key].append(row_to_product_offer(row))
    return by_name


def fetch_active_offers_substring_batch(
    connection: Connection,
    needles: list[str],
    city: str | None,
    min_confidence: float,
    active_as_of: datetime,
    limit_per_needle: int = 80,
) -> dict[str, list[ProductOffer]]:
    """Substring offer fetch for a whole shopping list in one round trip.

    Example: needle «телевизор» matches «Телевизор Crown 43FB12AWF SMART TV…».
    Needles shorter than 3 chars are dropped (same floor as single-item search).
    """
    unique_needles = sorted({n.strip() for n in needles if len(n.strip()) >= 3})
    if not unique_needles:
        return {}
    patterns = [f"%{_like_escape(n)}%" for n in unique_needles]
    sql = _OFFER_SELECT + """
        WHERE lower(p.product_name) LIKE ANY(%s)
          AND p.valid_until >= %s
          AND p.confidence >= %s
    """
    params: list[object] = [patterns, active_as_of, min_confidence]
    sql, params = append_city_filter(sql, params, city, column="p.city_label")
    sql += " ORDER BY p.price_bgn ASC LIMIT %s"
    params.append(limit_per_needle * len(unique_needles))

    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()

    by_needle: dict[str, list[ProductOffer]] = {n: [] for n in unique_needles}
    for row in rows:
        name_low = str(row["product_name"]).casefold()
        offer = row_to_product_offer(row)
        for needle in unique_needles:
            if needle in name_low and len(by_needle[needle]) < limit_per_needle:
                by_needle[needle].append(offer)
    return by_needle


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
        logger.warning(
            "embed_texts failed for offer vector search; falling back to no vector matches",
            extra={"structured": {"product_name": product_name}},
            exc_info=True,
        )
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


_BASELINE_SELECT = """
        SELECT
            product_name,
            price_bgn,
            unit_metric,
            source,
            confidence,
            last_seen_price,
            seller_name
        FROM baseline_prices
"""


def fetch_baselines_exact_batch(
    connection: Connection,
    normalized_names: list[str],
    city: str | None,
    min_confidence: float,
) -> dict[str, list[BaselinePrice]]:
    """Exact-name baseline fetch for a whole shopping list in one round trip."""
    unique_names = sorted(set(normalized_names))
    if not unique_names:
        return {}
    sql = _BASELINE_SELECT + """
        WHERE lower(trim(product_name)) = ANY(%s)
          AND confidence >= %s
    """
    params: list[object] = [unique_names, min_confidence]
    sql, params = append_city_filter(sql, params, city, column="city_label")

    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()

    by_name: dict[str, list[BaselinePrice]] = {name: [] for name in unique_names}
    for row in rows:
        key = str(row["product_name"]).strip().casefold()
        if key in by_name:
            by_name[key].append(row_to_baseline(row))
    return by_name


def fetch_baselines_substring_batch(
    connection: Connection,
    needles: list[str],
    city: str | None,
    min_confidence: float,
    limit_per_needle: int = 300,
) -> dict[str, list[BaselinePrice]]:
    """Substring baseline fetch for a whole shopping list in one round trip.

    High per-needle limit: with kolkostruva's per-chain daily catalog, a
    common bare query («мляко») can have hundreds of rows across product
    variants (yogurt, fresh milk, …) and chains — a low limit ordered by
    price would skew heavily toward one variant, crowding out every chain's
    fresh-milk row before the caller's name-relevance filter even runs.
    Needles shorter than 3 chars are dropped (same floor as single-item search).
    """
    unique_needles = sorted({n.strip() for n in needles if len(n.strip()) >= 3})
    if not unique_needles:
        return {}
    patterns = [f"%{_like_escape(n)}%" for n in unique_needles]
    sql = _BASELINE_SELECT + """
        WHERE lower(product_name) LIKE ANY(%s)
          AND confidence >= %s
    """
    params: list[object] = [patterns, min_confidence]
    sql, params = append_city_filter(sql, params, city, column="city_label")
    sql += " ORDER BY price_bgn ASC LIMIT %s"
    params.append(limit_per_needle * len(unique_needles))

    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()

    by_needle: dict[str, list[BaselinePrice]] = {n: [] for n in unique_needles}
    for row in rows:
        name_low = str(row["product_name"]).casefold()
        baseline = row_to_baseline(row)
        for needle in unique_needles:
            if needle in name_low and len(by_needle[needle]) < limit_per_needle:
                by_needle[needle].append(baseline)
    return by_needle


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
        logger.warning(
            "embed_texts failed for baseline vector search; falling back to no vector matches",
            extra={"structured": {"product_name": product_name}},
            exc_info=True,
        )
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
            seller_name,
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
    seller = row.get("seller_name")
    return BaselinePrice(
        product_name=str(row["product_name"]),
        price_bgn=float(row["price_bgn"]),
        unit_metric=str(row["unit_metric"]),
        source=str(row.get("source") or SOURCE_UNKNOWN),
        confidence=float(row.get("confidence") or 0.0),
        last_seen_price=last_seen,
        seller_name=str(seller) if seller else None,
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
    """Keep the most-trusted baseline per (product name, chain).

    Keyed on seller_name too (not just name) — kolkostruva gives one
    baseline per chain, and collapsing them to a single row would lose
    exactly the per-store price data the ranking engine needs. Within the
    same trust tier, keep the first one seen (stable order).
    """
    best: dict[tuple[str, str], BaselinePrice] = {}
    for baseline in baselines:
        key = (
            normalize_product_name(baseline.product_name),
            (baseline.seller_name or "").casefold(),
        )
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
