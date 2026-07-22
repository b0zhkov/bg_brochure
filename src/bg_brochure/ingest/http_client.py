"""Shared HTTP client settings for ingest (httpx, single-threaded)."""

from __future__ import annotations

import time

import httpx

from bg_brochure.constants import (
    INGEST_DEFAULT_DELAY_MS,
    INGEST_HTTP_RETRIES,
    INGEST_HTTP_RETRY_BACKOFF_MS,
    INGEST_HTTP_TIMEOUT_SECONDS,
    INGEST_USER_AGENT,
)


def build_http_client(timeout_seconds: float = INGEST_HTTP_TIMEOUT_SECONDS) -> httpx.Client:
    """Create a configured httpx client for brochure HTML fetch."""
    headers = {
        "User-Agent": INGEST_USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "bg-BG,bg;q=0.9,en;q=0.8",
    }
    return httpx.Client(
        headers=headers,
        timeout=timeout_seconds,
        follow_redirects=True,
    )


def fetch_text(
    client: httpx.Client,
    url: str,
    *,
    retries: int = INGEST_HTTP_RETRIES,
    backoff_ms: int = INGEST_HTTP_RETRY_BACKOFF_MS,
) -> str:
    """GET a URL and return response text; retries transient failures."""
    last_error: Exception | None = None
    attempts = max(1, retries)
    for attempt in range(attempts):
        try:
            response = client.get(url)
            # Retry rate-limits and gateway blips
            if response.status_code in {429, 502, 503, 504} and attempt + 1 < attempts:
                polite_delay(backoff_ms * (attempt + 1))
                continue
            response.raise_for_status()
            return response.text
        except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as error:
            last_error = error
            if attempt + 1 >= attempts:
                break
            polite_delay(backoff_ms * (attempt + 1))
    assert last_error is not None
    raise last_error


def polite_delay(delay_ms: int = INGEST_DEFAULT_DELAY_MS) -> None:
    """Sleep between requests to avoid hammering the site."""
    if delay_ms <= 0:
        return
    time.sleep(delay_ms / 1000.0)
