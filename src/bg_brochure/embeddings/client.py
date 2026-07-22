"""Resolve embedding backend and embed product-name texts."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass

from bg_brochure.constants import (
    DEFAULT_EMBED_BACKEND,
    DEFAULT_LOCAL_EMBED_MODEL,
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_EMBED_MODEL,
    EMBED_BACKEND_AUTO,
    EMBED_BACKEND_LOCAL,
    EMBED_BACKEND_OLLAMA,
    ENV_EMBED_BACKEND,
    ENV_EMBED_MODEL,
    ENV_OLLAMA_BASE_URL,
)
from bg_brochure.embeddings.local_backend import embed_texts_local
from bg_brochure.embeddings.ollama_backend import (
    embed_texts_ollama,
    ollama_embeddings_available,
)
from bg_brochure.embeddings.server_backend import (
    EmbedServerError,
    embed_server_available,
    embed_texts_via_server,
    get_embed_server_url,
)

# Avoid probing Ollama on every CLI process when PC is offline (slow timeouts)
_OLLAMA_PROBE_CACHE: dict[str, tuple[float, bool]] = {}
_OLLAMA_PROBE_TTL_SECONDS = 120.0
EMBED_BACKEND_SERVER = "server"


@dataclass(frozen=True, slots=True)
class EmbedBackendInfo:
    """Which backend/model produced embeddings."""

    backend: str
    model: str
    base_url: str | None = None


def get_ollama_base_url() -> str:
    """Ollama base URL from env or default."""
    return os.environ.get(ENV_OLLAMA_BASE_URL, DEFAULT_OLLAMA_BASE_URL).strip()


def get_configured_backend_name() -> str:
    """Backend selection: auto | ollama | local | server."""
    raw = os.environ.get(ENV_EMBED_BACKEND, DEFAULT_EMBED_BACKEND).strip().casefold()
    if raw in {
        EMBED_BACKEND_AUTO,
        EMBED_BACKEND_OLLAMA,
        EMBED_BACKEND_LOCAL,
        EMBED_BACKEND_SERVER,
    }:
        return raw
    return DEFAULT_EMBED_BACKEND


def _cached_ollama_available(ollama_url: str, ollama_model: str) -> bool:
    """Probe Ollama at most once per TTL window (positive or negative)."""
    cache_key = f"{ollama_url}|{ollama_model}"
    now = time.monotonic()
    cached = _OLLAMA_PROBE_CACHE.get(cache_key)
    if cached is not None and (now - cached[0]) < _OLLAMA_PROBE_TTL_SECONDS:
        return cached[1]
    ok = ollama_embeddings_available(base_url=ollama_url, model=ollama_model)
    _OLLAMA_PROBE_CACHE[cache_key] = (now, ok)
    return ok


def resolve_embed_backend(
    preferred: str | None = None,
) -> EmbedBackendInfo:
    """Pick server, ollama, or local backend according to preference/availability."""
    choice = (preferred or get_configured_backend_name()).casefold()
    ollama_url = get_ollama_base_url()
    ollama_model = os.environ.get(
        ENV_EMBED_MODEL, DEFAULT_OLLAMA_EMBED_MODEL
    ).strip() or DEFAULT_OLLAMA_EMBED_MODEL
    server_url = get_embed_server_url()

    # Warm HTTP server first when configured (skips ST reload per CLI process)
    if choice in {EMBED_BACKEND_AUTO, EMBED_BACKEND_SERVER, EMBED_BACKEND_LOCAL}:
        if server_url and embed_server_available(server_url):
            return EmbedBackendInfo(
                backend=EMBED_BACKEND_SERVER,
                model=DEFAULT_LOCAL_EMBED_MODEL,
                base_url=server_url,
            )

    if choice == EMBED_BACKEND_LOCAL:
        return EmbedBackendInfo(backend=EMBED_BACKEND_LOCAL, model=DEFAULT_LOCAL_EMBED_MODEL)

    if choice == EMBED_BACKEND_OLLAMA:
        return EmbedBackendInfo(
            backend=EMBED_BACKEND_OLLAMA,
            model=ollama_model,
            base_url=ollama_url,
        )

    if choice == EMBED_BACKEND_SERVER:
        # Explicit server requested but down — fall back to local process load
        return EmbedBackendInfo(backend=EMBED_BACKEND_LOCAL, model=DEFAULT_LOCAL_EMBED_MODEL)

    # auto: try ollama (cached probe), else local
    if _cached_ollama_available(ollama_url, ollama_model):
        return EmbedBackendInfo(
            backend=EMBED_BACKEND_OLLAMA,
            model=ollama_model,
            base_url=ollama_url,
        )
    return EmbedBackendInfo(backend=EMBED_BACKEND_LOCAL, model=DEFAULT_LOCAL_EMBED_MODEL)


def embed_texts(
    texts: list[str],
    preferred_backend: str | None = None,
) -> tuple[list[list[float]], EmbedBackendInfo]:
    """Embed texts; return (vectors, backend_info)."""
    info = resolve_embed_backend(preferred_backend)
    if info.backend == EMBED_BACKEND_SERVER:
        try:
            vectors = embed_texts_via_server(
                texts,
                base_url=info.base_url or "",
                model=info.model,
            )
            return vectors, info
        except EmbedServerError:
            # Fall through to local load if server dies mid-request
            vectors = embed_texts_local(texts, model_name=DEFAULT_LOCAL_EMBED_MODEL)
            return vectors, EmbedBackendInfo(
                backend=EMBED_BACKEND_LOCAL, model=DEFAULT_LOCAL_EMBED_MODEL
            )
    if info.backend == EMBED_BACKEND_OLLAMA:
        vectors = embed_texts_ollama(
            texts,
            base_url=info.base_url or DEFAULT_OLLAMA_BASE_URL,
            model=info.model,
        )
        return vectors, info
    vectors = embed_texts_local(texts, model_name=info.model)
    return vectors, info
