"""Parse unit metrics and convert grocery quantities into base units."""

from __future__ import annotations

import re

from bg_brochure.constants import (
    BASE_UNIT_GRAM,
    BASE_UNIT_MILLILITRE,
    BASE_UNIT_PIECE,
    COUNT_UNIT_TOKENS,
    DEFAULT_OFFER_AMOUNT,
    EMPTY_STRING,
    GRAMS_PER_KILOGRAM,
    MASS_UNIT_TOKENS,
    MILLILITRES_PER_LITRE,
    PREFERRED_UNIT_PACKAGE,
    UNIT_TOKEN_ALIASES,
    UNIT_TOKEN_GRAM,
    UNIT_TOKEN_KILOGRAM,
    UNIT_TOKEN_LITRE,
    UNIT_TOKEN_MILLILITRE,
    UNIT_TOKEN_PACK,
    UNIT_TOKEN_PIECE,
    VOLUME_UNIT_TOKENS,
    ZERO_QUANTITY,
)
from bg_brochure.errors import (
    IncompatibleUnitError,
    InvalidUnitMetricError,
    UnknownUnitError,
)
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.models.units import ParsedUnit, UnitPrice

# Captures: optional amount, then unit word(s). Examples: "1.5 kg", "500ml", "pack of 6"
_AMOUNT_UNIT_PATTERN = re.compile(
    r"^\s*(?P<amount>\d+(?:[.,]\d+)?)\s*(?P<unit>[a-zA-Zа-яА-ЯёЁ.]+)\s*$",
    re.UNICODE,
)
_PACK_OF_PATTERN = re.compile(
    r"^\s*pack(?:age)?s?\s+of\s+(?P<count>\d+)\s*$",
    re.IGNORECASE,
)
_UNIT_ONLY_PATTERN = re.compile(
    r"^\s*(?P<unit>[a-zA-Zа-яА-ЯёЁ.]+)\s*$",
    re.UNICODE,
)


def normalize_product_name(name: str) -> str:
    """Collapse whitespace and casefold a product name for exact matching."""
    collapsed = " ".join(name.split())
    return collapsed.casefold()


# When query is a bare staple, reject titles that only mention it as an ingredient
# or a different product (e.g. «сирене от краве мляко» for query «мляко»).
_QUERY_FALSE_POSITIVE_MARKERS: dict[str, tuple[str, ...]] = {
    "мляко": (
        # Stems (not full words) — retail data abbreviates freely
        # ("Кис.мляко", "КИС МЛЯКО", "Кашк.кр.мляко"), so a full-word
        # marker like "кисело" or "кашкавал" misses the abbreviated forms.
        "кис",  # кисело/кис./КИС — yogurt, not fresh milk
        "кашк",  # кашкавал/кашк. — cheese, not milk
        "сирене",
        "снежанка",
        "извара",
        "масло",
        "сметана",
        "йогурт",
        "yogurt",
        "cheese",
        "на прах",  # powdered milk — different product/unit dimension
        "сапун",  # milk-scented soap, not milk
        "шампоан",
        "лосион",
        "гел за душ",
        "бисквит",  # milk/coffee-flavored biscuits, not milk
    ),
    "яйца": ("яйчен", "майонез", "паста"),
    "ориз": ("оризов", "оризови"),
    "хляб": ("галета", "крутон"),
    "кафе": (
        "кафеавтомат",
        "кафемашина",
        "кафе апарат",
        "coffee machine",
        "coffeemaker",
        "coffee maker",
        "espresso machine",
    ),
}


def product_name_matches_query(product_name: str, query: str) -> bool:
    """True when catalog title equals or contains the shopper query.

    Enables «телевизор» → «Телевизор Crown 43…» without requiring full-string equality.
    Bare staple queries (e.g. «мляко») skip false friends (cheese, yogurt, …).
    """
    product = normalize_product_name(product_name)
    needle = normalize_product_name(query)
    if not product or not needle:
        return False
    if product == needle:
        return True

    # Multi-word query: all significant tokens must appear
    tokens = [tok for tok in needle.split() if len(tok) >= 3]
    if len(tokens) >= 2:
        return all(tok in product for tok in tokens)

    if needle not in product:
        return False

    # Single-token query: reject known false positives
    for marker in _QUERY_FALSE_POSITIVE_MARKERS.get(needle, ()):
        if marker in product and marker not in needle:
            return False
    return True


def shorten_product_display_name(name: str, max_len: int = 72) -> str:
    """Keep brand/model readable; cut at comma or max length for Telegram."""
    text = " ".join(name.split())
    if not text:
        return text
    # Prefer first segment before a long comma-list of specs
    if "," in text:
        head = text.split(",", 1)[0].strip()
        if 8 <= len(head) <= max_len:
            return head
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


def canonicalize_unit_token(raw_token: str) -> str:
    """Map a free-text unit token to a canonical internal token."""
    stripped = raw_token.strip().casefold().rstrip(".")
    if stripped in UNIT_TOKEN_ALIASES:
        return UNIT_TOKEN_ALIASES[stripped]
    raise UnknownUnitError(f"Unsupported unit token: {raw_token!r}")


def to_base_amount(amount: float, unit_token: str) -> tuple[float, str]:
    """Convert an amount into its canonical base unit.

    Returns:
        (base_amount, base_unit) where base_unit is one of g, ml, pcs.
    """
    canonical_token = canonicalize_unit_token(unit_token)

    if canonical_token == UNIT_TOKEN_GRAM:
        return amount, BASE_UNIT_GRAM
    if canonical_token == UNIT_TOKEN_KILOGRAM:
        return amount * GRAMS_PER_KILOGRAM, BASE_UNIT_GRAM
    if canonical_token == UNIT_TOKEN_MILLILITRE:
        return amount, BASE_UNIT_MILLILITRE
    if canonical_token == UNIT_TOKEN_LITRE:
        return amount * MILLILITRES_PER_LITRE, BASE_UNIT_MILLILITRE
    if canonical_token in COUNT_UNIT_TOKENS:
        return amount, BASE_UNIT_PIECE

    raise UnknownUnitError(f"No base conversion for unit token: {unit_token!r}")


def parse_unit_metric(unit_metric: str) -> ParsedUnit:
    """Parse a free-text unit metric such as \"1.5 kg\" or \"pack of 6\"."""
    stripped_metric = unit_metric.strip()
    if stripped_metric == EMPTY_STRING:
        raise InvalidUnitMetricError("unit_metric must not be empty")

    pack_match = _PACK_OF_PATTERN.match(stripped_metric)
    if pack_match is not None:
        pack_count = float(pack_match.group("count"))
        base_amount, base_unit = to_base_amount(pack_count, UNIT_TOKEN_PIECE)
        return ParsedUnit(
            amount=pack_count,
            unit_token=UNIT_TOKEN_PIECE,
            base_amount=base_amount,
            base_unit=base_unit,
        )

    amount_unit_match = _AMOUNT_UNIT_PATTERN.match(stripped_metric)
    if amount_unit_match is not None:
        raw_amount = amount_unit_match.group("amount").replace(",", ".")
        amount_value = float(raw_amount)
        unit_token = canonicalize_unit_token(amount_unit_match.group("unit"))
        if unit_token == UNIT_TOKEN_PACK:
            unit_token = UNIT_TOKEN_PIECE
        base_amount, base_unit = to_base_amount(amount_value, unit_token)
        return ParsedUnit(
            amount=amount_value,
            unit_token=unit_token,
            base_amount=base_amount,
            base_unit=base_unit,
        )

    unit_only_match = _UNIT_ONLY_PATTERN.match(stripped_metric)
    if unit_only_match is not None:
        unit_token = canonicalize_unit_token(unit_only_match.group("unit"))
        if unit_token == UNIT_TOKEN_PACK:
            unit_token = UNIT_TOKEN_PIECE
        base_amount, base_unit = to_base_amount(DEFAULT_OFFER_AMOUNT, unit_token)
        return ParsedUnit(
            amount=DEFAULT_OFFER_AMOUNT,
            unit_token=unit_token,
            base_amount=base_amount,
            base_unit=base_unit,
        )

    raise InvalidUnitMetricError(f"Cannot parse unit_metric: {unit_metric!r}")


def unit_price_bgn(price_bgn: float, unit_metric: str) -> UnitPrice:
    """Compute BGN per base unit for a package priced as a whole."""
    parsed_unit = parse_unit_metric(unit_metric)
    if parsed_unit.base_amount <= ZERO_QUANTITY:
        raise InvalidUnitMetricError(
            f"unit_metric base amount must be positive: {unit_metric!r}"
        )
    price_per_base = price_bgn / parsed_unit.base_amount
    return UnitPrice(
        price_per_base_unit_bgn=price_per_base,
        base_unit=parsed_unit.base_unit,
        package_base_amount=parsed_unit.base_amount,
    )


def _preferred_unit_is_package(preferred_unit: str | None) -> bool:
    """True only for explicit pack intent (not bare None)."""
    if preferred_unit is None:
        return False
    try:
        canonical = canonicalize_unit_token(preferred_unit)
    except UnknownUnitError:
        return False
    return canonical == UNIT_TOKEN_PACK or preferred_unit.casefold() == PREFERRED_UNIT_PACKAGE


def _base_units_compatible(left_base: str, right_base: str) -> bool:
    return left_base == right_base


def line_quantity_in_base(item: ShoppingItem, offer_unit: ParsedUnit) -> float:
    """How much base quantity the shopper needs, relative to an offer package.

    Rules (natural-language safe):
    - preferred_unit is \"pack\": quantity = number of packages.
    - preferred_unit is l/kg/pcs/…: convert quantity into base units.
    - preferred_unit is None (e.g. \"10 яйца\", \"2 мляко\"):
        * count offers (pcs / pack of N): quantity = pieces (10 яйца → 10 pcs,
          not 10 packs of 10).
        * mass/volume offers: quantity = number of packages (2 × 1 l milk).
    """
    if item.quantity < ZERO_QUANTITY:
        raise IncompatibleUnitError(
            f"Shopping quantity must be non-negative, got {item.quantity}"
        )

    if _preferred_unit_is_package(item.preferred_unit):
        return item.quantity * offer_unit.base_amount

    if item.preferred_unit is None:
        # Count products sold as multi-packs: free-text qty is piece count.
        if offer_unit.base_unit == BASE_UNIT_PIECE:
            return item.quantity
        # Mass/volume without unit: treat as N packages of the listed size.
        return item.quantity * offer_unit.base_amount

    preferred_token = canonicalize_unit_token(item.preferred_unit)
    preferred_base_amount, preferred_base_unit = to_base_amount(
        item.quantity, preferred_token
    )
    if not _base_units_compatible(preferred_base_unit, offer_unit.base_unit):
        raise IncompatibleUnitError(
            f"Cannot convert preferred unit {item.preferred_unit!r} "
            f"({preferred_base_unit}) to offer base unit {offer_unit.base_unit!r}"
        )
    return preferred_base_amount


def base_dimension_for_token(unit_token: str) -> str:
    """Return the base unit label for a unit token (g, ml, or pcs)."""
    canonical = canonicalize_unit_token(unit_token)
    if canonical in MASS_UNIT_TOKENS:
        return BASE_UNIT_GRAM
    if canonical in VOLUME_UNIT_TOKENS:
        return BASE_UNIT_MILLILITRE
    if canonical in COUNT_UNIT_TOKENS:
        return BASE_UNIT_PIECE
    raise UnknownUnitError(f"Unsupported unit token: {unit_token!r}")
