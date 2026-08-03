"""Ingest kolkostruva.bg — the КЗП чл. 55б official daily price feed.

Every retail chain above the turnover threshold (Lidl, Kaufland, Billa
included) is legally required to submit daily per-store prices for the 101
monitored "large consumer basket" groups. kolkostruva.bg republishes this as
one ZIP of per-chain CSVs per day at a predictable URL — no scraping, no
bot detection, no ToS risk. See docs/brochure_supply_fix.md for the source
analysis this module implements.

v1 scope: city-level only (no per-store matching onto the OSM-seeded
`stores` table — kolkostruva's free-text store field has no shared key with
OSM ids and its format differs per chain). Prices since 2026-01-01 are
submitted in EUR; we convert to the internal BGN unit via the fixed rate.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from psycopg import Connection

from bg_brochure.config import PROJECT_ROOT
from bg_brochure.constants import (
    INGEST_CONFIDENCE_KOLKOSTRUVA_BASELINE,
    INGEST_CONFIDENCE_KOLKOSTRUVA_PROMO,
    INGEST_DEFAULT_UNIT_METRIC,
    INGEST_SOURCE_KOLKOSTRUVA_BASELINE,
    INGEST_SOURCE_KOLKOSTRUVA_PROMO,
    KOLKOSTRUVA_BACKFILL_DAYS,
    KOLKOSTRUVA_BASE_URL,
    KOLKOSTRUVA_CHAIN_MATCHERS,
    KOLKOSTRUVA_EKATTE_TO_CITY,
    KOLKOSTRUVA_PROMO_VALID_DAYS,
    KOLKOSTRUVA_RAW_RELATIVE_PATH,
    KOLKOSTRUVA_REPORT_RELATIVE_PATH,
    KOLKOSTRUVA_STATE_RELATIVE_PATH,
    KOLKOSTRUVA_USER_AGENT,
)
from bg_brochure.db.migrate import apply_all_migrations
from bg_brochure.ingest.models import (
    IngestBaselineDraft,
    IngestOfferDraft,
    IngestRunResult,
)
from bg_brochure.ingest.normalize import eur_to_internal_bgn, parse_unit_metric_from_name
from bg_brochure.ingest.price_sanity import apply_sanity_to_draft
from bg_brochure.ingest.report import write_ingest_report
from bg_brochure.ingest.upsert import upsert_baselines, upsert_offers

_SOFIA_TZ = ZoneInfo("Europe/Sofia")


@dataclass(frozen=True, slots=True)
class KolkostruvaRow:
    """One parsed CSV row from a chain file inside the daily ZIP."""

    chain: str
    city: str
    store_raw: str
    product_name: str
    product_code: str
    category_code: str
    price_eur: float
    promo_price_eur: float | None


def daily_zip_url(day: date) -> str:
    """Predictable per-day ZIP URL, e.g. .../2026-07-25.zip."""
    return f"{KOLKOSTRUVA_BASE_URL}/{day.isoformat()}.zip"


def raw_dir() -> Path:
    return PROJECT_ROOT / KOLKOSTRUVA_RAW_RELATIVE_PATH


def _state_path() -> Path:
    return PROJECT_ROOT / KOLKOSTRUVA_STATE_RELATIVE_PATH


def load_state(path: Path | None = None) -> dict[str, Any]:
    target = path or _state_path()
    if not target.is_file():
        return {}
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def save_state(state: dict[str, Any], path: Path | None = None) -> None:
    target = path or _state_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def cached_zip_path(day: date, directory: Path | None = None) -> Path:
    return (directory or raw_dir()) / f"{day.isoformat()}.zip"


def download_daily_zip(
    day: date,
    *,
    client: httpx.Client,
    directory: Path | None = None,
) -> Path | None:
    """Fetch one day's ZIP if not already cached. None if unavailable (404)."""
    dest = cached_zip_path(day, directory)
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    try:
        response = client.get(daily_zip_url(day))
    except httpx.TransportError:
        return None
    if response.status_code == 404:
        return None
    response.raise_for_status()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(response.content)
    return dest


def build_kolkostruva_client() -> httpx.Client:
    """A plain HTTP client with an honest UA + contact, per doc guidance."""
    return httpx.Client(
        headers={"User-Agent": KOLKOSTRUVA_USER_AGENT},
        timeout=60.0,
        follow_redirects=True,
    )


def _parse_price(raw: str) -> float | None:
    """Parse a price cell; chains disagree on decimal separator (Billa
    uses comma, Lidl/Kaufland use dot)."""
    text = raw.strip()
    if not text:
        return None
    text = text.replace(",", ".")
    try:
        value = float(text)
    except ValueError:
        return None
    return value


def _parse_promo_price(raw: str) -> float | None:
    """Promo cell: empty (Lidl/Billa) or "0" (Kaufland) both mean no promo."""
    value = _parse_price(raw)
    if value is None or value <= 0:
        return None
    return value


def iter_chain_rows(
    zip_path: Path,
    chain_matchers: dict[str, tuple[str, ...]] = KOLKOSTRUVA_CHAIN_MATCHERS,
    ekatte_to_city: dict[str, str] = KOLKOSTRUVA_EKATTE_TO_CITY,
    errors: list[str] | None = None,
) -> list[KolkostruvaRow]:
    """Parse every row for the target chains, dropping unsupported cities.

    kolkostruva.bg occasionally publishes a truncated per-chain CSV inside an
    otherwise well-formed daily ZIP (confirmed: a Billa file cut off mid
    multi-byte character, matching ZIP CRC — the truncation happened upstream,
    not in our download). One bad chain file must not lose the other ~200
    chain files in the same day's ZIP, so decode/parse failures are isolated
    per-file and reported via `errors` rather than raised.
    """
    rows: list[KolkostruvaRow] = []
    with zipfile.ZipFile(zip_path) as archive:
        for name in archive.namelist():
            if not name.lower().endswith(".csv"):
                continue
            chain = next(
                (
                    chain_name
                    for chain_name, needles in chain_matchers.items()
                    if any(needle in name for needle in needles)
                ),
                None,
            )
            if chain is None:
                continue
            with archive.open(name) as raw_file:
                text = io.TextIOWrapper(raw_file, encoding="utf-8")
                reader = csv.reader(text)
                try:
                    next(reader)  # header
                except StopIteration:
                    continue
                try:
                    for record in reader:
                        if len(record) < 7:
                            continue
                        ekatte, store_raw, product_name, product_code, category_code, retail_raw, promo_raw = record[:7]
                        city = ekatte_to_city.get(ekatte.strip())
                        if city is None:
                            continue
                        price_eur = _parse_price(retail_raw)
                        if price_eur is None or price_eur <= 0:
                            continue
                        promo_eur = _parse_promo_price(promo_raw)
                        if promo_eur is not None and promo_eur >= price_eur:
                            promo_eur = None
                        rows.append(
                            KolkostruvaRow(
                                chain=chain,
                                city=city,
                                store_raw=store_raw.strip(),
                                product_name=product_name.strip(),
                                product_code=product_code.strip(),
                                category_code=category_code.strip(),
                                price_eur=price_eur,
                                promo_price_eur=promo_eur,
                            )
                        )
                except (UnicodeDecodeError, csv.Error) as error:
                    if errors is not None:
                        errors.append(
                            f"corrupt chain csv {name!r} ({chain}): "
                            f"{type(error).__name__}: {error}"
                        )
                    continue
    return rows


def build_drafts_for_date(
    zip_path: Path,
    observed_date: date,
    errors: list[str] | None = None,
) -> tuple[list[IngestBaselineDraft], list[IngestOfferDraft], int]:
    """Aggregate one day's rows into baseline + promo drafts.

    City-level v1: for each (chain, city, product_name) keep the *minimum*
    observed price across that chain's stores in the city — a shopper can
    reach the cheapest branch, and it matches how ranking already treats
    city-wide baselines/promos (city_label, no specific_store_id).
    """
    rows = iter_chain_rows(zip_path, errors=errors)
    baseline_min: dict[tuple[str, str, str], tuple[float, str]] = {}
    promo_min: dict[tuple[str, str, str], tuple[float, str]] = {}
    for row in rows:
        key = (row.chain, row.city, row.product_name)
        current = baseline_min.get(key)
        if current is None or row.price_eur < current[0]:
            baseline_min[key] = (row.price_eur, row.product_code)
        if row.promo_price_eur is not None:
            promo_current = promo_min.get(key)
            if promo_current is None or row.promo_price_eur < promo_current[0]:
                promo_min[key] = (row.promo_price_eur, row.product_code)

    valid_until = datetime.combine(
        observed_date, datetime.min.time(), tzinfo=_SOFIA_TZ
    ) + timedelta(days=KOLKOSTRUVA_PROMO_VALID_DAYS)

    baseline_drafts: list[IngestBaselineDraft] = []
    for (chain, city, product_name), (price_eur, _code) in baseline_min.items():
        unit_metric = parse_unit_metric_from_name(product_name) or INGEST_DEFAULT_UNIT_METRIC
        price_bgn = eur_to_internal_bgn(price_eur)
        if price_bgn <= 0:
            continue
        baseline_drafts.append(
            IngestBaselineDraft(
                product_name=product_name,
                price_bgn=price_bgn,
                unit_metric=unit_metric,
                source=INGEST_SOURCE_KOLKOSTRUVA_BASELINE,
                confidence=INGEST_CONFIDENCE_KOLKOSTRUVA_BASELINE,
                city_label=city,
                last_seen_price=price_bgn,
                seller_name=chain,
            )
        )

    offer_drafts: list[IngestOfferDraft] = []
    for (chain, city, product_name), (promo_eur, code) in promo_min.items():
        unit_metric = parse_unit_metric_from_name(product_name) or INGEST_DEFAULT_UNIT_METRIC
        price_bgn = eur_to_internal_bgn(promo_eur)
        if price_bgn <= 0:
            continue
        list_price_bgn = eur_to_internal_bgn(baseline_min[(chain, city, product_name)][0])
        draft = IngestOfferDraft(
            external_id=f"kolkostruva:{chain}:{city}:{code}",
            product_name=product_name,
            price_bgn=price_bgn,
            unit_metric=unit_metric,
            valid_until=valid_until,
            source=INGEST_SOURCE_KOLKOSTRUVA_PROMO,
            confidence=INGEST_CONFIDENCE_KOLKOSTRUVA_PROMO,
            seller_name=chain,
            city_label=city,
            list_price_bgn=list_price_bgn if list_price_bgn > price_bgn else None,
        )
        sane = apply_sanity_to_draft(draft)
        if sane is not None:
            offer_drafts.append(sane)

    return baseline_drafts, offer_drafts, len(rows)


def backfill_dates(days: int = KOLKOSTRUVA_BACKFILL_DAYS) -> list[date]:
    """Oldest-first date range to try, so the freshest snapshot upserts last."""
    today = datetime.now(_SOFIA_TZ).date()
    return sorted(today - timedelta(days=offset) for offset in range(days))


def run_kolkostruva_ingest(
    connection: Connection,
    days: int = KOLKOSTRUVA_BACKFILL_DAYS,
    run_embed: bool = False,
    write_report: bool = True,
) -> IngestRunResult:
    """Download (cached) daily ZIPs and upsert city-level baselines + promos."""
    apply_all_migrations(connection)
    result = IngestRunResult(source="kolkostruva")
    state = load_state()
    directory = raw_dir()
    directory.mkdir(parents=True, exist_ok=True)

    dates = backfill_dates(days)
    processed_dates: list[str] = []
    with build_kolkostruva_client() as client:
        for day in dates:
            zip_path = download_daily_zip(day, client=client, directory=directory)
            if zip_path is None:
                continue
            result.fetched += 1
            try:
                baseline_drafts, offer_drafts, row_count = build_drafts_for_date(
                    zip_path, day, errors=result.errors
                )
            except (zipfile.BadZipFile, OSError) as error:
                result.errors.append(f"parse {zip_path.name}: {error}")
                continue
            result.discovered += row_count
            result.extracted += len(baseline_drafts) + len(offer_drafts)
            if baseline_drafts:
                result.baselines_upserted += upsert_baselines(connection, baseline_drafts)
            if offer_drafts:
                offers_n, _ = upsert_offers(
                    connection, offer_drafts, upsert_list_price_baselines=False
                )
                result.upserted += offers_n
            processed_dates.append(day.isoformat())
            state[day.isoformat()] = {
                "rows": row_count,
                "baselines": len(baseline_drafts),
                "promos": len(offer_drafts),
                "processed_at": datetime.now(timezone.utc).isoformat(),
            }

    save_state(state)
    if run_embed:
        from bg_brochure.db.embed_store import embed_catalog

        embed_catalog(connection, missing_only=True, preferred_backend="local")
        result.embedded = True
    result.note = f"dates_processed={processed_dates}"
    if write_report:
        write_ingest_report(result, PROJECT_ROOT / KOLKOSTRUVA_REPORT_RELATIVE_PATH)
    return result
