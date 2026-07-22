"""Build Google Maps links for store directions / search."""

from __future__ import annotations

from urllib.parse import quote_plus

from bg_brochure.constants import (
    GOOGLE_MAPS_DIR_URL_TEMPLATE,
    GOOGLE_MAPS_SEARCH_URL_TEMPLATE,
)


def google_maps_directions_url(latitude: float, longitude: float) -> str:
    """Return a Google Maps directions URL to a lat/lon destination."""
    return GOOGLE_MAPS_DIR_URL_TEMPLATE.format(lat=latitude, lon=longitude)


def google_maps_search_url(brand: str, city: str | None = None) -> str:
    """Search URL for a chain (+ city) when we lack a trusted pin."""
    parts = [part.strip() for part in (brand, city or "") if part and str(part).strip()]
    query = " ".join(parts) if parts else "supermarket"
    return GOOGLE_MAPS_SEARCH_URL_TEMPLATE.format(query=quote_plus(query))


def is_demo_store_id(store_id: str | None) -> bool:
    """True for fixture/demo store pins (not Overpass/OSM branches)."""
    if not store_id:
        return False
    low = store_id.casefold()
    return low.startswith("demo-") or low.startswith("seed:") or "-demo-" in low


def maps_url_for_store(
    *,
    store_id: str | None,
    brand: str,
    city: str | None,
    latitude: float | None,
    longitude: float | None,
    stored_url: str | None = None,
) -> str:
    """Prefer precise pin for real stores; search URL for demo/approx pins."""
    if is_demo_store_id(store_id):
        return google_maps_search_url(brand, city)
    if stored_url and "google.com/maps" in stored_url and "destination=" in stored_url:
        # Keep real directions URLs; rewrite demo-looking search later if needed
        if is_demo_store_id(store_id):
            return google_maps_search_url(brand, city)
        return str(stored_url)
    if latitude is not None and longitude is not None and not is_demo_store_id(store_id):
        return google_maps_directions_url(latitude, longitude)
    return google_maps_search_url(brand, city)
