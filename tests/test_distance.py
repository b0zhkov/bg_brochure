"""Unit tests for travel ETA helpers."""

from __future__ import annotations

import pytest

from bg_brochure.constants import AVERAGE_URBAN_SPEED_M_PER_MIN
from bg_brochure.geo.distance import (
    eta_minutes_from_meters,
    kilometers_to_meters,
    round_distance_m,
)
from bg_brochure.geo.maps_url import google_maps_directions_url


def test_eta_minutes_from_meters_at_urban_speed() -> None:
    distance_m = AVERAGE_URBAN_SPEED_M_PER_MIN * 4
    assert eta_minutes_from_meters(distance_m) == pytest.approx(4.0)


def test_eta_rejects_negative_distance() -> None:
    with pytest.raises(ValueError):
        eta_minutes_from_meters(-1.0)


def test_kilometers_to_meters() -> None:
    assert kilometers_to_meters(5.0) == 5000.0


def test_round_distance_m() -> None:
    assert round_distance_m(123.456) == 123.5


def test_google_maps_directions_url() -> None:
    url = google_maps_directions_url(42.6977, 23.3219)
    assert "destination=42.6977,23.3219" in url
    assert url.startswith("https://www.google.com/maps/dir/")


def test_google_maps_search_and_demo_detection() -> None:
    from bg_brochure.geo.maps_url import (
        google_maps_search_url,
        is_demo_store_id,
        maps_url_for_store,
    )

    search = google_maps_search_url("Fantastico", "Plovdiv")
    assert "maps/search" in search
    assert "Fantastico" in search
    assert is_demo_store_id("demo-plovdiv-fantastico-1")
    assert not is_demo_store_id("osm:12345")
    demo_url = maps_url_for_store(
        store_id="demo-plovdiv-fantastico-1",
        brand="Fantastico",
        city="Plovdiv",
        latitude=42.14,
        longitude=24.742,
    )
    assert "maps/search" in demo_url
    real_url = maps_url_for_store(
        store_id="osm:999",
        brand="Lidl",
        city="Plovdiv",
        latitude=42.15,
        longitude=24.75,
    )
    assert "destination=42.15,24.75" in real_url
