"""Side-by-side compare of 2–3 products across the catalog."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.ingest.price_sanity import is_price_credible
from bg_brochure.ranking.pricing import (
    offer_matches_item_filters,
    select_baseline_for_item,
    select_best_offer_for_item,
)
from bg_brochure.ranking.product_identity import (
    extract_model_tokens,
    extract_product_brand,
)
from bg_brochure.ranking.units import product_name_matches_query, unit_price_bgn


@dataclass
class StorePriceRow:
    store_id: str
    store_brand: str
    product_name: str
    price_bgn: float
    baseline_bgn: float | None = None
    source: str | None = None


@dataclass
class ProductCompareColumn:
    query: str
    best_store: str | None
    best_price_bgn: float | None
    best_product_name: str | None
    store_prices: list[StorePriceRow] = field(default_factory=list)
    unmatched: bool = False


@dataclass
class CompareResult:
    columns: list[ProductCompareColumn]
    cheapest_query: str | None
    cheapest_store: str | None
    cheapest_price_bgn: float | None
    summary: str


def collect_store_prices_for_item(
    item: ShoppingItem,
    offers: list[ProductOffer],
    baselines: list[BaselinePrice],
    *,
    top_n: int = 5,
) -> ProductCompareColumn:
    """Best price per store for one product query, plus overall best."""
    # Group by store
    by_store: dict[str, list[ProductOffer]] = {}
    for offer in offers:
        if not product_name_matches_query(offer.product_name, item.name):
            continue
        if not is_price_credible(
            offer.product_name, offer.price_bgn, unit_metric=offer.unit_metric
        ):
            continue
        if not offer_matches_item_filters(item, offer):
            continue
        by_store.setdefault(offer.store_id, []).append(offer)

    rows: list[StorePriceRow] = []
    for store_id, store_offers in by_store.items():
        best = select_best_offer_for_item(item, store_offers)
        if best is None:
            continue
        baseline = select_baseline_for_item(
            item, baselines, preferred_product_name=best.product_name
        )
        rows.append(
            StorePriceRow(
                store_id=store_id,
                store_brand=best.store_brand or store_id,
                product_name=best.product_name,
                price_bgn=float(best.price_bgn),
                baseline_bgn=float(baseline.price_bgn) if baseline else None,
                source=best.source,
            )
        )
    rows.sort(key=lambda r: r.price_bgn)
    rows = rows[:top_n]

    if not rows:
        return ProductCompareColumn(
            query=item.name,
            best_store=None,
            best_price_bgn=None,
            best_product_name=None,
            unmatched=True,
        )
    winner = rows[0]
    return ProductCompareColumn(
        query=item.name,
        best_store=winner.store_brand,
        best_price_bgn=winner.price_bgn,
        best_product_name=winner.product_name,
        store_prices=rows,
        unmatched=False,
    )


def compare_products(
    shopping_list: list[ShoppingItem],
    offers: list[ProductOffer],
    baselines: list[BaselinePrice],
) -> CompareResult:
    """Build a multi-product comparison (2–3 items)."""
    columns = [
        collect_store_prices_for_item(item, offers, baselines)
        for item in shopping_list[:3]
    ]
    priced = [c for c in columns if not c.unmatched and c.best_price_bgn is not None]
    cheapest_query = None
    cheapest_store = None
    cheapest_price: float | None = None
    if priced:
        winner = min(priced, key=lambda c: float(c.best_price_bgn or 0))
        cheapest_query = winner.query
        cheapest_store = winner.best_store
        cheapest_price = winner.best_price_bgn

    if not priced:
        summary = "Не намерих сравними оферти за тези модели."
    elif len(priced) == 1:
        summary = (
            f"Само за «{priced[0].query}» има оферти "
            f"({priced[0].best_store})."
        )
    else:
        summary = (
            f"Най-изгоден от сравнените: «{cheapest_query}» в "
            f"{cheapest_store}."
        )

    return CompareResult(
        columns=columns,
        cheapest_query=cheapest_query,
        cheapest_store=cheapest_store,
        cheapest_price_bgn=cheapest_price,
        summary=summary,
    )


def compare_result_to_dict(result: CompareResult) -> dict[str, Any]:
    """JSON-serializable compare payload."""
    return {
        "summary": result.summary,
        "cheapest_query": result.cheapest_query,
        "cheapest_store": result.cheapest_store,
        "cheapest_price_bgn": result.cheapest_price_bgn,
        "columns": [
            {
                "query": col.query,
                "best_store": col.best_store,
                "best_price_bgn": col.best_price_bgn,
                "best_product_name": col.best_product_name,
                "unmatched": col.unmatched,
                "brand": extract_product_brand(col.best_product_name or col.query),
                "models": sorted(extract_model_tokens(col.best_product_name or col.query)),
                "store_prices": [
                    {
                        "store_id": row.store_id,
                        "store_brand": row.store_brand,
                        "product_name": row.product_name,
                        "price_bgn": row.price_bgn,
                        "baseline_bgn": row.baseline_bgn,
                        "source": row.source,
                    }
                    for row in col.store_prices
                ],
            }
            for col in result.columns
        ],
    }
