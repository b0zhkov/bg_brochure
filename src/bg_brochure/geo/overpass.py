"""Fetch supermarket POIs from the Overpass API (store coords only, not deals)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from bg_brochure.constants import (
    DEFAULT_CITY_LABEL,
    KNOWN_GROCERY_BRANDS,
    OVERPASS_API_URL,
    OVERPASS_TIMEOUT_SECONDS,
    OVERPASS_USER_AGENT,
)
from bg_brochure.geo.maps_url import google_maps_directions_url
from bg_brochure.geo.models import StoreLocation


class OverpassError(RuntimeError):
    """Raised when Overpass cannot be queried or returns invalid data."""


def build_supermarket_query(south: float, west: float, north: float, east: float) -> str:
    """Build an Overpass QL query for shop=supermarket|hypermarket in a bbox."""
    bbox = f"{south},{west},{north},{east}"
    return (
        f"[out:json][timeout:{OVERPASS_TIMEOUT_SECONDS}];\n"
        f"(\n"
        f'  node["shop"="supermarket"]({bbox});\n'
        f'  way["shop"="supermarket"]({bbox});\n'
        f'  node["shop"="hypermarket"]({bbox});\n'
        f'  way["shop"="hypermarket"]({bbox});\n'
        f");\n"
        f"out center tags;\n"
    )


def fetch_overpass_elements(
    south: float,
    west: float,
    north: float,
    east: float,
) -> list[dict[str, Any]]:
    """POST a bbox query to Overpass and return raw elements."""
    query = build_supermarket_query(south, west, north, east)
    body = query.encode("utf-8")
    request = urllib.request.Request(
        OVERPASS_API_URL,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": OVERPASS_USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=OVERPASS_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise OverpassError(f"Overpass HTTP {error.code}: {error.reason}") from error
    except urllib.error.URLError as error:
        raise OverpassError(f"Overpass network error: {error.reason}") from error
    except json.JSONDecodeError as error:
        raise OverpassError("Overpass returned non-JSON body") from error

    elements = payload.get("elements")
    if not isinstance(elements, list):
        raise OverpassError("Overpass JSON missing elements list")
    return elements


def parse_store_locations(
    elements: list[dict[str, Any]],
    default_city: str = DEFAULT_CITY_LABEL,
    brand_allowlist: tuple[str, ...] = KNOWN_GROCERY_BRANDS,
) -> list[StoreLocation]:
    """Convert Overpass elements into StoreLocation rows (allowlisted brands)."""
    stores: list[StoreLocation] = []
    for element in elements:
        store = element_to_store_location(
            element=element,
            default_city=default_city,
            brand_allowlist=brand_allowlist,
        )
        if store is not None:
            stores.append(store)
    return stores


def element_to_store_location(
    element: dict[str, Any],
    default_city: str,
    brand_allowlist: tuple[str, ...],
) -> StoreLocation | None:
    """Parse one Overpass element; return None if unusable or brand filtered."""
    element_type = str(element.get("type", ""))
    osm_id_raw = element.get("id")
    if osm_id_raw is None:
        return None
    osm_id = int(osm_id_raw)
    latitude, longitude = extract_coordinates(element)
    if latitude is None or longitude is None:
        return None

    tags = element.get("tags") or {}
    if not isinstance(tags, dict):
        return None
    brand = resolve_brand(tags, brand_allowlist)
    if brand is None:
        return None
    city = str(tags.get("addr:city") or default_city)
    store_id = f"osm-{element_type}-{osm_id}"
    maps_url = google_maps_directions_url(latitude, longitude)
    return StoreLocation(
        id=store_id,
        brand=brand,
        city=city,
        latitude=latitude,
        longitude=longitude,
        google_maps_url=maps_url,
        osm_id=osm_id,
    )


def extract_coordinates(element: dict[str, Any]) -> tuple[float | None, float | None]:
    """Read lat/lon from a node or way center."""
    if "lat" in element and "lon" in element:
        return float(element["lat"]), float(element["lon"])
    center = element.get("center")
    if isinstance(center, dict) and "lat" in center and "lon" in center:
        return float(center["lat"]), float(center["lon"])
    return None, None


def resolve_brand(tags: dict[str, Any], brand_allowlist: tuple[str, ...]) -> str | None:
    """Pick a canonical brand if tags match the allowlist (case-insensitive)."""
    candidates = [
        tags.get("brand"),
        tags.get("name"),
        tags.get("operator"),
    ]
    allowlist_lower = {name.casefold(): name for name in brand_allowlist}
    for candidate in candidates:
        if candidate is None:
            continue
        text = str(candidate).strip()
        if text.casefold() in allowlist_lower:
            return allowlist_lower[text.casefold()]
        for key, canonical in allowlist_lower.items():
            if key in text.casefold():
                return canonical
    return None


def load_store_locations_from_json_document(
    document: dict[str, Any] | list[Any],
    default_city: str = DEFAULT_CITY_LABEL,
) -> list[StoreLocation]:
    """Load store locations from a local JSON fixture (offline seed/tests)."""
    if isinstance(document, list):
        raw_stores = document
    else:
        raw_stores = document.get("stores", [])
    stores: list[StoreLocation] = []
    for raw in raw_stores:
        if not isinstance(raw, dict):
            continue
        latitude = float(raw["latitude"])
        longitude = float(raw["longitude"])
        maps_url = str(
            raw.get("google_maps_url")
            or google_maps_directions_url(latitude, longitude)
        )
        osm_raw = raw.get("osm_id")
        osm_id = int(osm_raw) if osm_raw is not None else None
        stores.append(
            StoreLocation(
                id=str(raw["id"]),
                brand=str(raw["brand"]),
                city=str(raw.get("city") or default_city),
                latitude=latitude,
                longitude=longitude,
                google_maps_url=maps_url,
                osm_id=osm_id,
            )
        )
    return stores
