"""HTTP client for a warm local embed server (avoids ST reload per process)."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from bg_brochure.constants import DEFAULT_LOCAL_EMBED_MODEL
from bg_brochure.embeddings.normalize import ensure_valid_normalized

ENV_EMBED_SERVER_URL = "BG_BROCHURE_EMBED_URL"
DEFAULT_EMBED_SERVER_URL = "http://127.0.0.1:8765"
EMBED_SERVER_TIMEOUT_SECONDS = 30.0


class EmbedServerError(RuntimeError):
    """Raised when the embed server is unreachable or returns bad data."""


def get_embed_server_url() -> str | None:
    """Configured embed server base URL, or None if disabled.

    Empty env → default localhost warm server (used when /health is up).
    Set BG_BROCHURE_EMBED_URL=off to force in-process loading only.
    """
    raw = os.environ.get(ENV_EMBED_SERVER_URL, "").strip()
    if raw.casefold() in {"0", "off", "false", "none"}:
        return None
    if not raw:
        return DEFAULT_EMBED_SERVER_URL
    return raw.rstrip("/")


def embed_texts_via_server(
    texts: list[str],
    base_url: str,
    model: str = DEFAULT_LOCAL_EMBED_MODEL,
) -> list[list[float]]:
    """POST texts to a warm embed server; return L2-normalized vectors."""
    if not texts:
        return []
    endpoint = base_url.rstrip("/") + "/embed"
    payload = json.dumps({"texts": texts, "model": model}).encode("utf-8")
    request = urllib.request.Request(
        endpoint,
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(
            request, timeout=EMBED_SERVER_TIMEOUT_SECONDS
        ) as response:
            body: dict[str, Any] = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise EmbedServerError(
            f"Embed server HTTP {error.code}: {detail}"
        ) from error
    except urllib.error.URLError as error:
        raise EmbedServerError(
            f"Embed server network error: {error.reason}"
        ) from error
    except json.JSONDecodeError as error:
        raise EmbedServerError("Embed server returned non-JSON") from error

    vectors_raw = body.get("vectors")
    if not isinstance(vectors_raw, list) or len(vectors_raw) != len(texts):
        raise EmbedServerError("Embed server returned invalid vectors payload")
    return [ensure_valid_normalized([float(x) for x in row]) for row in vectors_raw]


def embed_server_available(base_url: str | None = None) -> bool:
    """True if /health responds OK."""
    url = (base_url or get_embed_server_url() or "").rstrip("/")
    if not url:
        return False
    try:
        with urllib.request.urlopen(url + "/health", timeout=1.5) as response:
            return 200 <= response.status < 300
    except Exception:
        return False
