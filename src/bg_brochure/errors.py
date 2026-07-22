"""Domain-specific errors for ranking and unit conversion."""


class RankingError(Exception):
    """Base error for the ranking package."""


class UnknownUnitError(RankingError):
    """Raised when a unit token cannot be mapped to a supported base unit."""


class IncompatibleUnitError(RankingError):
    """Raised when a shopping quantity unit cannot convert to an offer unit."""


class InvalidUnitMetricError(RankingError):
    """Raised when a free-text unit metric string cannot be parsed."""
