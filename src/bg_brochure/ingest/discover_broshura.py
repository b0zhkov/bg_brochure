"""Discover broshura.bg product IDs from multiple HTML/XML sources."""

from __future__ import annotations

import re
from urllib.parse import quote

import httpx

from bg_brochure.constants import (
    BROSHURA_BASE_URL,
    BROSHURA_CHAIN_START_PATHS,
    BROSHURA_DEFAULT_CHAINS,
    BROSHURA_ELECTRONICS_CHAINS,
    BROSHURA_ELECTRONICS_SEED_QUERIES,
    BROSHURA_GROCERY_SEED_QUERIES,
    BROSHURA_NON_GROCERY_HUB_CHAINS,
    BROSHURA_PRODUCT_SITEMAP_INDEX,
    BROSHURA_UPDATE_RSS_PATH,
    INGEST_DISCOVER_OVERSAMPLE,
)
from bg_brochure.ingest.http_client import fetch_text, polite_delay

_PRODUCT_ID_PATTERN = re.compile(r"/p/(\d+)")
_SITEMAP_LOC_PATTERN = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.IGNORECASE)
_PRODUCT_URL_ID_PATTERN = re.compile(
    r"https?://(?:www\.)?broshura\.bg/p/(\d+)",
    re.IGNORECASE,
)


def product_ids_from_html(html: str) -> list[str]:
    """Extract unique product IDs in appearance order from HTML or XML."""
    seen: dict[str, None] = {}
    for match in _PRODUCT_ID_PATTERN.finditer(html):
        product_id = match.group(1)
        if product_id not in seen:
            seen[product_id] = None
    for match in _PRODUCT_URL_ID_PATTERN.finditer(html):
        product_id = match.group(1)
        if product_id not in seen:
            seen[product_id] = None
    return list(seen.keys())


def resolve_chain_paths(chains: list[str]) -> list[tuple[str, str]]:
    """Map chain keys to (chain, absolute_url) start pages."""
    pairs: list[tuple[str, str]] = []
    for chain in chains:
        key = chain.strip().casefold()
        paths = BROSHURA_CHAIN_START_PATHS.get(key)
        if not paths:
            continue
        for path in paths:
            url = BROSHURA_BASE_URL.rstrip("/") + path
            pairs.append((key, url))
    return pairs


def default_chains() -> list[str]:
    """Default supermarket chain keys for grocery ingest."""
    return list(BROSHURA_DEFAULT_CHAINS)


def filter_chains_for_grocery(chains: list[str], grocery_only: bool) -> list[str]:
    """When food-only mode, keep supermarket hubs only.

    Multi-domain mode keeps all hubs (tech, DIY, home, food, industry pages).
    """
    if not grocery_only:
        return list(chains)
    food_keys = {
        "kaufland",
        "lidl",
        "billa",
        "fantastico",
        "tmarket",
        "hit",
        "cba",
    }
    filtered = [chain for chain in chains if chain.strip().casefold() in food_keys]
    return filtered if filtered else list(chains)


def filter_chains_for_electronics(
    chains: list[str],
    electronics_only: bool,
) -> list[str]:
    """When electronics-only, keep Technopolis/Zora/Technomarket/… hubs."""
    if not electronics_only:
        return list(chains)
    tech_keys = {key.casefold() for key in BROSHURA_ELECTRONICS_CHAINS}
    filtered = [chain for chain in chains if chain.strip().casefold() in tech_keys]
    return filtered if filtered else list(BROSHURA_ELECTRONICS_CHAINS)


def discover_limit(max_products: int, oversample: int = INGEST_DISCOVER_OVERSAMPLE) -> int:
    """How many product IDs to collect before grocery fetch filtering."""
    factor = max(1, oversample)
    return max(max_products, max_products * factor)


def discover_product_ids(
    client: httpx.Client,
    chains: list[str],
    max_products: int,
    delay_ms: int,
    *,
    use_sitemap: bool = True,
    use_rss: bool = True,
    use_search_seeds: bool = False,
    seed_queries: list[str] | None = None,
    grocery_only: bool = True,
    electronics_only: bool = False,
    oversample: int = INGEST_DISCOVER_OVERSAMPLE,
) -> tuple[list[str], list[str], dict[str, int]]:
    """Collect product IDs from sitemap, RSS, chain hubs, and optional search.

    Returns (product_ids, errors, source_counts).
    Order:
      grocery_only / electronics_only: hubs → search seeds → RSS → sitemap
      multi-domain: hubs → RSS → sitemap → search seeds
    """
    errors: list[str] = []
    ordered_ids: list[str] = []
    seen: set[str] = set()
    source_counts: dict[str, int] = {
        "hubs": 0,
        "rss": 0,
        "sitemap": 0,
        "search": 0,
    }
    # Oversample discovery for both food-only and multi-domain runs
    limit = discover_limit(max_products, oversample=oversample)
    base_chains = chains if chains else (
        list(BROSHURA_ELECTRONICS_CHAINS) if electronics_only else default_chains()
    )
    chain_list = filter_chains_for_grocery(
        base_chains,
        grocery_only=grocery_only and not electronics_only,
    )
    chain_list = filter_chains_for_electronics(
        chain_list,
        electronics_only=electronics_only,
    )

    def add_ids(ids: list[str], source_key: str) -> None:
        for product_id in ids:
            if product_id in seen:
                continue
            seen.add(product_id)
            ordered_ids.append(product_id)
            source_counts[source_key] = source_counts.get(source_key, 0) + 1
            if len(ordered_ids) >= limit:
                return

    start_pages = resolve_chain_paths(chain_list)
    if not start_pages and not (use_sitemap or use_rss or use_search_seeds):
        errors.append(f"No start paths for chains: {chain_list}")
        return [], errors, source_counts

    def discover_search_seeds() -> None:
        """Keyword search — must run before RSS fills the budget."""
        if not use_search_seeds or len(ordered_ids) >= limit:
            return
        if seed_queries is not None:
            queries = list(seed_queries)
        elif electronics_only:
            queries = list(BROSHURA_ELECTRONICS_SEED_QUERIES)
        else:
            queries = list(BROSHURA_GROCERY_SEED_QUERIES)
        # Free-tier growth: unmatched shopper queries → extra search seeds
        try:
            from bg_brochure.catalog.seeds import load_extra_search_seeds

            for extra in load_extra_search_seeds():
                if extra not in queries:
                    queries.append(extra)
        except Exception:
            pass
        for index, query in enumerate(queries):
            if len(ordered_ids) >= limit:
                break
            polite_delay(delay_ms)
            search_url = (
                f"{BROSHURA_BASE_URL.rstrip('/')}/search?q={quote(query)}"
            )
            try:
                html = fetch_text(client, search_url)
            except Exception as error:
                errors.append(f"discover search {query!r}: {error}")
                continue
            add_ids(product_ids_from_html(html), "search")

    for index, (chain, url) in enumerate(start_pages):
        if len(ordered_ids) >= limit:
            break
        if index > 0:
            polite_delay(delay_ms)
        try:
            html = fetch_text(client, url)
        except Exception as error:
            errors.append(f"discover hub {chain} {url}: {error}")
            continue
        add_ids(product_ids_from_html(html), "hubs")

    # Grocery/tech seeds: search after hubs, before noisy RSS/sitemap flood.
    # Otherwise oversample fills from RSS and search never runs (search:0).
    if grocery_only or electronics_only:
        discover_search_seeds()

    if use_rss and len(ordered_ids) < limit:
        rss_url = BROSHURA_BASE_URL.rstrip("/") + BROSHURA_UPDATE_RSS_PATH
        polite_delay(delay_ms)
        try:
            rss_xml = fetch_text(client, rss_url)
            add_ids(product_ids_from_html(rss_xml), "rss")
        except Exception as error:
            errors.append(f"discover rss {rss_url}: {error}")

    if use_sitemap and len(ordered_ids) < limit:
        polite_delay(delay_ms)
        try:
            sitemap_ids = product_ids_from_sitemaps(client, delay_ms=delay_ms)
            add_ids(sitemap_ids, "sitemap")
        except Exception as error:
            errors.append(f"discover sitemap: {error}")

    # Multi-domain mode: search last (only if budget remains).
    if not grocery_only:
        discover_search_seeds()

    return ordered_ids[:limit], errors, source_counts


def product_ids_from_sitemaps(
    client: httpx.Client,
    delay_ms: int = 0,
    max_child_sitemaps: int = 5,
) -> list[str]:
    """Walk product sitemap index → child sitemaps → product URLs."""
    index_url = BROSHURA_BASE_URL.rstrip("/") + BROSHURA_PRODUCT_SITEMAP_INDEX
    index_xml = fetch_text(client, index_url)
    child_urls = _SITEMAP_LOC_PATTERN.findall(index_xml)
    direct = product_ids_from_html(index_xml)
    ordered: list[str] = []
    seen: set[str] = set()
    for product_id in direct:
        if product_id not in seen:
            seen.add(product_id)
            ordered.append(product_id)

    for index, child_url in enumerate(child_urls[:max_child_sitemaps]):
        if index > 0 and delay_ms:
            polite_delay(delay_ms)
        try:
            child_xml = fetch_text(client, child_url)
        except Exception:
            continue
        for product_id in product_ids_from_html(child_xml):
            if product_id in seen:
                continue
            seen.add(product_id)
            ordered.append(product_id)
    return ordered


def product_page_url(product_id: str) -> str:
    """Absolute product page URL for an ID."""
    return f"{BROSHURA_BASE_URL.rstrip('/')}/p/{product_id}"
