"""End-to-end ingest pipelines (inbox JSON + broshura live)."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from psycopg import Connection

from bg_brochure.config import PROJECT_ROOT
from bg_brochure.constants import (
    INGEST_CONFIDENCE_LIST_PRICE,
    INGEST_CONFIDENCE_NO_EXPIRY,
    INGEST_DEFAULT_DELAY_MS,
    INGEST_DEFAULT_MAX_PRODUCTS,
    INGEST_DEFAULT_UNIT_METRIC,
    INGEST_DEFAULT_VALID_DAYS_WHEN_MISSING,
    INGEST_DISCOVER_OVERSAMPLE,
    INGEST_INBOX_PROCESSED_RELATIVE_PATH,
    INGEST_INBOX_RELATIVE_PATH,
    INGEST_SOURCE_BROSHURA,
    INGEST_SOURCE_INBOX,
    INGEST_SOURCE_INBOX_BASELINE,
)
from bg_brochure.db.embed_store import embed_catalog
from bg_brochure.db.migrate import apply_all_migrations
from bg_brochure.ingest.discover_broshura import (
    default_chains,
    discover_product_ids,
    product_page_url,
)
from bg_brochure.ingest.extract_product_page import (
    default_grace_hours,
    extract_drafts_from_product_html,
    is_expired,
    is_grocery_seller,
    is_known_retail_seller,
)
from bg_brochure.ingest.http_client import build_http_client, fetch_text, polite_delay
from bg_brochure.ingest.models import (
    IngestBaselineDraft,
    IngestOfferDraft,
    IngestRunResult,
)
from bg_brochure.ingest.normalize import parse_valid_until
from bg_brochure.ingest.price_sanity import apply_sanity_to_draft, evaluate_price_sanity
from bg_brochure.ingest.report import write_ingest_report
from bg_brochure.ingest.upsert import upsert_baselines, upsert_offers

_SOFIA_TZ = ZoneInfo("Europe/Sofia")


def run_inbox_ingest(
    connection: Connection,
    json_path: Path,
    run_embed: bool = False,
) -> IngestRunResult:
    """Load offers from a JSON file and UPSERT (no network)."""
    apply_all_migrations(connection)
    result = IngestRunResult(source=INGEST_SOURCE_INBOX)
    try:
        document = json.loads(json_path.read_text(encoding="utf-8"))
    except Exception as error:
        result.errors.append(f"read json: {error}")
        return result

    drafts = drafts_from_inbox_document(document)
    baseline_drafts = baselines_from_inbox_document(document)
    result.discovered = len(drafts) + len(baseline_drafts)
    result.extracted = len(drafts) + len(baseline_drafts)
    not_expired = [draft for draft in drafts if not is_expired(draft)]
    result.skipped_expired = len(drafts) - len(not_expired)
    active: list[IngestOfferDraft] = []
    for draft in not_expired:
        sanity_before = evaluate_price_sanity(
            draft.product_name,
            draft.price_bgn,
            unit_metric=draft.unit_metric,
            list_price_bgn=draft.list_price_bgn,
            confidence=draft.confidence,
            allow_eur_reinterpret=True,
        )
        sane = apply_sanity_to_draft(draft)
        if sane is None:
            result.skipped_sanity += 1
            continue
        if sanity_before.action == "convert_eur":
            result.price_eur_reinterpreted += 1
        active.append(sane)
    result.skipped = result.skipped_expired + result.skipped_sanity
    if active:
        offers_n, baseline_n = upsert_offers(connection, active)
        result.upserted = offers_n
        result.baselines_upserted += baseline_n
    if baseline_drafts:
        result.baselines_upserted += upsert_baselines(connection, baseline_drafts)
    if run_embed:
        embed_catalog(connection, missing_only=True, preferred_backend="local")
        result.embedded = True
    result.note = f"inbox file={json_path.name}"
    return result


def run_inbox_dir_ingest(
    connection: Connection,
    inbox_dir: Path | None = None,
    run_embed: bool = False,
    move_processed: bool = True,
) -> IngestRunResult:
    """Ingest every *.json in data/inbox/; optionally move to processed/."""
    apply_all_migrations(connection)
    directory = inbox_dir if inbox_dir is not None else (
        PROJECT_ROOT / INGEST_INBOX_RELATIVE_PATH
    )
    result = IngestRunResult(source=INGEST_SOURCE_INBOX)
    if not directory.is_dir():
        result.errors.append(f"inbox dir missing: {directory}")
        result.note = "no inbox directory"
        return result

    files = sorted(directory.glob("*.json"))
    if not files:
        result.note = f"no json files in {directory}"
        return result

    processed_dir = PROJECT_ROOT / INGEST_INBOX_PROCESSED_RELATIVE_PATH
    if move_processed:
        processed_dir.mkdir(parents=True, exist_ok=True)

    for path in files:
        file_result = run_inbox_ingest(
            connection=connection,
            json_path=path,
            run_embed=False,
        )
        result.discovered += file_result.discovered
        result.extracted += file_result.extracted
        result.upserted += file_result.upserted
        result.baselines_upserted += file_result.baselines_upserted
        result.skipped += file_result.skipped
        result.skipped_expired += file_result.skipped_expired
        result.errors.extend(file_result.errors)
        if file_result.errors:
            continue
        if move_processed:
            target = processed_dir / path.name
            # avoid clobber: add timestamp suffix if exists
            if target.exists():
                stamp = datetime.now(_SOFIA_TZ).strftime("%Y%m%dT%H%M%S")
                target = processed_dir / f"{path.stem}.{stamp}{path.suffix}"
            shutil.move(str(path), str(target))

    if run_embed:
        embed_catalog(connection, missing_only=True, preferred_backend="local")
        result.embedded = True
    result.note = f"inbox_dir files={len(files)} dir={directory}"
    return result


def drafts_from_inbox_document(document: Any) -> list[IngestOfferDraft]:
    """Parse inbox JSON (list or {offers: [...]}) into drafts."""
    if isinstance(document, list):
        raw_items = document
    elif isinstance(document, dict):
        raw_items = document.get("offers", [])
    else:
        raise ValueError("inbox JSON must be a list or object with offers[]")

    drafts: list[IngestOfferDraft] = []
    for index, raw in enumerate(raw_items):
        if not isinstance(raw, dict):
            continue
        draft = draft_from_inbox_item(raw, index)
        if draft is not None:
            drafts.append(draft)
    return drafts


def baselines_from_inbox_document(document: Any) -> list[IngestBaselineDraft]:
    """Parse optional baselines[] from inbox JSON object."""
    if not isinstance(document, dict):
        return []
    raw_items = document.get("baselines", [])
    if not isinstance(raw_items, list):
        return []
    drafts: list[IngestBaselineDraft] = []
    for index, raw in enumerate(raw_items):
        if not isinstance(raw, dict):
            continue
        draft = draft_from_inbox_baseline(raw, index)
        if draft is not None:
            drafts.append(draft)
    return drafts


def draft_from_inbox_item(raw: dict[str, Any], index: int) -> IngestOfferDraft | None:
    """Build one draft from an inbox JSON object."""
    name = raw.get("product_name") or raw.get("name")
    if not name:
        return None
    try:
        price = float(raw["price_bgn"])
    except (KeyError, TypeError, ValueError):
        return None
    valid_until = parse_valid_until(raw.get("valid_until"))
    if valid_until is None:
        valid_until = datetime.now(_SOFIA_TZ) + timedelta(days=7)
    external_id = str(raw.get("external_id") or f"inbox:{index}:{name}")
    source = str(raw.get("source") or INGEST_SOURCE_INBOX)
    unit_metric = str(raw.get("unit_metric") or INGEST_DEFAULT_UNIT_METRIC)
    confidence = float(raw.get("confidence", 0.9))
    list_price_bgn = None
    if raw.get("list_price_bgn") is not None:
        try:
            list_price_bgn = float(raw["list_price_bgn"])
        except (TypeError, ValueError):
            list_price_bgn = None
        if list_price_bgn is not None and list_price_bgn <= price:
            list_price_bgn = None
    return IngestOfferDraft(
        external_id=external_id,
        product_name=str(name).strip(),
        price_bgn=price,
        unit_metric=unit_metric,
        valid_until=valid_until,
        source=source,
        confidence=confidence,
        seller_name=raw.get("seller_name"),
        city_label=raw.get("city_label"),
        product_url=raw.get("product_url"),
        list_price_bgn=list_price_bgn,
    )


def draft_from_inbox_baseline(
    raw: dict[str, Any],
    index: int,
) -> IngestBaselineDraft | None:
    """Build one baseline draft from inbox JSON baselines[]."""
    name = raw.get("product_name") or raw.get("name")
    if not name:
        return None
    try:
        price = float(raw["price_bgn"])
    except (KeyError, TypeError, ValueError):
        return None
    if price <= 0:
        return None
    unit_metric = str(raw.get("unit_metric") or INGEST_DEFAULT_UNIT_METRIC)
    source = str(raw.get("source") or INGEST_SOURCE_INBOX_BASELINE)
    confidence = float(raw.get("confidence", INGEST_CONFIDENCE_LIST_PRICE))
    last_seen = raw.get("last_seen_price")
    last_seen_price = float(last_seen) if last_seen is not None else price
    return IngestBaselineDraft(
        product_name=str(name).strip(),
        price_bgn=price,
        unit_metric=unit_metric,
        source=source,
        confidence=confidence,
        city_label=raw.get("city_label"),
        last_seen_price=last_seen_price,
    )


def run_broshura_ingest(
    connection: Connection,
    chains: list[str] | None = None,
    max_products: int = INGEST_DEFAULT_MAX_PRODUCTS,
    delay_ms: int = INGEST_DEFAULT_DELAY_MS,
    run_embed: bool = False,
    include_expired: bool = False,
    grocery_only: bool = False,
    electronics_only: bool = False,
    use_sitemap: bool = True,
    use_rss: bool = True,
    use_search_seeds: bool = False,
    grace_hours: int | None = None,
    discover_only: bool = False,
    oversample: int = INGEST_DISCOVER_OVERSAMPLE,
    write_report: bool = True,
    report_path: Path | None = None,
) -> IngestRunResult:
    """Discover and ingest product offers from broshura.bg.

    grocery_only: keep food/supermarket sellers only.
    electronics_only: keep Technopolis/Zora/Technomarket/Maxxmart/… only.
    Default False/False = all known retail domains.
    Always drops unknown non-retail sellers.
    """
    from bg_brochure.constants import BROSHURA_ELECTRONICS_CHAINS
    from bg_brochure.ingest.extract_product_page import is_electronics_seller

    apply_all_migrations(connection)
    result = IngestRunResult(source=INGEST_SOURCE_BROSHURA)
    if chains is not None:
        chain_list = list(chains)
    elif electronics_only:
        chain_list = list(BROSHURA_ELECTRONICS_CHAINS)
    else:
        chain_list = default_chains()
    grace = default_grace_hours() if grace_hours is None else grace_hours
    client = build_http_client()
    try:
        product_ids, discover_errors, source_counts = discover_product_ids(
            client=client,
            chains=chain_list,
            max_products=max_products,
            delay_ms=delay_ms,
            use_sitemap=use_sitemap,
            use_rss=use_rss,
            use_search_seeds=use_search_seeds,
            grocery_only=grocery_only and not electronics_only,
            electronics_only=electronics_only,
            oversample=oversample,
        )
        result.errors.extend(discover_errors)
        result.discovered = len(product_ids)
        result.discovery_sources = dict(source_counts)

        if discover_only:
            result.note = (
                f"discover-only: {len(product_ids)} product ids "
                f"(sources={source_counts}, grocery_only={grocery_only}, "
                f"electronics_only={electronics_only})"
            )
            if write_report:
                write_ingest_report(result, report_path)
            return result

        drafts: list[IngestOfferDraft] = []
        sellers_seen: dict[str, int] = {}
        validity_defaulted = 0

        for index, product_id in enumerate(product_ids):
            if len(drafts) >= max_products:
                break

            if index > 0:
                polite_delay(delay_ms)
            url = product_page_url(product_id)
            try:
                html = fetch_text(client, url)
                result.fetched += 1
            except Exception as error:
                result.errors.append(f"fetch {url}: {error}")
                result.skipped += 1
                continue

            page_drafts = extract_drafts_from_product_html(
                html,
                product_id,
                default_valid_days=INGEST_DEFAULT_VALID_DAYS_WHEN_MISSING,
            )
            if not page_drafts:
                result.skipped += 1
                result.skipped_no_extract += 1
                continue

            for draft in page_drafts:
                if len(drafts) >= max_products:
                    break

                seller_key = draft.seller_name or "unknown"
                sellers_seen[seller_key] = sellers_seen.get(seller_key, 0) + 1

                if draft.confidence <= INGEST_CONFIDENCE_NO_EXPIRY + 1e-9:
                    validity_defaulted += 1

                if not is_known_retail_seller(draft.seller_name):
                    result.skipped += 1
                    result.skipped_non_grocery += 1
                    continue
                if grocery_only and not is_grocery_seller(draft.seller_name):
                    result.skipped += 1
                    result.skipped_non_grocery += 1
                    continue
                if electronics_only and not is_electronics_seller(draft.seller_name):
                    result.skipped += 1
                    result.skipped_non_grocery += 1
                    continue

                if is_expired(draft, grace_hours=0) and not include_expired:
                    if grace > 0 and not is_expired(draft, grace_hours=grace):
                        pass
                    else:
                        result.skipped += 1
                        result.skipped_expired += 1
                        continue

                sanity_before = evaluate_price_sanity(
                    draft.product_name,
                    draft.price_bgn,
                    unit_metric=draft.unit_metric,
                    list_price_bgn=draft.list_price_bgn,
                    confidence=draft.confidence,
                    allow_eur_reinterpret=True,
                )
                sane = apply_sanity_to_draft(draft)
                if sane is None:
                    result.skipped += 1
                    result.skipped_sanity += 1
                    continue
                if sanity_before.action == "convert_eur":
                    result.price_eur_reinterpreted += 1
                drafts.append(sane)

        result.sellers_seen = dict(
            sorted(sellers_seen.items(), key=lambda item: (-item[1], item[0]))
        )
        result.validity_defaulted = validity_defaulted
        result.extracted = len(drafts)

        if drafts:
            offers_n, baseline_n = upsert_offers(connection, drafts)
            result.upserted = offers_n
            result.baselines_upserted = baseline_n
            result.note = (
                f"grocery_only={grocery_only} electronics_only={electronics_only} "
                f"drafts={len(drafts)} fetched={result.fetched}/{result.discovered}"
            )
        else:
            result.note = (
                "No matching offers extracted. broshura may only have "
                "image flyers or expired cards right now; "
                "use data/inbox/*.json or deploy/run-inbox-ingest.sh."
            )

        if run_embed:
            embed_catalog(connection, missing_only=True, preferred_backend="local")
            result.embedded = True
    finally:
        client.close()

    if write_report:
        write_ingest_report(result, report_path)
    return result
