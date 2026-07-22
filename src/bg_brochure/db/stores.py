"""UPSERT grocery stores with PostGIS geography."""

from __future__ import annotations

from dataclasses import dataclass

from psycopg import Connection

from bg_brochure.constants import WGS84_SRID
from bg_brochure.geo.models import StoreLocation


@dataclass(frozen=True, slots=True)
class StoreUpsertResult:
    """Counts from a store geography seed run."""

    upserted: int


def upsert_store_location(connection: Connection, store: StoreLocation) -> None:
    """Insert or update one store row including geography point."""
    sql = """
        INSERT INTO stores (
            id,
            brand,
            city,
            google_maps_url,
            osm_id,
            latitude,
            longitude,
            location
        )
        VALUES (
            %s, %s, %s, %s, %s, %s, %s,
            ST_SetSRID(ST_MakePoint(%s, %s), %s)::geography
        )
        ON CONFLICT (id) DO UPDATE SET
            brand = EXCLUDED.brand,
            city = EXCLUDED.city,
            google_maps_url = EXCLUDED.google_maps_url,
            osm_id = EXCLUDED.osm_id,
            latitude = EXCLUDED.latitude,
            longitude = EXCLUDED.longitude,
            location = EXCLUDED.location
    """
    with connection.cursor() as cursor:
        cursor.execute(
            sql,
            (
                store.id,
                store.brand,
                store.city,
                store.google_maps_url,
                store.osm_id,
                store.latitude,
                store.longitude,
                store.longitude,
                store.latitude,
                WGS84_SRID,
            ),
        )


def upsert_store_locations(
    connection: Connection,
    stores: list[StoreLocation],
) -> StoreUpsertResult:
    """UPSERT many store locations; does not delete promotions."""
    for store in stores:
        upsert_store_location(connection, store)
    connection.commit()
    return StoreUpsertResult(upserted=len(stores))
