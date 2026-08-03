"""Price credibility checks for food + tech (ingest + ranking filters).

Goals:
- Reject absurd package prices (e.g. 65″ QLED at ~250 BGN).
- Detect EUR amounts wrongly stored as BGN and convert when safe.
- Cap impossible promo depth vs list price on electronics.
- Keep grocery staples in realistic BGN ranges.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from bg_brochure.constants import (
    INGEST_CONFIDENCE_EUR_AS_BGN_FIXED,
    OFFICIAL_EUR_TO_BGN,
    PRICE_SANITY_BOUNDS_BGN,
    PRICE_SANITY_MAX_ELECTRONICS_DISCOUNT,
    PRICE_SANITY_TV_INCH_FLOOR,
    PRICE_SANITY_TV_MINI_LED_MIN_BGN,
    PRICE_SANITY_TV_OLED_MIN_BGN,
    PRICE_SANITY_TV_QLED_MIN_BGN,
)
from bg_brochure.ingest.normalize import eur_to_internal_bgn

if TYPE_CHECKING:
    from psycopg import Connection

    from bg_brochure.ingest.models import IngestOfferDraft
    from bg_brochure.models.offers import BaselinePrice, ProductOffer

# (category, markers) — first match wins; order matters (more specific first)
_CATEGORY_MARKERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("tv", ("телевизор", "televisor", " smart tv", "smarttv", "qled", "oled")),
    ("laptop", ("лаптоп", "laptop", "notebook", "macbook")),
    ("phone", ("смартфон", "smartphone", "iphone", "телефон", "galaxy s", "galaxy a")),
    ("tablet", ("таблет", "tablet", "ipad")),
    ("headphones", ("слушалки", "headphones", "earbuds", "airpods", "headset")),
    ("fridge", ("хладилник", "fridge", "refrigerator", "фризер", "freezer")),
    ("washer", ("пералня", "washing machine", "washer")),
    ("dishwasher", ("съдомиялна", "dishwasher")),
    ("ac", ("климатик", "air conditioner", "клима")),
    ("monitor", ("монитор", "monitor")),
    ("vacuum", ("прахосмукачка", "vacuum", "робот прах")),
    ("coffee_machine", ("кафемашина", "coffee machine", "espresso", "кафе апарат")),
    ("console", ("playstation", "xbox", "nintendo", "switch", "ps5", "ps4")),
    ("milk", ("мляко", "milk", "кисело мляко", "yogurt", "йогурт")),
    ("eggs", ("яйц", "egg")),
    ("bread", ("хляб", "bread", "питка")),
    ("cheese", ("сирене", "кашкавал", "cheese", "моцарела", "фета")),
    ("meat", ("кайма", "пиле", "свинско", "телешко", "салам", "наденица", "шунка")),
    ("oil", ("олио", "зехтин", "oil", "масло слънчог")),
    ("beverage", ("бира", "вода", "сок", "вино", "coca", "кола", "кафе ")),
    ("staple", ("ориз", "брашно", "захар", "паста", "спагети", "овес", "грис")),
)

_ELECTRONICS_CATEGORIES: frozenset[str] = frozenset(
    {
        "tv",
        "laptop",
        "phone",
        "tablet",
        "headphones",
        "fridge",
        "washer",
        "dishwasher",
        "ac",
        "monitor",
        "vacuum",
        "coffee_machine",
        "console",
        "appliance_other",
    }
)

_INCH_PATTERN = re.compile(
    r"(?:^|[^\d])(\d{2})\s*(?:inch|\"|''|in\b|\"|″)|"
    r"(\d{2,3})\s*см|"
    r"(\d{2})\s*(?:\"|''|″)",
    re.IGNORECASE,
)
_CM_PATTERN = re.compile(r"(\d{2,3})\s*см", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class PriceSanityResult:
    """Outcome of checking (and optionally fixing) one package price."""

    ok: bool
    price_bgn: float
    confidence: float
    category: str
    reason: str | None = None
    action: str = "accept"  # accept | convert_eur | demote | reject


def detect_product_category(product_name: str) -> str:
    """Coarse category from product title (Bulgarian / English markers)."""
    low = product_name.casefold()
    for category, markers in _CATEGORY_MARKERS:
        for marker in markers:
            if marker in low:
                return category
    # Generic appliance / tech leftovers
    for token in (
        "фурна",
        "котлон",
        "микровълн",
        "бойлер",
        "сешоар",
        "принтер",
        "ssd",
        "рутер",
        "клавиатура",
        "мишка",
    ):
        if token in low:
            return "appliance_other"
    return "unknown"


def is_electronics_category(category: str) -> bool:
    """True for tech / large appliance categories."""
    return category in _ELECTRONICS_CATEGORIES


def detect_tv_inches(product_name: str) -> int | None:
    """Best-effort diagonal in inches from title (inch token or cm÷2.54)."""
    low = product_name.casefold()
    # Prefer explicit inch markers
    for match in re.finditer(
        r"(\d{2})\s*(?:inch|\"|''|in\b|″)",
        low,
        flags=re.IGNORECASE,
    ):
        value = int(match.group(1))
        if 15 <= value <= 100:
            return value
    cm_match = _CM_PATTERN.search(product_name)
    if cm_match:
        cm = int(cm_match.group(1))
        if 40 <= cm <= 250:
            inches = int(round(cm / 2.54))
            if 15 <= inches <= 100:
                return inches
    # Bare "65" near TV model tokens (QE65, UE65, 65U, 65")
    bare = re.search(r"(?:qe|ue|le|oled|qled)?(\d{2})(?:u|c|q|a|g|\"|inch)?", low)
    if bare:
        value = int(bare.group(1))
        if 32 <= value <= 98:
            return value
    return None


def category_bounds_bgn(category: str, product_name: str) -> tuple[float, float]:
    """Return (min, max) package price in BGN for this title."""
    base_min, base_max = PRICE_SANITY_BOUNDS_BGN.get(
        category, PRICE_SANITY_BOUNDS_BGN["unknown"]
    )
    if category != "tv":
        return base_min, base_max

    low = product_name.casefold()
    floor = base_min
    if "oled" in low:
        floor = max(floor, PRICE_SANITY_TV_OLED_MIN_BGN)
    elif "mini led" in low or "miniled" in low:
        floor = max(floor, PRICE_SANITY_TV_MINI_LED_MIN_BGN)
    elif "qled" in low:
        floor = max(floor, PRICE_SANITY_TV_QLED_MIN_BGN)

    inches = detect_tv_inches(product_name)
    if inches is not None:
        for threshold_inch, inch_floor in PRICE_SANITY_TV_INCH_FLOOR:
            if inches >= threshold_inch:
                floor = max(floor, inch_floor)
                break
        # Premium panels scale with size
        if "oled" in low and inches >= 55:
            floor = max(floor, 1_800.0)
        elif "oled" in low and inches >= 48:
            floor = max(floor, 1_400.0)
        elif "qled" in low and inches >= 65:
            floor = max(floor, 900.0)
        elif "qled" in low and inches >= 55:
            floor = max(floor, 650.0)

    return floor, base_max


def evaluate_price_sanity(
    product_name: str,
    price_bgn: float,
    *,
    unit_metric: str = "1 pcs",
    list_price_bgn: float | None = None,
    confidence: float = 1.0,
    allow_eur_reinterpret: bool = True,
) -> PriceSanityResult:
    """Validate package price; optionally reinterpret EUR stored as BGN.

    ``unit_metric`` is reserved for future per-unit food checks; package bounds
    already cover typical grocery staples well enough.
    """
    _ = unit_metric  # reserved
    category = detect_product_category(product_name)
    min_bgn, max_bgn = category_bounds_bgn(category, product_name)
    price = float(price_bgn)
    conf = float(confidence)

    if price <= 0:
        return PriceSanityResult(
            ok=False,
            price_bgn=price,
            confidence=conf,
            category=category,
            reason="non_positive_price",
            action="reject",
        )

    # Impossible discount vs list (electronics only)
    if (
        is_electronics_category(category)
        and list_price_bgn is not None
        and list_price_bgn > 0
        and price < list_price_bgn * (1.0 - PRICE_SANITY_MAX_ELECTRONICS_DISCOUNT)
    ):
        return PriceSanityResult(
            ok=False,
            price_bgn=price,
            confidence=conf,
            category=category,
            reason="too_deep_discount_vs_list",
            action="reject",
        )

    if min_bgn <= price <= max_bgn:
        return PriceSanityResult(
            ok=True,
            price_bgn=price,
            confidence=conf,
            category=category,
            reason=None,
            action="accept",
        )

    # Too high — never auto-scale down
    if price > max_bgn:
        return PriceSanityResult(
            ok=False,
            price_bgn=price,
            confidence=conf,
            category=category,
            reason=f"above_max_{max_bgn:g}",
            action="reject",
        )

    # Too low: try EUR-as-BGN reinterpret for electronics
    if (
        allow_eur_reinterpret
        and is_electronics_category(category)
        and price < min_bgn
    ):
        converted = eur_to_internal_bgn(price)
        if min_bgn <= converted <= max_bgn:
            return PriceSanityResult(
                ok=True,
                price_bgn=converted,
                confidence=min(conf, INGEST_CONFIDENCE_EUR_AS_BGN_FIXED),
                category=category,
                reason="eur_as_bgn_reinterpreted",
                action="convert_eur",
            )

    return PriceSanityResult(
        ok=False,
        price_bgn=price,
        confidence=conf,
        category=category,
        reason=f"below_min_{min_bgn:g}",
        action="reject",
    )


def is_price_credible(
    product_name: str,
    price_bgn: float,
    *,
    unit_metric: str = "1 pcs",
    list_price_bgn: float | None = None,
) -> bool:
    """True when the package price is within category bounds (no rewrite)."""
    result = evaluate_price_sanity(
        product_name,
        price_bgn,
        unit_metric=unit_metric,
        list_price_bgn=list_price_bgn,
        allow_eur_reinterpret=False,
    )
    return result.ok


def apply_sanity_to_draft(draft: IngestOfferDraft) -> IngestOfferDraft | None:
    """Return a (possibly price-adjusted) draft, or None if rejected."""
    from dataclasses import replace

    result = evaluate_price_sanity(
        draft.product_name,
        draft.price_bgn,
        unit_metric=draft.unit_metric,
        list_price_bgn=draft.list_price_bgn,
        confidence=draft.confidence,
        allow_eur_reinterpret=True,
    )
    if not result.ok:
        return None
    if result.action == "accept" and result.price_bgn == draft.price_bgn:
        # Still demote list_price if it became nonsense after (no change)
        return draft
    list_price = draft.list_price_bgn
    if list_price is not None and list_price <= result.price_bgn:
        list_price = None
    return replace(
        draft,
        price_bgn=result.price_bgn,
        confidence=result.confidence,
        list_price_bgn=list_price,
    )


def filter_credible_offers(offers: list[ProductOffer]) -> list[ProductOffer]:
    """Drop ranking candidates with non-credible package prices."""
    kept: list[ProductOffer] = []
    for offer in offers:
        if is_price_credible(
            offer.product_name,
            offer.price_bgn,
            unit_metric=offer.unit_metric,
        ):
            kept.append(offer)
    return kept


def filter_credible_baselines(baselines: list[BaselinePrice]) -> list[BaselinePrice]:
    """Drop baselines with non-credible package prices."""
    kept: list[BaselinePrice] = []
    for baseline in baselines:
        if is_price_credible(
            baseline.product_name,
            baseline.price_bgn,
            unit_metric=baseline.unit_metric,
        ):
            kept.append(baseline)
    return kept


def quarantine_insane_promotions(
    connection: Connection,
    *,
    dry_run: bool = False,
    limit: int = 5_000,
) -> dict[str, int]:
    """Expire active promotions that fail price sanity (soft quarantine).

    Sets ``valid_until`` to now-1h so they leave the active catalog without a
    hard DELETE (keeps audit trail until GC). Also records the change in
    price_history (change_kind='quarantine_soft_expire') — distinct from a
    normal expiry — since the row will otherwise be hard-deleted by GC ~1h
    later with no record of *why* it left the active catalog.
    """
    as_of = datetime.now(timezone.utc)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, product_name, price_bgn, unit_metric, valid_until,
                   city_label, seller_name, specific_store_id, source, external_id
            FROM promotions
            WHERE valid_until >= %s
            ORDER BY id
            LIMIT %s
            """,
            (as_of, limit),
        )
        rows = cursor.fetchall()

    bad_rows = []
    for row in rows:
        name = str(row["product_name"])
        price = float(row["price_bgn"])
        unit = str(row.get("unit_metric") or "1 pcs")
        if not is_price_credible(name, price, unit_metric=unit):
            bad_rows.append(row)

    if dry_run or not bad_rows:
        return {"scanned": len(rows), "quarantined": len(bad_rows), "dry_run": int(dry_run)}

    bad_ids = [int(row["id"]) for row in bad_rows]
    expired_at = as_of - timedelta(hours=1)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE promotions
            SET valid_until = %s,
                confidence = LEAST(confidence, 0.1)
            WHERE id = ANY(%s)
            """,
            (expired_at, bad_ids),
        )
        updated = int(cursor.rowcount)
        for row in bad_rows:
            cursor.execute(
                """
                INSERT INTO price_history (
                    entity_type, entity_id, product_name, city_label,
                    seller_name, specific_store_id, source, external_id,
                    unit_metric, old_price_bgn, new_price_bgn,
                    old_valid_until, new_valid_until, change_kind
                )
                VALUES (
                    'promotion', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, 'quarantine_soft_expire'
                )
                """,
                (
                    row["id"],
                    row["product_name"],
                    row["city_label"],
                    row["seller_name"],
                    row["specific_store_id"],
                    row["source"],
                    row["external_id"],
                    row["unit_metric"],
                    row["price_bgn"],
                    row["price_bgn"],
                    row["valid_until"],
                    expired_at,
                ),
            )
    connection.commit()
    return {"scanned": len(rows), "quarantined": updated, "dry_run": 0}
