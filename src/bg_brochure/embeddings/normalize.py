"""Vector validation and L2 normalization helpers."""

from __future__ import annotations

import math

from bg_brochure.constants import EMBEDDING_DIMENSIONS, ZERO_QUANTITY


class EmbeddingDimensionError(ValueError):
    """Raised when an embedding length does not match the schema dimension."""


def validate_embedding_dimension(
    vector: list[float],
    expected: int = EMBEDDING_DIMENSIONS,
) -> None:
    """Ensure vector length matches product_vector column size."""
    if len(vector) != expected:
        raise EmbeddingDimensionError(
            f"Expected embedding length {expected}, got {len(vector)}"
        )


def l2_normalize(vector: list[float]) -> list[float]:
    """Return an L2-normalized copy of the vector (unit length)."""
    squared_sum = sum(value * value for value in vector)
    if squared_sum <= ZERO_QUANTITY:
        raise ValueError("Cannot L2-normalize a zero vector")
    norm = math.sqrt(squared_sum)
    return [value / norm for value in vector]


def ensure_valid_normalized(
    vector: list[float],
    expected: int = EMBEDDING_DIMENSIONS,
) -> list[float]:
    """Validate dimension then L2-normalize for cosine distance."""
    validate_embedding_dimension(vector, expected=expected)
    return l2_normalize(vector)
