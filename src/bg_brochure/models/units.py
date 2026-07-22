"""Unit-parsing result models."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ParsedUnit:
    """Structured result of parsing a free-text unit metric string."""

    amount: float
    unit_token: str
    base_amount: float
    base_unit: str


@dataclass(frozen=True, slots=True)
class UnitPrice:
    """Price expressed per canonical base unit."""

    price_per_base_unit_bgn: float
    base_unit: str
    package_base_amount: float
