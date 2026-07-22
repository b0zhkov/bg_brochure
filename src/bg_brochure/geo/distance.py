"""Travel-time estimates from geodesic distances."""

from __future__ import annotations

from bg_brochure.constants import (
    AVERAGE_URBAN_SPEED_M_PER_MIN,
    DISTANCE_DECIMAL_PLACES,
    ETA_DECIMAL_PLACES,
    METERS_PER_KILOMETER,
    ZERO_QUANTITY,
)


def eta_minutes_from_meters(distance_m: float) -> float:
    """Estimate minutes of urban travel for a distance in meters."""
    if distance_m < ZERO_QUANTITY:
        raise ValueError(f"distance_m must be non-negative, got {distance_m}")
    if AVERAGE_URBAN_SPEED_M_PER_MIN <= ZERO_QUANTITY:
        raise ValueError("AVERAGE_URBAN_SPEED_M_PER_MIN must be positive")
    raw_eta = distance_m / AVERAGE_URBAN_SPEED_M_PER_MIN
    return round(raw_eta, ETA_DECIMAL_PLACES)


def round_distance_m(distance_m: float) -> float:
    """Round meters for stable agent-facing JSON."""
    return round(distance_m, DISTANCE_DECIMAL_PLACES)


def kilometers_to_meters(radius_km: float) -> float:
    """Convert kilometers to meters."""
    return radius_km * METERS_PER_KILOMETER
