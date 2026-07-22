"""Same-product identity: model numbers, brand + size, normalized titles.

Used so tech ranking compares the *same* SKU across stores when the shopper
names a model, and so baselines align to the chosen offer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from bg_brochure.ingest.price_sanity import detect_tv_inches
from bg_brochure.models.offers import ProductOffer
from bg_brochure.ranking.units import normalize_product_name

# Alphanumeric model codes (UE43DU7172, 43UR78006LK, IdeaPad mixed forms)
_MODEL_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9/\-]{2,}\d[A-Za-z0-9/\-]*", re.UNICODE)
_MODEL_TOKEN_ALT = re.compile(r"\d{2,}[A-Za-z][A-Za-z0-9/\-]{2,}", re.UNICODE)
_NOT_MODEL = re.compile(
    r"^(\d+x\d+|\d+(cm|mm|inch|hz|w|v|mah|gb|tb)?|\d+/\d+)$",
    re.IGNORECASE,
)

_PRODUCT_BRANDS: tuple[str, ...] = (
    "samsung",
    "lg",
    "sony",
    "philips",
    "hisense",
    "tcl",
    "xiaomi",
    "apple",
    "iphone",
    "ipad",
    "lenovo",
    "hp",
    "dell",
    "asus",
    "acer",
    "msi",
    "huawei",
    "honor",
    "bosch",
    "siemens",
    "whirlpool",
    "electrolux",
    "beko",
    "gorenje",
    "crown",
    "nokia",
    "motorola",
    "playstation",
    "xbox",
    "nintendo",
)


@dataclass(frozen=True, slots=True)
class ProductIdentity:
    """Coarse identity fingerprint for a catalog title."""

    models: frozenset[str]
    brand: str | None
    inches: int | None
    normalized: str

    @property
    def has_strong_key(self) -> bool:
        return bool(self.models) or (
            self.brand is not None and self.inches is not None
        )


def extract_model_tokens(product_name: str) -> set[str]:
    """Model-ish tokens that mix letters and digits."""
    tokens: set[str] = set()
    text = product_name or ""
    for pattern in (_MODEL_TOKEN, _MODEL_TOKEN_ALT):
        for match in pattern.finditer(text):
            token = match.group(0).casefold().strip("/-")
            if len(token) < 4:
                continue
            if _NOT_MODEL.match(token):
                continue
            if not re.search(r"[a-z]", token) or not re.search(r"\d", token):
                continue
            tokens.add(token)
            # Also short form without trailing region codes (UXXH, XXH)
            stripped = re.sub(r"(uxxh|xxh|uah)$", "", token)
            if stripped != token and len(stripped) >= 6:
                tokens.add(stripped)
    return tokens


def extract_product_brand(product_name: str) -> str | None:
    """First known manufacturer brand found in the title."""
    low = normalize_product_name(product_name)
    for brand in _PRODUCT_BRANDS:
        if re.search(rf"\b{re.escape(brand)}\b", low):
            return brand
    return None


def identity_of(product_name: str) -> ProductIdentity:
    """Build identity fingerprint for a product title."""
    return ProductIdentity(
        models=frozenset(extract_model_tokens(product_name)),
        brand=extract_product_brand(product_name),
        inches=detect_tv_inches(product_name),
        normalized=normalize_product_name(product_name),
    )


def products_same_identity(name_a: str, name_b: str) -> bool:
    """True when two titles likely refer to the same retail SKU/model."""
    a = identity_of(name_a)
    b = identity_of(name_b)
    if not a.normalized or not b.normalized:
        return False
    if a.normalized == b.normalized:
        return True
    # Shared model number is strong evidence
    if a.models and b.models and a.models.intersection(b.models):
        return True
    # Brand + screen size for TVs when both have inches
    if (
        a.brand
        and b.brand
        and a.brand == b.brand
        and a.inches is not None
        and b.inches is not None
        and a.inches == b.inches
    ):
        # Require extra token overlap so different 43" Samsungs do not collapse
        a_tokens = set(a.normalized.split())
        b_tokens = set(b.normalized.split())
        # Drop generic words
        stop = {
            "телевизор",
            "tv",
            "smart",
            "led",
            "uhd",
            "4k",
            "qled",
            "oled",
            "inch",
            "лаптоп",
            "laptop",
            "notebook",
            a.brand,
            str(a.inches),
            f'{a.inches}"',
        }
        a_sig = a_tokens - stop
        b_sig = b_tokens - stop
        if a_sig and b_sig and a_sig.intersection(b_sig):
            return True
    # Long containment (packaging suffix differences)
    if len(a.normalized) >= 16 and len(b.normalized) >= 16:
        if a.normalized in b.normalized or b.normalized in a.normalized:
            return True
    return False


def query_has_identity_constraint(query: str) -> bool:
    """True when the shopper named a model (or brand+size) precisely enough."""
    ident = identity_of(query)
    if ident.models:
        return True
    # «samsung 43» / «samsung телевизор 43»
    if ident.brand and ident.inches is not None:
        return True
    return False


def offer_matches_query_identity(product_name: str, query: str) -> bool:
    """When query is model-specific, require identity match; else True."""
    if not query_has_identity_constraint(query):
        return True
    q = identity_of(query)
    p = identity_of(product_name)
    if q.models:
        # Offer must share a model token, or contain the model string
        if q.models.intersection(p.models):
            return True
        low = p.normalized
        return any(model in low for model in q.models)
    if q.brand and q.inches is not None:
        return p.brand == q.brand and p.inches == q.inches
    return True


def filter_offers_by_query_identity(
    offers: list[ProductOffer],
    query: str,
) -> list[ProductOffer]:
    """Keep offers that match the shopper's model/brand+size constraint."""
    if not query_has_identity_constraint(query):
        return offers
    filtered = [
        offer
        for offer in offers
        if offer_matches_query_identity(offer.product_name, query)
    ]
    return filtered if filtered else offers  # never empty-out if nothing matches model


def cohort_same_as_offer(
    offers: list[ProductOffer],
    reference: ProductOffer,
) -> list[ProductOffer]:
    """Peers that share identity with a chosen offer (cross-store same SKU)."""
    return [
        offer
        for offer in offers
        if products_same_identity(offer.product_name, reference.product_name)
    ]
