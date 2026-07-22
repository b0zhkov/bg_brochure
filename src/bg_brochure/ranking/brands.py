"""Resolve retail brand labels from store ids, sources, and sellers."""

from __future__ import annotations

import re

from bg_brochure.constants import KNOWN_RETAIL_BRANDS

# source / seller tokens → canonical brand (case-insensitive substring)
_SOURCE_BRAND_HINTS: tuple[tuple[str, str], ...] = (
    ("lidl", "Lidl"),
    ("kaufland", "Kaufland"),
    ("кауфланд", "Kaufland"),
    ("billa", "Billa"),
    ("билла", "Billa"),
    ("fantastico", "Fantastico"),
    ("фантастико", "Fantastico"),
    ("t-market", "T-Market"),
    ("tmarket", "T-Market"),
    ("т-маркет", "T-Market"),
    ("hit", "HIT"),
    ("хит", "HIT"),
    ("penny", "Penny"),
    ("metro", "Metro"),
    ("promarket", "ProMarket"),
    ("cba", "CBA"),
    ("technopolis", "Technopolis"),
    ("технополис", "Technopolis"),
    ("tehnopolis", "Technopolis"),
    ("zora", "Zora"),
    ("зора", "Zora"),
    ("praktiker", "Praktiker"),
    ("практикер", "Praktiker"),
    ("praktis", "Praktis"),
    ("masterhaus", "Masterhaus"),
    ("jysk", "JYSK"),
    ("technomarket", "Technomarket"),
    ("техномаркет", "Technomarket"),
    ("tehnomarket", "Technomarket"),
    ("techmart", "Techmart"),
    ("техмарт", "Techmart"),
    ("technomix", "Technomix"),
    ("техномикс", "Technomix"),
    ("maxxmart", "Maxxmart"),
    ("максамарт", "Maxxmart"),
    ("temax", "TeMax"),
    ("темакс", "TeMax"),
    ("interserviz", "Interserviz Uzunovi"),
    ("интерсервиз", "Interserviz Uzunovi"),
    ("uzunovi", "Interserviz Uzunovi"),
    ("узунови", "Interserviz Uzunovi"),
    ("ikea", "IKEA"),
    ("икеа", "IKEA"),
    ("como", "COMO"),
    ("aiko", "Aiko"),
    ("inhouse", "InHouse"),
    ("jysk", "JYSK"),
    ("tedi", "TEDi"),
    ("decathlon", "Decathlon"),
    ("office 1", "Office 1"),
    ("office1", "Office 1"),
    ("benu", "BENU"),
    ("lili", "Lili Drogerie"),
    ("stop4eto", "Stop4eto"),
    ("intermarket", "InterMarket"),
    ("zhanet", "Zhanet"),
    ("slanchevi", "Slanchevi Lachi"),
    ("gstroy", "GStroy"),
    ("boro", "BORO Teracol"),
    ("rila", "Rila"),
    ("home", "Home"),
)

_UNKNOWN_BRANDS = frozenset(
    {
        "",
        "unknown",
        "city-wide",
        "city_wide",
        "n/a",
        "none",
        "null",
    }
)

# Canonical brand for city-wide synthetic store ids: brand:Lidl
BRAND_STORE_ID_PREFIX = "brand:"


def canonicalize_brand(raw: str | None) -> str | None:
    """Map free text to a known brand label, or title-case a plausible name."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text or text.casefold() in _UNKNOWN_BRANDS:
        return None
    low = text.casefold()
    for known in KNOWN_RETAIL_BRANDS:
        if known.casefold() == low:
            return known
    for hint, brand in _SOURCE_BRAND_HINTS:
        if hint in low:
            return brand
    # Single-token seller names
    if re.fullmatch(r"[\w\-]+", text, flags=re.UNICODE) and len(text) <= 32:
        return text[0].upper() + text[1:] if text else None
    return None


def infer_brand_from_source(source: str | None) -> str | None:
    """Infer chain from source strings like lidl_promo, broshura:kaufland."""
    if not source:
        return None
    low = source.casefold().replace("_", " ").replace(":", " ").replace("/", " ")
    for hint, brand in _SOURCE_BRAND_HINTS:
        if re.search(rf"\b{re.escape(hint)}\b", low):
            return brand
        if hint in low:
            return brand
    return None


def brand_store_id(brand: str) -> str:
    """Synthetic store id for city-wide offers of one chain."""
    return f"{BRAND_STORE_ID_PREFIX}{brand}"


def resolve_store_identity(
    *,
    specific_store_id: str | None,
    joined_brand: str | None,
    source: str | None,
    seller_name: str | None = None,
) -> tuple[str, str]:
    """Return (store_id, store_brand) for ranking baskets.

    Prefer a real store row when specific_store_id joins to a brand.
    Otherwise derive brand from seller_name or source and use brand-level
    synthetic ids so city-wide deals rank as Lidl/Technopolis/… not \"unknown\".
    """
    brand = canonicalize_brand(joined_brand)
    store_id = (specific_store_id or "").strip() or None

    if store_id and brand:
        return store_id, brand

    if store_id and not brand:
        brand = canonicalize_brand(store_id) or infer_brand_from_source(store_id)

    if not brand:
        brand = canonicalize_brand(seller_name) or infer_brand_from_source(source)

    if store_id and brand:
        return store_id, brand

    if brand:
        return brand_store_id(brand), brand

    return "city-wide:unknown", "Unknown chain"


def is_unknown_brand(brand: str | None) -> bool:
    """True when brand should be demoted in ranking display."""
    if brand is None:
        return True
    return brand.casefold() in _UNKNOWN_BRANDS or brand == "Unknown chain"


def collapse_offers_to_brand_stores(offers: list) -> list:
    """Rewrite offer store_id to brand-level ids so one basket per chain.

    Brochure deals are often chain-wide; ranking by branch id double-counts.
    Keep cheapest price per (brand, product).
    """
    from bg_brochure.models.offers import ProductOffer

    best: dict[tuple[str, str], ProductOffer] = {}
    for offer in offers:
        if not isinstance(offer, ProductOffer):
            continue
        brand = canonicalize_brand(offer.store_brand) or offer.store_brand
        if is_unknown_brand(brand):
            store_id = offer.store_id
            brand_label = "Unknown chain"
        else:
            store_id = brand_store_id(str(brand))
            brand_label = str(brand)
        key = (store_id, offer.product_name.casefold().strip())
        candidate = ProductOffer(
            product_name=offer.product_name,
            store_id=store_id,
            store_brand=brand_label,
            price_bgn=offer.price_bgn,
            unit_metric=offer.unit_metric,
            source=offer.source,
            confidence=offer.confidence,
        )
        existing = best.get(key)
        if existing is None or candidate.price_bgn < existing.price_bgn:
            best[key] = candidate
    return list(best.values())
