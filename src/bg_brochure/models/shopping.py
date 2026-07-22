"""Shopping-list item models."""

from __future__ import annotations

from dataclasses import dataclass

from bg_brochure.constants import DEFAULT_ITEM_QUANTITY


@dataclass(frozen=True, slots=True)
class ShoppingItem:
    """One line on a confirmed shopping list.

    Attributes:
        name: Product label as confirmed by the user (e.g. \"мляко\").
        quantity: How much the user wants, in ``preferred_unit`` when set,
            otherwise interpreted as a package count.
        preferred_unit: Optional unit token (\"kg\", \"l\", \"pcs\", \"pack\").
        max_price_bgn: Optional budget cap for the package price.
        min_inches: Optional minimum diagonal (TV / monitor) in inches.
    """

    name: str
    quantity: float = DEFAULT_ITEM_QUANTITY
    preferred_unit: str | None = None
    max_price_bgn: float | None = None
    min_inches: int | None = None
    preferred_brand: str | None = None
