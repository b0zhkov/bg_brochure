"""Local sentence-transformers backend (768-d multilingual)."""

from __future__ import annotations

from bg_brochure.constants import DEFAULT_LOCAL_EMBED_MODEL, EMBED_BATCH_SIZE
from bg_brochure.embeddings.normalize import ensure_valid_normalized

_MODEL_CACHE: dict[str, object] = {}


class LocalEmbeddingError(RuntimeError):
    """Raised when the local embedding model cannot run."""


def get_local_model(model_name: str = DEFAULT_LOCAL_EMBED_MODEL) -> object:
    """Load and cache a SentenceTransformer model."""
    if model_name in _MODEL_CACHE:
        return _MODEL_CACHE[model_name]
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as error:
        raise LocalEmbeddingError(
            "sentence-transformers is not installed; "
            "pip install -r requirements.txt"
        ) from error
    model = SentenceTransformer(model_name)
    _MODEL_CACHE[model_name] = model
    return model


def embed_texts_local(
    texts: list[str],
    model_name: str = DEFAULT_LOCAL_EMBED_MODEL,
    batch_size: int = EMBED_BATCH_SIZE,
) -> list[list[float]]:
    """Embed texts with a local multilingual model; L2-normalize each vector."""
    if not texts:
        return []
    model = get_local_model(model_name)
    try:
        matrix = model.encode(
            texts,
            batch_size=batch_size,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
    except Exception as error:
        raise LocalEmbeddingError(f"Local embedding failed: {error}") from error

    vectors: list[list[float]] = []
    for row in matrix:
        raw = [float(value) for value in row.tolist()]
        vectors.append(ensure_valid_normalized(raw))
    return vectors
