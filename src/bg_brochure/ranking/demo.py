"""CLI demo: rank stores for the sample shopping list fixture."""

from __future__ import annotations

from bg_brochure.constants import DEFAULT_CURRENCY_CODE, DEFAULT_TOP_N
from bg_brochure.models.results import StoreBasketTotal, StoreRankingResult
from bg_brochure.ranking.fixtures_loader import load_sample_catalog
from bg_brochure.ranking.rank import rank_stores


def format_money_bgn(amount: float, currency_code: str = DEFAULT_CURRENCY_CODE) -> str:
    """Format a BGN amount with two decimal places."""
    return f"{amount:.2f} {currency_code}"


def format_basket_summary(rank_index: int, basket: StoreBasketTotal) -> str:
    """One-line summary for a ranked store basket."""
    coverage_label = "complete" if basket.is_complete else "incomplete"
    missing_suffix = ""
    if basket.missing_item_names:
        missing_joined = ", ".join(basket.missing_item_names)
        missing_suffix = f" | missing: {missing_joined}"
    return (
        f"  {rank_index}. {basket.store_brand} ({basket.store_id}) — "
        f"{format_money_bgn(basket.total_bgn)} [{coverage_label}]{missing_suffix}"
    )


def format_ranking_report(result: StoreRankingResult) -> str:
    """Build a multi-line human-readable ranking report."""
    lines: list[str] = []
    lines.append("Single-store ranking (fixture demo)")
    lines.append(
        f"Baseline cart total: {format_money_bgn(result.baseline_cart_total_bgn, result.currency_code)}"
    )

    if result.best_store_id is None:
        lines.append("No stores could be ranked.")
        return "\n".join(lines)

    lines.append(
        f"Best store: {result.best_store_brand} ({result.best_store_id}) — "
        f"{format_money_bgn(result.best_total_bgn, result.currency_code)}"
    )
    lines.append(
        f"BGN saved vs baseline: {format_money_bgn(result.savings_bgn, result.currency_code)}"
    )
    lines.append("Ranked stores:")
    for rank_index, basket in enumerate(result.ranked_baskets, start=1):
        lines.append(format_basket_summary(rank_index, basket))
    return "\n".join(lines)


def run_demo(top_n: int = DEFAULT_TOP_N) -> StoreRankingResult:
    """Load fixtures, rank stores, and return the ranking result."""
    shopping_list, offers, baselines = load_sample_catalog()
    return rank_stores(
        shopping_list=shopping_list,
        offers=offers,
        baselines=baselines,
        top_n=top_n,
    )


def main() -> None:
    """Entry point for ``python -m bg_brochure.ranking.demo``."""
    result = run_demo()
    report = format_ranking_report(result)
    print(report)


if __name__ == "__main__":
    main()
