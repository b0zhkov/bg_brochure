"""Offline unit tests for the kolkostruva.bg official price feed ingest."""

from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path

from bg_brochure.ingest.kolkostruva import (
    KolkostruvaRow,
    _parse_price,
    _parse_promo_price,
    backfill_dates,
    build_drafts_for_date,
    daily_zip_url,
    iter_chain_rows,
)
from bg_brochure.ingest.normalize import eur_to_internal_bgn

_LIDL_HEADER = (
    "Населено място,Търговски обект,Наименование на продукта,"
    "Код на продукта,Категория,Цена на дребно,Цена в промоция\n"
)


def _make_zip(tmp_path: Path, files: dict[str, str]) -> Path:
    zip_path = tmp_path / "2026-07-25.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content.encode("utf-8"))
    return zip_path


def test_daily_zip_url_is_predictable() -> None:
    assert (
        daily_zip_url(date(2026, 7, 25))
        == "https://kolkostruva.bg/opendata_files/2026-07-25.zip"
    )


def test_parse_price_handles_dot_and_comma() -> None:
    assert _parse_price("2.45") == 2.45
    assert _parse_price("7,72") == 7.72
    assert _parse_price("") is None
    assert _parse_price("garbage") is None


def test_parse_promo_price_treats_empty_and_zero_as_no_promo() -> None:
    assert _parse_promo_price("") is None
    assert _parse_promo_price("0") is None
    assert _parse_promo_price("0,00") is None
    assert _parse_promo_price("1.59") == 1.59


def test_iter_chain_rows_filters_unsupported_city_and_matches_by_substring(
    tmp_path: Path,
) -> None:
    lidl_csv = _LIDL_HEADER + (
        # Sofia (68134) — supported
        '"68134","163 - Враца/ул. X","Тоалетна хартия","6800057","85","2.45",""\n'
        # Unsupported settlement — dropped
        '"99999","Somewhere","Продукт","0001","1","1.00",""\n'
    )
    zip_path = _make_zip(
        tmp_path, {"Лидл България_131071587.csv": lidl_csv, "ignored.txt": "noop"}
    )
    rows = iter_chain_rows(zip_path)
    assert len(rows) == 1
    assert rows[0].chain == "Lidl"
    assert rows[0].city == "Sofia"
    assert rows[0].price_eur == 2.45


def test_iter_chain_rows_kaufland_zero_promo_and_billa_comma_decimal(
    tmp_path: Path,
) -> None:
    kaufland_csv = _LIDL_HEADER + (
        '"68134","Store A","Product 1","0001","27","5.19","0"\n'
    )
    billa_csv = _LIDL_HEADER + (
        '"68134","Store B","Product 2","95","99","7,72",""\n'
    )
    zip_path = _make_zip(
        tmp_path,
        {
            "Кауфланд България_131129282.csv": kaufland_csv,
            "Билла (Билла България ЕООД)_130007884.csv": billa_csv,
        },
    )
    rows = {row.chain: row for row in iter_chain_rows(zip_path)}
    assert rows["Kaufland"].promo_price_eur is None  # "0" means no promo
    assert rows["Billa"].price_eur == 7.72  # comma decimal parsed


def test_build_drafts_for_date_aggregates_min_price_per_city_and_dedupes_chains(
    tmp_path: Path,
) -> None:
    lidl_csv = _LIDL_HEADER + (
        '"68134","Store A","Мляко","0001","11","2.50",""\n'
        '"68134","Store B","Мляко","0001","11","2.10","1.80"\n'  # cheaper + promo
        '"56784","Store C","Мляко","0001","11","3.00",""\n'  # Plovdiv, separate city
    )
    kaufland_csv = _LIDL_HEADER + (
        # Same product name, same city, different chain — must not collide
        '"68134","Store D","Мляко","0002","11","2.00","0"\n'
    )
    zip_path = _make_zip(
        tmp_path,
        {
            "Лидл България_131071587.csv": lidl_csv,
            "Кауфланд България_131129282.csv": kaufland_csv,
        },
    )
    baselines, offers, row_count = build_drafts_for_date(zip_path, date(2026, 7, 25))
    assert row_count == 4

    by_name_city = {
        (b.product_name, b.city_label, b.seller_name): b for b in baselines
    }
    assert len(baselines) == 3  # Lidl/Sofia, Lidl/Plovdiv, Kaufland/Sofia distinct
    lidl_sofia = by_name_city[("Мляко", "Sofia", "Lidl")]
    assert lidl_sofia.price_bgn == eur_to_internal_bgn(2.10)  # cheapest Lidl store wins
    kaufland_sofia = by_name_city[("Мляко", "Sofia", "Kaufland")]
    assert kaufland_sofia.seller_name == "Kaufland"

    assert len(offers) == 1
    promo = offers[0]
    assert promo.city_label == "Sofia"
    assert promo.seller_name == "Lidl"
    assert promo.external_id == "kolkostruva:Lidl:Sofia:0001"
    assert promo.list_price_bgn is not None and promo.list_price_bgn > promo.price_bgn


def test_backfill_dates_are_oldest_first() -> None:
    dates = backfill_dates(days=5)
    assert dates == sorted(dates)
    assert len(dates) == 5


def test_kolkostruva_row_is_a_plain_dataclass() -> None:
    row = KolkostruvaRow(
        chain="Lidl",
        city="Sofia",
        store_raw="163 - Враца/ул. X",
        product_name="Мляко",
        product_code="0001",
        category_code="11",
        price_eur=2.45,
        promo_price_eur=None,
    )
    assert row.chain == "Lidl"
