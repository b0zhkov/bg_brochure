"""Parse ranking request JSON into domain models and serialize results."""

from __future__ import annotations

from typing import Any

from bg_brochure.constants import (
    DEFAULT_CURRENCY_CODE,
    DEFAULT_ITEM_QUANTITY,
    DEFAULT_TOP_N,
    MIN_CONFIDENCE_DEFAULT,
    MONEY_DECIMAL_PLACES,
    SOURCE_UNKNOWN,
    UNIT_PRICE_DECIMAL_PLACES,
)
from bg_brochure.models.offers import BaselinePrice, ProductOffer
from bg_brochure.models.results import LineItemCost, StoreBasketTotal, StoreRankingResult
from bg_brochure.models.shopping import ShoppingItem


class RequestParseError(ValueError):
    """Raised when ranking request JSON is missing required fields."""


def parse_shopping_item(raw_item: dict[str, Any]) -> ShoppingItem:
    """Build one ShoppingItem from a JSON object."""
    if "name" not in raw_item:
        raise RequestParseError("shopping_list item requires 'name'")
    return ShoppingItem(
        name=str(raw_item["name"]),
        quantity=float(raw_item.get("quantity", DEFAULT_ITEM_QUANTITY)),
        preferred_unit=raw_item.get("preferred_unit"),
    )


def parse_shopping_list(raw_list: list[Any]) -> list[ShoppingItem]:
    """Parse a list of shopping-item objects."""
    items: list[ShoppingItem] = []
    for raw_item in raw_list:
        if not isinstance(raw_item, dict):
            raise RequestParseError("each shopping_list entry must be an object")
        items.append(parse_shopping_item(raw_item))
    return items


def parse_product_offer(raw_offer: dict[str, Any]) -> ProductOffer:
    """Build one ProductOffer from a JSON object."""
    required_fields = (
        "product_name",
        "store_id",
        "store_brand",
        "price_bgn",
        "unit_metric",
    )
    for field_name in required_fields:
        if field_name not in raw_offer:
            raise RequestParseError(f"offer requires '{field_name}'")
    return ProductOffer(
        product_name=str(raw_offer["product_name"]),
        store_id=str(raw_offer["store_id"]),
        store_brand=str(raw_offer["store_brand"]),
        price_bgn=float(raw_offer["price_bgn"]),
        unit_metric=str(raw_offer["unit_metric"]),
        source=str(raw_offer.get("source", SOURCE_UNKNOWN)),
        confidence=float(raw_offer.get("confidence", MIN_CONFIDENCE_DEFAULT)),
    )


def parse_offers(raw_offers: list[Any]) -> list[ProductOffer]:
    """Parse a list of offer objects."""
    offers: list[ProductOffer] = []
    for raw_offer in raw_offers:
        if not isinstance(raw_offer, dict):
            raise RequestParseError("each offers entry must be an object")
        offers.append(parse_product_offer(raw_offer))
    return offers


def parse_baseline(raw_baseline: dict[str, Any]) -> BaselinePrice:
    """Build one BaselinePrice from a JSON object."""
    required_fields = ("product_name", "price_bgn", "unit_metric")
    for field_name in required_fields:
        if field_name not in raw_baseline:
            raise RequestParseError(f"baseline requires '{field_name}'")
    last_seen_raw = raw_baseline.get("last_seen_price")
    last_seen_price = float(last_seen_raw) if last_seen_raw is not None else None
    return BaselinePrice(
        product_name=str(raw_baseline["product_name"]),
        price_bgn=float(raw_baseline["price_bgn"]),
        unit_metric=str(raw_baseline["unit_metric"]),
        source=str(raw_baseline.get("source", SOURCE_UNKNOWN)),
        confidence=float(raw_baseline.get("confidence", MIN_CONFIDENCE_DEFAULT)),
        last_seen_price=last_seen_price,
    )


def parse_baselines(raw_baselines: list[Any]) -> list[BaselinePrice]:
    """Parse a list of baseline objects."""
    baselines: list[BaselinePrice] = []
    for raw_baseline in raw_baselines:
        if not isinstance(raw_baseline, dict):
            raise RequestParseError("each baselines entry must be an object")
        baselines.append(parse_baseline(raw_baseline))
    return baselines


def parse_rank_request(document: dict[str, Any]) -> tuple[
    list[ShoppingItem],
    list[ProductOffer] | None,
    list[BaselinePrice] | None,
    int,
    str,
]:
    """Parse a ranking request document.

    Returns:
        shopping_list, offers_or_none, baselines_or_none, top_n, currency_code
        When offers/baselines are omitted, the caller may fill from sample catalog.
    """
    if "shopping_list" not in document:
        raise RequestParseError("request requires 'shopping_list'")
    raw_list = document["shopping_list"]
    if not isinstance(raw_list, list):
        raise RequestParseError("'shopping_list' must be an array")

    shopping_list = parse_shopping_list(raw_list)
    offers: list[ProductOffer] | None = None
    baselines: list[BaselinePrice] | None = None

    if "offers" in document:
        if not isinstance(document["offers"], list):
            raise RequestParseError("'offers' must be an array")
        offers = parse_offers(document["offers"])

    if "baselines" in document:
        if not isinstance(document["baselines"], list):
            raise RequestParseError("'baselines' must be an array")
        baselines = parse_baselines(document["baselines"])

    top_n = int(document.get("top_n", DEFAULT_TOP_N))
    currency_code = str(document.get("currency_code", DEFAULT_CURRENCY_CODE))
    return shopping_list, offers, baselines, top_n, currency_code


def round_money_bgn(amount: float) -> float:
    """Round a BGN total for stable agent-facing JSON."""
    return round(amount, MONEY_DECIMAL_PLACES)


def round_unit_price_bgn(amount: float) -> float:
    """Round a per-base-unit price with extra precision for unit math."""
    return round(amount, UNIT_PRICE_DECIMAL_PLACES)


def line_item_to_dict(line: LineItemCost) -> dict[str, Any]:
    """Serialize one line item to a JSON-friendly dict."""
    return {
        "item_name": line.item_name,
        "is_matched": line.is_matched,
        "quantity_in_base": line.quantity_in_base,
        "base_unit": line.base_unit,
        "unit_price_bgn": round_unit_price_bgn(line.unit_price_bgn),
        "line_total_bgn": round_money_bgn(line.line_total_bgn),
        "baseline_line_total_bgn": round_money_bgn(line.baseline_line_total_bgn),
        "savings_bgn": round_money_bgn(line.savings_bgn),
        "source": line.source,
        "confidence": line.confidence,
        "chosen_product_name": line.chosen_product_name,
        "store_id": line.store_id,
        "store_brand": line.store_brand,
        "package_base_amount": line.package_base_amount,
        "valid_until": (
            line.valid_until.isoformat() if line.valid_until is not None else None
        ),
    }


def basket_to_dict(basket: StoreBasketTotal) -> dict[str, Any]:
    """Serialize one store basket to a JSON-friendly dict."""
    return {
        "store_id": basket.store_id,
        "store_brand": basket.store_brand,
        "total_bgn": round_money_bgn(basket.total_bgn),
        "is_complete": basket.is_complete,
        "missing_item_names": list(basket.missing_item_names),
        "line_items": [line_item_to_dict(line) for line in basket.line_items],
    }


def ranking_result_to_dict(result: StoreRankingResult) -> dict[str, Any]:
    """Serialize a full ranking result for agent consumption."""
    return {
        "currency_code": result.currency_code,
        "baseline_cart_total_bgn": round_money_bgn(result.baseline_cart_total_bgn),
        "best_store_id": result.best_store_id,
        "best_store_brand": result.best_store_brand,
        "best_total_bgn": round_money_bgn(result.best_total_bgn),
        "savings_bgn": round_money_bgn(result.savings_bgn),
        "ranked_baskets": [basket_to_dict(basket) for basket in result.ranked_baskets],
    }
