"""Ollama /api/embeddings backend (nomic-embed-text, 768-d)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from bg_brochure.constants import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_EMBED_MODEL,
    OLLAMA_EMBED_TIMEOUT_SECONDS,
)
from bg_brochure.embeddings.normalize import ensure_valid_normalized


class OllamaEmbeddingError(RuntimeError):
    """Raised when the Ollama embeddings API fails."""


def embed_texts_ollama(
    texts: list[str],
    base_url: str = DEFAULT_OLLAMA_BASE_URL,
    model: str = DEFAULT_OLLAMA_EMBED_MODEL,
) -> list[list[float]]:
    """Embed each text via Ollama; return L2-normalized 768-d vectors."""
    vectors: list[list[float]] = []
    for text in texts:
        raw = request_ollama_embedding(
            text=text,
            base_url=base_url,
            model=model,
        )
        vectors.append(ensure_valid_normalized(raw))
    return vectors


def request_ollama_embedding(
    text: str,
    base_url: str,
    model: str,
) -> list[float]:
    """POST one prompt to Ollama embeddings and return the raw vector."""
    endpoint = base_url.rstrip("/") + "/api/embeddings"
    payload = json.dumps({"model": model, "prompt": text}).encode("utf-8")
    request = urllib.request.Request(
        endpoint,
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(
            request, timeout=OLLAMA_EMBED_TIMEOUT_SECONDS
        ) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise OllamaEmbeddingError(
            f"Ollama embeddings HTTP {error.code}: {detail}"
        ) from error
    except urllib.error.URLError as error:
        raise OllamaEmbeddingError(
            f"Ollama embeddings network error: {error.reason}"
        ) from error
    except json.JSONDecodeError as error:
        raise OllamaEmbeddingError("Ollama embeddings returned non-JSON") from error

    return extract_embedding_vector(body)


def extract_embedding_vector(body: dict[str, Any]) -> list[float]:
    """Pull the embedding list from an Ollama response body."""
    embedding = body.get("embedding")
    if not isinstance(embedding, list) or not embedding:
        raise OllamaEmbeddingError("Ollama response missing embedding list")
    return [float(value) for value in embedding]


def ollama_embeddings_available(
    base_url: str = DEFAULT_OLLAMA_BASE_URL,
    model: str = DEFAULT_OLLAMA_EMBED_MODEL,
) -> bool:
    """Return True if a short probe embedding succeeds."""
    try:
        embed_texts_ollama(["probe"], base_url=base_url, model=model)
        return True
    except (OllamaEmbeddingError, ValueError):
        return False
