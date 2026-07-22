"""Chain × city availability (which brands operate where).

Primary source: data/fixtures/chain_city_availability.csv
(long form: brand,city,category).

Can also load the operator wide matrix
data/fixtures/stores_by_city_broshura_bg.csv (Store + Yes/No per city).
"""

from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

from bg_brochure.config import PROJECT_ROOT
from bg_brochure.constants import (
    CHAIN_CITY_AVAILABILITY_RELATIVE_PATH,
    STORES_BY_CITY_WIDE_RELATIVE_PATH,
    SUPPORTED_CITIES,
)
from bg_brochure.models.offers import ProductOffer
from bg_brochure.ranking.brands import canonicalize_brand, is_unknown_brand

# city name aliases → canonical SUPPORTED_CITIES label
_CITY_ALIASES: dict[str, str] = {
    "sofia": "Sofia",
    "софия": "Sofia",
    "plovdiv": "Plovdiv",
    "пловдив": "Plovdiv",
    "varna": "Varna",
    "варна": "Varna",
    "burgas": "Burgas",
    "бургас": "Burgas",
    "bourgas": "Burgas",
}

# Wide-matrix store names → (canonical brand, category)
_WIDE_NAME_MAP: dict[str, tuple[str, str]] = {
    "fantastico": ("Fantastico", "food"),
    "lidl": ("Lidl", "food"),
    "kaufland": ("Kaufland", "food"),
    "billa": ("Billa", "food"),
    "t market": ("T-Market", "food"),
    "t-market": ("T-Market", "food"),
    "technopolis": ("Technopolis", "electronics"),
    "zora": ("Zora", "electronics"),
    "praktiker": ("Praktiker", "diy"),
    "praktis": ("Praktis", "diy"),
    "masterhaus": ("Masterhaus", "diy"),
    "jysk": ("JYSK", "home"),
    "lili drogerie": ("Lili Drogerie", "drogerie"),
    "technomarket": ("Technomarket", "electronics"),
    "maxxmart": ("Maxxmart", "electronics"),
    "gstroy": ("GStroy", "diy"),
    "boro teracol": ("BORO Teracol", "diy"),
    "rila": ("Rila", "diy"),
    "stop4eto": ("Stop4eto", "food"),
    "intermarket": ("InterMarket", "food"),
    "tedi": ("TEDi", "variety"),
    "cba bolero": ("CBA", "food"),
    "cba": ("CBA", "food"),
    "inhouse": ("InHouse", "home"),
    "temax": ("TeMax", "electronics"),
    "ikea": ("IKEA", "home"),
    "aiko": ("Aiko", "home"),
    "como": ("COMO", "home"),
    "benu": ("BENU", "pharmacy"),
    "hit max": ("HIT", "food"),
    "hit": ("HIT", "food"),
    "office 1": ("Office 1", "office"),
    "decathlon": ("Decathlon", "sport"),
    "zhanet grand market": ("Zhanet", "food"),
    "supermarketi slanchevi lachi": ("Slanchevi Lachi", "food"),
}

_YES = frozenset({"yes", "y", "1", "true"})


def availability_csv_path() -> Path:
    """Path to the long-form chain×city availability CSV."""
    return PROJECT_ROOT / CHAIN_CITY_AVAILABILITY_RELATIVE_PATH


def wide_matrix_csv_path() -> Path:
    """Path to the operator wide Yes/No matrix (optional master)."""
    return PROJECT_ROOT / STORES_BY_CITY_WIDE_RELATIVE_PATH


def normalize_city_name(city: str | None) -> str | None:
    """Map free-text city to a supported label, or None if unknown."""
    if city is None:
        return None
    text = str(city).strip()
    if not text:
        return None
    low = text.casefold()
    if low in _CITY_ALIASES:
        return _CITY_ALIASES[low]
    for supported in SUPPORTED_CITIES:
        if supported.casefold() == low:
            return supported
    return text


@lru_cache(maxsize=1)
def load_availability_records(
    path: str | None = None,
) -> tuple[tuple[str, str, str], ...]:
    """Load (brand, city, category) records from long CSV (or rebuild from wide).

    Returns a tuple for hashability/caching.
    """
    csv_path = Path(path) if path else availability_csv_path()
    records: list[tuple[str, str, str]] = []

    if csv_path.is_file():
        with csv_path.open(encoding="utf-8", newline="") as handle:
            lines = [
                line
                for line in handle
                if line.strip() and not line.lstrip().startswith("#")
            ]
        reader = csv.DictReader(lines)
        for row in reader:
            brand_raw = (row.get("brand") or "").strip()
            city_raw = (row.get("city") or "").strip()
            if not brand_raw or not city_raw:
                continue
            brand = canonicalize_brand(brand_raw) or brand_raw
            city = normalize_city_name(city_raw) or city_raw
            category = (row.get("category") or "other").strip().casefold() or "other"
            records.append((brand, city, category))

    # If long file empty, fall back to wide matrix
    if not records:
        records = list(_records_from_wide_matrix())

    return tuple(records)


def _records_from_wide_matrix() -> list[tuple[str, str, str]]:
    """Parse stores_by_city_broshura_bg.csv wide Yes/No matrix."""
    path = wide_matrix_csv_path()
    if not path.is_file():
        return []
    records: list[tuple[str, str, str]] = []
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        city_cols = [
            col
            for col in (reader.fieldnames or [])
            if col and col.casefold() not in {"store", "notes"}
        ]
        for row in reader:
            store = (row.get("Store") or row.get("store") or "").strip()
            if not store:
                continue
            key = store.casefold()
            mapped = _WIDE_NAME_MAP.get(key)
            if mapped is None and ("slanchevi" in key or "слънчеви" in key):
                mapped = ("Slanchevi Lachi", "food")
            if mapped is None:
                brand = store
                category = "other"
            else:
                brand, category = mapped
            brand = canonicalize_brand(brand) or brand
            for col in city_cols:
                val = (row.get(col) or "").strip().casefold()
                if val not in _YES:
                    continue
                city = normalize_city_name(col) or col
                records.append((brand, city, category))
    return records


def load_chain_city_availability(
    path: str | None = None,
) -> frozenset[tuple[str, str]]:
    """Load set of (canonical_brand, canonical_city) pairs that are available."""
    return frozenset(
        (brand, city) for brand, city, _category in load_availability_records(path)
    )


def clear_availability_cache() -> None:
    """Drop cached CSV (tests / after file edit in long-running process)."""
    load_availability_records.cache_clear()


def brands_available_in_city(
    city: str | None,
    *,
    categories: frozenset[str] | None = None,
) -> frozenset[str] | None:
    """Brands allowed in city, optionally restricted by category set.

    Returns None when city is missing (no geo filter).
    """
    canonical = normalize_city_name(city)
    if not canonical:
        return None
    brands: set[str] = set()
    for brand, city_name, category in load_availability_records():
        if city_name != canonical:
            continue
        if categories is not None and category not in categories:
            continue
        brands.add(brand)
    return frozenset(brands)


def brand_available_in_city(brand: str | None, city: str | None) -> bool:
    """True if brand may be recommended for city (or city unknown → allow)."""
    allowed = brands_available_in_city(city)
    if allowed is None:
        return True
    if not brand or is_unknown_brand(brand):
        return False
    canonical = canonicalize_brand(brand) or brand
    return canonical in allowed


def brand_category(brand: str | None) -> str | None:
    """Return a category for brand if present in availability data."""
    if not brand:
        return None
    canonical = canonicalize_brand(brand) or brand
    for rec_brand, _city, category in load_availability_records():
        if rec_brand == canonical:
            return category
    return None


def filter_offers_for_city(
    offers: list[ProductOffer],
    city: str | None,
    *,
    categories: frozenset[str] | None = None,
) -> list[ProductOffer]:
    """Drop offers whose chain does not operate in the shopper's city."""
    allowed = brands_available_in_city(city, categories=categories)
    if allowed is None:
        if categories is None:
            return list(offers)
        # No city: still optionally restrict by category
        filtered: list[ProductOffer] = []
        for offer in offers:
            brand = canonicalize_brand(offer.store_brand) or offer.store_brand
            cat = brand_category(brand)
            if cat is not None and cat in categories:
                filtered.append(offer)
            elif cat is None:
                # unknown brand category — keep when not city-filtering
                filtered.append(offer)
        return filtered

    filtered = []
    for offer in offers:
        brand = canonicalize_brand(offer.store_brand) or offer.store_brand
        if brand in allowed:
            filtered.append(offer)
    return filtered


def filter_store_rows_for_availability(
    stores: list[dict],
) -> list[dict]:
    """Keep store pin rows that match brand×city availability CSV."""
    pairs = load_chain_city_availability()
    if not pairs:
        return list(stores)
    kept: list[dict] = []
    for row in stores:
        brand = canonicalize_brand(str(row.get("brand") or "")) or str(
            row.get("brand") or ""
        )
        city = normalize_city_name(str(row.get("city") or "")) or str(
            row.get("city") or ""
        )
        if (brand, city) in pairs:
            kept.append(row)
    return kept


def all_known_brands() -> frozenset[str]:
    """Every brand that appears in the availability matrix."""
    return frozenset(brand for brand, _city, _cat in load_availability_records())
