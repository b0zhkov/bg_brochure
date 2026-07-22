"""Same-product / model identity matching."""

from __future__ import annotations

from bg_brochure.models.offers import ProductOffer
from bg_brochure.ranking.product_identity import (
    extract_model_tokens,
    filter_offers_by_query_identity,
    offer_matches_query_identity,
    products_same_identity,
    query_has_identity_constraint,
)


def _offer(name: str, store: str = "s", price: float = 100.0) -> ProductOffer:
    return ProductOffer(
        product_name=name,
        store_id=store,
        store_brand=store,
        price_bgn=price,
        unit_metric="1 pcs",
    )


def test_extract_model_tokens_samsung_tv() -> None:
    models = extract_model_tokens('Телевизор Samsung UE43DU7172UXXH LED 43"')
    assert any("ue43du7172" in m for m in models)


def test_same_identity_shared_model() -> None:
    a = 'Samsung UE43DU7172UXXH Smart TV 43"'
    b = 'Телевизор Samsung UE43DU7172UXXH LED 43" 4K'
    assert products_same_identity(a, b)
    assert not products_same_identity(a, 'Телевизор LG 43UR78006LK 43"')


def test_query_model_constraint_filters_offers() -> None:
    offers = [
        _offer('Samsung UE43DU7172UXXH 43"', "Technopolis", 489),
        _offer('Hisense 43A6K 43"', "Zora", 449),
        _offer('LG 43UR78006LK 43"', "Technomarket", 529),
    ]
    query = "Samsung UE43DU7172"
    assert query_has_identity_constraint(query)
    filtered = filter_offers_by_query_identity(offers, query)
    assert len(filtered) == 1
    assert "UE43DU7172" in filtered[0].product_name
    assert offer_matches_query_identity(offers[0].product_name, query)
    assert not offer_matches_query_identity(offers[1].product_name, query)


def test_bare_category_query_keeps_all() -> None:
    offers = [
        _offer("Телевизор A", "a", 100),
        _offer("Телевизор B", "b", 200),
    ]
    assert not query_has_identity_constraint("телевизор")
    assert len(filter_offers_by_query_identity(offers, "телевизор")) == 2
