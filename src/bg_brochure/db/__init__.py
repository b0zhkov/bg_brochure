"""Postgres catalog access: schema, seed, search, geo, garbage collection."""

from bg_brochure.db.connection import connect, connection_context
from bg_brochure.db.gc import count_active_promotions, delete_expired_promotions
from bg_brochure.db.nearby import find_nearby_stores, find_nearest_store_for_brand
from bg_brochure.db.schema import apply_schema
from bg_brochure.db.search import search_catalog_for_list
from bg_brochure.db.seed import seed_sample_catalog
from bg_brochure.db.stores import upsert_store_locations

__all__ = [
    "apply_schema",
    "connect",
    "connection_context",
    "count_active_promotions",
    "delete_expired_promotions",
    "find_nearby_stores",
    "find_nearest_store_for_brand",
    "search_catalog_for_list",
    "seed_sample_catalog",
    "upsert_store_locations",
]
