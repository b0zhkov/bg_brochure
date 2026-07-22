"""Store geography models."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class StoreLocation:
    """A grocery store branch with coordinates."""

    id: str
    brand: str
    city: str
    latitude: float
    longitude: float
    google_maps_url: str
    osm_id: int | None = None


@dataclass(frozen=True, slots=True)
class NearbyStore:
    """Store row with distance from a user origin."""

    id: str
    brand: str
    city: str
    latitude: float
    longitude: float
    google_maps_url: str
    distance_m: float
    eta_minutes: float
    osm_id: int | None = None
