"""PostGIS nearest-store queries."""

from __future__ import annotations

from psycopg import Connection

from bg_brochure.constants import (
    DEFAULT_NEARBY_LIMIT,
    DEFAULT_NEARBY_RADIUS_KM,
    WGS84_SRID,
)
from bg_brochure.geo.distance import (
    eta_minutes_from_meters,
    kilometers_to_meters,
    round_distance_m,
)
from bg_brochure.geo.maps_url import maps_url_for_store
from bg_brochure.geo.models import NearbyStore


def find_nearby_stores(
    connection: Connection,
    latitude: float,
    longitude: float,
    radius_km: float = DEFAULT_NEARBY_RADIUS_KM,
    brand: str | None = None,
    limit: int = DEFAULT_NEARBY_LIMIT,
) -> list[NearbyStore]:
    """Return stores within radius_km of origin, nearest first.

    Prefer real Overpass/OSM rows over demo-* fixture pins when both match.
    """
    radius_m = kilometers_to_meters(radius_km)
    sql = """
        SELECT
            id,
            brand,
            city,
            latitude,
            longitude,
            google_maps_url,
            osm_id,
            ST_Distance(
                location,
                ST_SetSRID(ST_MakePoint(%s, %s), %s)::geography
            ) AS distance_m
        FROM stores
        WHERE location IS NOT NULL
          AND ST_DWithin(
                location,
                ST_SetSRID(ST_MakePoint(%s, %s), %s)::geography,
                %s
          )
    """
    params: list[object] = [
        longitude,
        latitude,
        WGS84_SRID,
        longitude,
        latitude,
        WGS84_SRID,
        radius_m,
    ]
    if brand is not None and brand.strip() != "":
        sql += " AND lower(brand) = lower(%s)"
        params.append(brand.strip())
    # Real OSM/overpass pins first, then distance
    sql += """
        ORDER BY
          CASE
            WHEN id LIKE 'demo-%%' OR id LIKE 'seed:%%' OR id LIKE '%%-demo-%%'
            THEN 1 ELSE 0
          END ASC,
          distance_m ASC
        LIMIT %s
    """
    params.append(limit)

    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()
    return [row_to_nearby_store(row) for row in rows]


def find_nearest_store_for_brand(
    connection: Connection,
    brand: str,
    latitude: float,
    longitude: float,
    radius_km: float = DEFAULT_NEARBY_RADIUS_KM,
) -> NearbyStore | None:
    """Nearest store of a given brand within radius, or None."""
    matches = find_nearby_stores(
        connection=connection,
        latitude=latitude,
        longitude=longitude,
        radius_km=radius_km,
        brand=brand,
        limit=1,
    )
    if not matches:
        return None
    return matches[0]


def row_to_nearby_store(row: dict) -> NearbyStore:
    """Map a SQL row to NearbyStore."""
    store_id = str(row["id"])
    brand = str(row["brand"])
    city = str(row["city"])
    latitude = float(row["latitude"])
    longitude = float(row["longitude"])
    distance_m = round_distance_m(float(row["distance_m"]))
    maps_url = maps_url_for_store(
        store_id=store_id,
        brand=brand,
        city=city,
        latitude=latitude,
        longitude=longitude,
        stored_url=row.get("google_maps_url"),
    )
    osm_raw = row.get("osm_id")
    osm_id = int(osm_raw) if osm_raw is not None else None
    return NearbyStore(
        id=store_id,
        brand=brand,
        city=city,
        latitude=latitude,
        longitude=longitude,
        google_maps_url=str(maps_url),
        distance_m=distance_m,
        eta_minutes=eta_minutes_from_meters(distance_m),
        osm_id=osm_id,
    )
