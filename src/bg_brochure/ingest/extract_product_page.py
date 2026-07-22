"""Extract Product offers from broshura.bg HTML via schema.org JSON-LD."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bg_brochure.constants import (
    BROSHURA_GROCERY_SELLER_MARKERS,
    BROSHURA_RETAIL_SELLER_MARKERS,
    CURRENCY_BGN,
    CURRENCY_EUR,
    INGEST_CONFIDENCE_BGN_REGEX,
    INGEST_CONFIDENCE_EUR_CONVERTED,
    INGEST_CONFIDENCE_JSONLD,
    INGEST_CONFIDENCE_NO_EXPIRY,
    INGEST_DEFAULT_UNIT_METRIC,
    INGEST_DEFAULT_VALID_DAYS_WHEN_MISSING,
    INGEST_EXPIRED_GRACE_HOURS,
    INGEST_SOURCE_BROSHURA,
)
from bg_brochure.ingest.models import IngestOfferDraft
from bg_brochure.ingest.normalize import (
    eur_to_internal_bgn,
    parse_bgn_from_text,
    parse_list_price_bgn_from_text,
    parse_unit_metric_from_name,
    parse_valid_until,
)

_JSONLD_SCRIPT_PATTERN = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)
_SOFIA_TZ = ZoneInfo("Europe/Sofia")


def extract_jsonld_blocks(html: str) -> list[Any]:
    """Parse all application/ld+json script bodies from HTML."""
    blocks: list[Any] = []
    for match in _JSONLD_SCRIPT_PATTERN.finditer(html):
        raw = match.group(1).strip()
        if not raw:
            continue
        try:
            blocks.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    return blocks


def find_product_objects(blocks: list[Any]) -> list[dict[str, Any]]:
    """Collect dicts with @type Product from JSON-LD trees."""
    products: list[dict[str, Any]] = []
    for block in blocks:
        collect_products(block, products)
    return products


def collect_products(node: Any, out: list[dict[str, Any]]) -> None:
    """Recursively collect Product objects from JSON-LD structures."""
    if isinstance(node, dict):
        type_value = node.get("@type")
        types = type_value if isinstance(type_value, list) else [type_value]
        if "Product" in types:
            out.append(node)
        for value in node.values():
            collect_products(value, out)
    elif isinstance(node, list):
        for item in node:
            collect_products(item, out)


def normalize_offers_node(offers: Any) -> dict[str, Any] | None:
    """Normalize schema.org offers (dict or non-empty list) to one offer dict."""
    if isinstance(offers, dict):
        return offers
    if isinstance(offers, list):
        for item in offers:
            if isinstance(item, dict):
                return item
    return None


def extract_offer_from_product(
    product: dict[str, Any],
    html: str,
    product_id: str,
    source: str = INGEST_SOURCE_BROSHURA,
    *,
    default_valid_days: int = INGEST_DEFAULT_VALID_DAYS_WHEN_MISSING,
) -> IngestOfferDraft | None:
    """Build an IngestOfferDraft from one schema.org Product dict."""
    name = product.get("name")
    if not name or not str(name).strip():
        return None
    offers = normalize_offers_node(product.get("offers"))
    if offers is None:
        return None

    price_bgn, confidence = resolve_price_bgn(offers, html)
    if price_bgn is None or price_bgn <= 0:
        return None

    valid_until = parse_valid_until(offers.get("priceValidUntil"))
    if valid_until is None:
        # Many live cards omit expiry; assume a short promo window (lower confidence)
        valid_until = datetime.now(_SOFIA_TZ) + timedelta(days=default_valid_days)
        confidence = min(confidence, INGEST_CONFIDENCE_NO_EXPIRY)

    seller = offers.get("seller") if isinstance(offers.get("seller"), dict) else {}
    seller_name = seller.get("name")
    unit_metric = parse_unit_metric_from_name(str(name)) or INGEST_DEFAULT_UNIT_METRIC
    external_id = f"broshura:p:{product_id}"
    product_url = offers.get("url")
    if not product_url:
        product_url = f"https://www.broshura.bg/p/{product_id}"

    list_price_bgn = parse_list_price_bgn_from_text(html)
    # Ignore list price if it is not higher than the promo (noise / parse error)
    if list_price_bgn is not None and list_price_bgn <= price_bgn:
        list_price_bgn = None

    return IngestOfferDraft(
        external_id=external_id,
        product_name=str(name).strip(),
        price_bgn=price_bgn,
        unit_metric=unit_metric,
        valid_until=valid_until,
        source=source,
        confidence=confidence,
        seller_name=str(seller_name).strip() if seller_name else None,
        city_label=None,
        product_url=str(product_url) if product_url else None,
        list_price_bgn=list_price_bgn,
    )


def resolve_price_bgn(
    offers: dict[str, Any],
    html: str,
) -> tuple[float | None, float]:
    """Resolve internal BGN amount for ranking (settlement unit).

    Order: dual €/лв or standalone лв in HTML → JSON-LD BGN → JSON-LD EUR×rate.
    """
    bgn_from_text = parse_bgn_from_text(html)
    if bgn_from_text is not None:
        return bgn_from_text, INGEST_CONFIDENCE_BGN_REGEX

    raw_price = offers.get("price")
    if raw_price is None:
        return None, 0.0
    try:
        price_value = float(raw_price)
    except (TypeError, ValueError):
        return None, 0.0
    if price_value <= 0:
        return None, 0.0

    currency = str(offers.get("priceCurrency") or CURRENCY_BGN).upper()
    if currency in {CURRENCY_BGN, "LV", "ЛВ"}:
        return price_value, INGEST_CONFIDENCE_JSONLD
    if currency == CURRENCY_EUR:
        return eur_to_internal_bgn(price_value), INGEST_CONFIDENCE_EUR_CONVERTED
    return price_value, INGEST_CONFIDENCE_JSONLD


def extract_drafts_from_product_html(
    html: str,
    product_id: str,
    *,
    default_valid_days: int = INGEST_DEFAULT_VALID_DAYS_WHEN_MISSING,
) -> list[IngestOfferDraft]:
    """Extract all usable product drafts from one product page HTML."""
    blocks = extract_jsonld_blocks(html)
    products = find_product_objects(blocks)
    drafts: list[IngestOfferDraft] = []
    for product in products:
        draft = extract_offer_from_product(
            product,
            html,
            product_id,
            default_valid_days=default_valid_days,
        )
        if draft is not None:
            drafts.append(draft)
    return drafts


def is_expired(
    draft: IngestOfferDraft,
    now: datetime | None = None,
    *,
    grace_hours: int = 0,
) -> bool:
    """True when valid_until is before now (optionally with grace hours)."""
    current = now if now is not None else datetime.now(_SOFIA_TZ)
    valid_until = draft.valid_until
    if valid_until.tzinfo is None:
        valid_until = valid_until.replace(tzinfo=_SOFIA_TZ)
    if current.tzinfo is None:
        current = current.replace(tzinfo=_SOFIA_TZ)
    if grace_hours > 0:
        # Treat as live if still within grace after printed expiry
        cutoff = valid_until + timedelta(hours=grace_hours)
        return cutoff < current
    return valid_until < current


def is_known_retail_seller(
    seller_name: str | None,
    markers: tuple[str, ...] = BROSHURA_RETAIL_SELLER_MARKERS,
) -> bool:
    """True when seller matches a known retail chain (food, tech, DIY, …)."""
    if not seller_name:
        return False
    low = seller_name.casefold()
    for marker in markers:
        token = marker.casefold().strip()
        if not token:
            continue
        if token in low:
            return True
    return False


def is_grocery_seller(
    seller_name: str | None,
    markers: tuple[str, ...] = BROSHURA_GROCERY_SELLER_MARKERS,
) -> bool:
    """True when seller looks like a food / supermarket chain.

    For multi-domain deals prefer ``is_known_retail_seller``. This helper
    stays for --grocery-only / food-only ingest modes.
    """
    if not is_known_retail_seller(seller_name, markers=markers):
        return False
    # Prefer category map when available
    try:
        from bg_brochure.geo.availability import brand_category
        from bg_brochure.ranking.brands import canonicalize_brand

        brand = canonicalize_brand(seller_name)
        category = brand_category(brand)
        if category is not None:
            return category == "food"
    except Exception:
        pass
    return True


def is_electronics_seller(seller_name: str | None) -> bool:
    """True for Technopolis, Zora, Technomarket, Maxxmart, TeMax, …"""
    from bg_brochure.constants import BROSHURA_ELECTRONICS_SELLER_MARKERS

    if is_known_retail_seller(
        seller_name, markers=BROSHURA_ELECTRONICS_SELLER_MARKERS
    ):
        return True
    try:
        from bg_brochure.geo.availability import brand_category
        from bg_brochure.ranking.brands import canonicalize_brand

        brand = canonicalize_brand(seller_name)
        category = brand_category(brand)
        if category == "electronics":
            return True
    except Exception:
        pass
    return False


def default_grace_hours() -> int:
    """Configured flyer-rollover grace hours."""
    return INGEST_EXPIRED_GRACE_HOURS
