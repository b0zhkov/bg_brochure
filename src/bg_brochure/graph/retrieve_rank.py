"""Nodes C/D/E: retrieve catalog, rank, optional split (pure Python)."""

from __future__ import annotations

from typing import Any

from bg_brochure.cli.io_models import ranking_result_to_dict
from bg_brochure.cli.split_cli import comparison_to_dict
from bg_brochure.constants import (
    DEFAULT_CURRENCY_CODE,
    DEFAULT_NEARBY_RADIUS_KM,
    DEFAULT_TOP_N,
)
from bg_brochure.db.connection import connection_context
from bg_brochure.db.nearby import find_nearest_store_for_brand
from bg_brochure.db.search import search_catalog_for_list
from bg_brochure.geo.availability import filter_offers_for_city
from bg_brochure.graph.state import ShoppingGraphState
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.ranking.basket import store_brand_for_id
from bg_brochure.ranking.rank import discover_store_ids, rank_stores
from bg_brochure.ranking.split import optimize_split_list


def dicts_to_shopping_items(raw_items: list[dict[str, Any]]) -> list[ShoppingItem]:
    """Convert state item dicts to ShoppingItem models."""
    items: list[ShoppingItem] = []
    for raw in raw_items:
        max_price = raw.get("max_price_bgn")
        min_inches = raw.get("min_inches")
        preferred_brand = raw.get("preferred_brand")
        items.append(
            ShoppingItem(
                name=str(raw["name"]),
                quantity=float(raw.get("quantity", 1)),
                preferred_unit=raw.get("preferred_unit"),
                max_price_bgn=float(max_price) if max_price is not None else None,
                min_inches=int(min_inches) if min_inches is not None else None,
                preferred_brand=str(preferred_brand) if preferred_brand else None,
            )
        )
    return items


def node_retrieve_and_rank(state: ShoppingGraphState) -> dict:
    """LangGraph node: hybrid search + single-store rank (+ optional split)."""
    errors = list(state.get("errors") or [])
    raw_list = state.get("shopping_list") or []
    if not raw_list:
        errors.append("Empty shopping list; cannot retrieve.")
        return {
            "errors": errors,
            "ranking": None,
            "split_result": None,
            "compare_result": None,
        }

    shopping_list = dicts_to_shopping_items(raw_list)
    city = state.get("city")
    lat = state.get("lat")
    lon = state.get("lon")
    radius_km = float(state.get("radius_km") or DEFAULT_NEARBY_RADIUS_KM)
    mode = state.get("mode") or "single"

    try:
        with connection_context() as connection:
            from bg_brochure.db.migrate import apply_all_migrations

            apply_all_migrations(connection)
            catalog = search_catalog_for_list(
                connection=connection,
                shopping_list=shopping_list,
                city=city,
            )
            # Drop chains that do not operate in the shopper's city
            city_offers = filter_offers_for_city(catalog.offers, city)
            compare_dict = None
            if mode == "compare":
                from bg_brochure.ranking.compare import (
                    compare_products,
                    compare_result_to_dict,
                )

                compare_dict = compare_result_to_dict(
                    compare_products(
                        shopping_list=shopping_list,
                        offers=city_offers,
                        baselines=catalog.baselines,
                    )
                )

            ranking = rank_stores(
                shopping_list=shopping_list,
                offers=city_offers,
                baselines=catalog.baselines,
                top_n=DEFAULT_TOP_N,
                currency_code=DEFAULT_CURRENCY_CODE,
            )
            ranking_dict = ranking_result_to_dict(ranking)
            ranking_dict["unmatched_names"] = list(catalog.unmatched_names)
            ranking_dict["source"] = "database"
            ranking_dict["city_filter"] = city

            if lat is not None and lon is not None:
                ranking_dict = attach_geo_to_ranking(
                    connection=connection,
                    ranking_dict=ranking_dict,
                    offers=city_offers,
                    latitude=lat,
                    longitude=lon,
                    radius_km=radius_km,
                )
            else:
                # No user pin: brand+city Maps search only (no fake meters)
                ranking_dict = attach_city_search_maps(
                    ranking_dict, city=city
                )

            split_dict = None
            if mode == "split":
                store_distance_m = None
                if lat is not None and lon is not None:
                    store_distance_m = build_distance_map(
                        connection,
                        city_offers,
                        lat,
                        lon,
                        radius_km,
                    )
                split = optimize_split_list(
                    shopping_list=shopping_list,
                    offers=city_offers,
                    baselines=catalog.baselines,
                    store_distance_m=store_distance_m,
                )
                split_dict = comparison_to_dict(split)

        return {
            "ranking": ranking_dict,
            "split_result": split_dict,
            "compare_result": compare_dict,
            "unmatched_names": list(catalog.unmatched_names),
            "errors": errors,
        }
    except Exception as error:
        errors.append(f"retrieve/rank failed: {error}")
        return {
            "ranking": None,
            "split_result": None,
            "compare_result": None,
            "errors": errors,
        }


def build_distance_map(
    connection: Any,
    offers: list,
    latitude: float,
    longitude: float,
    radius_km: float,
) -> dict[str, float]:
    """Map offer store_id → meters to nearest brand branch."""
    distances: dict[str, float] = {}
    for store_id in discover_store_ids(offers):
        brand = store_brand_for_id(store_id, offers)
        nearest = find_nearest_store_for_brand(
            connection=connection,
            brand=brand,
            latitude=latitude,
            longitude=longitude,
            radius_km=radius_km,
        )
        if nearest is not None:
            distances[store_id] = nearest.distance_m
    return distances


def attach_geo_to_ranking(
    connection: Any,
    ranking_dict: dict[str, Any],
    offers: list,
    latitude: float,
    longitude: float,
    radius_km: float,
) -> dict[str, Any]:
    """Annotate ranked baskets with nearest branch distance."""
    from bg_brochure.geo.maps_url import is_demo_store_id

    payload = dict(ranking_dict)
    payload["origin"] = {"lat": latitude, "lon": longitude}
    annotated: list[dict[str, Any]] = []
    for basket in payload.get("ranked_baskets") or []:
        basket_copy = dict(basket)
        brand = basket_copy.get("store_brand") or ""
        nearest = find_nearest_store_for_brand(
            connection=connection,
            brand=brand,
            latitude=latitude,
            longitude=longitude,
            radius_km=radius_km,
        )
        if nearest is None:
            basket_copy["distance_m"] = None
            basket_copy["eta_minutes"] = None
            basket_copy["google_maps_url"] = None
        else:
            basket_copy["distance_m"] = nearest.distance_m
            basket_copy["eta_minutes"] = nearest.eta_minutes
            basket_copy["google_maps_url"] = nearest.google_maps_url
            basket_copy["geo_is_demo"] = is_demo_store_id(nearest.id)
            # Misleading meters to a single city-center demo pin
            if is_demo_store_id(nearest.id):
                basket_copy["distance_m"] = None
                basket_copy["eta_minutes"] = None
        annotated.append(basket_copy)
    payload["ranked_baskets"] = annotated
    return payload


def attach_city_search_maps(
    ranking_dict: dict[str, Any],
    city: str | None,
) -> dict[str, Any]:
    """Add brand+city Google Maps search links when user has no lat/lon pin."""
    from bg_brochure.geo.maps_url import google_maps_search_url

    payload = dict(ranking_dict)
    annotated: list[dict[str, Any]] = []
    for basket in payload.get("ranked_baskets") or []:
        basket_copy = dict(basket)
        brand = str(basket_copy.get("store_brand") or "supermarket")
        if not basket_copy.get("google_maps_url"):
            basket_copy["google_maps_url"] = google_maps_search_url(brand, city)
        basket_copy["distance_m"] = None
        basket_copy["eta_minutes"] = None
        annotated.append(basket_copy)
    payload["ranked_baskets"] = annotated
    return payload
