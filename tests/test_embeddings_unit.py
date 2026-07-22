"""Unit tests for embedding helpers (no model download)."""

from __future__ import annotations

import pytest

from bg_brochure.constants import EMBEDDING_DIMENSIONS
from bg_brochure.embeddings.normalize import (
    EmbeddingDimensionError,
    ensure_valid_normalized,
    l2_normalize,
    validate_embedding_dimension,
)


def test_validate_embedding_dimension_ok() -> None:
    vector = [0.1] * EMBEDDING_DIMENSIONS
    validate_embedding_dimension(vector)


def test_validate_embedding_dimension_rejects_wrong_size() -> None:
    with pytest.raises(EmbeddingDimensionError):
        validate_embedding_dimension([0.1, 0.2, 0.3])


def test_l2_normalize_unit_length() -> None:
    vector = [3.0, 4.0] + [0.0] * (EMBEDDING_DIMENSIONS - 2)
    normalized = l2_normalize(vector)
    length = sum(value * value for value in normalized) ** 0.5
    assert length == pytest.approx(1.0)


def test_ensure_valid_normalized() -> None:
    vector = [1.0] * EMBEDDING_DIMENSIONS
    result = ensure_valid_normalized(vector)
    assert len(result) == EMBEDDING_DIMENSIONS
