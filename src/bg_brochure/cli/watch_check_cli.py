"""CLI: nightly scan of every peer's price watches.

For each watch (session/store.py grocery-watches/{peer}.json):
  - threshold watches (max_price_bgn set) alert when the current best price
    drops to/under that threshold and differs from the last-notified price;
  - auto watches (max_price_bgn is null) alert on a genuine new low against
    the trailing WATCH_HISTORY_WINDOW_DAYS window in price_history.

Alerts are pushed via `openclaw message send` (the same mechanism
deploy/alert-on-failure.sh uses for ops alerts) and last_notified_price/
last_notified_at are updated so a steady price doesn't re-alert every night.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bg_brochure.cli.common import (
    default_format,
    exit_code_for_error,
    success_code,
    write_error_json,
    write_json,
)
from bg_brochure.config import PROJECT_ROOT
from bg_brochure.constants import (
    FORMAT_JSON,
    FORMAT_TEXT,
    WATCH_CHECK_REPORT_RELATIVE_PATH,
    WATCH_MIN_DROP_FRACTION,
)
from bg_brochure.db.connection import connection_context
from bg_brochure.db.migrate import apply_all_migrations
from bg_brochure.db.price_history import rolling_min_price
from bg_brochure.db.search import search_catalog_for_list
from bg_brochure.geo.availability import filter_offers_for_city
from bg_brochure.models.shopping import ShoppingItem
from bg_brochure.ranking.rank import rank_stores
from bg_brochure.session.store import (
    DEFAULT_MEMORY_ROOT,
    DEFAULT_WATCHES_DIRNAME,
    load_watches,
    save_watch,
)


def build_parser() -> argparse.ArgumentParser:
    """Create the watch-check CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-watch-check",
        description=(
            "Scan every peer's price watches; send a Telegram alert via "
            "`openclaw message send` when a threshold is hit or a watched "
            "product hits a new rolling-window low."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Evaluate watches without sending alerts or updating last-notified state.",
    )
    parser.add_argument(
        "--memory-root",
        type=str,
        default=None,
        help="Root containing grocery-watches/ (default: OpenClaw memory).",
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
        help="Output format (default: json).",
    )
    parser.add_argument(
        "--pretty",
        action="store_true",
        help="Pretty-print JSON output.",
    )
    return parser


def _format_alert_message(
    *,
    product_query: str,
    price_bgn: float,
    store_brand: str,
    city: str | None,
) -> str:
    where = f" в {city}" if city else ""
    return (
        f"\U0001f4b0 «{product_query}»: {price_bgn:.2f} лв в {store_brand}{where}.\n"
        "«спри да следиш ...» ако не искаш повече известия за това."
    )


def _send_telegram_alert(peer_id: str, message: str) -> tuple[bool, str | None]:
    """Push one Telegram message via `openclaw message send`.

    Mirrors deploy/alert-on-failure.sh's call; a delivery failure is logged
    into the run report, never raised — one bad send shouldn't abort the
    rest of the nightly scan.
    """
    try:
        result = subprocess.run(
            [
                "openclaw",
                "message",
                "send",
                "--channel",
                "telegram",
                "--target",
                peer_id,
                "--message",
                message,
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return False, str(error)[:300]
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or f"exit={result.returncode}").strip()
        return False, detail[:300]
    return True, None


def _evaluate_watch(connection: Any, *, entry: dict[str, Any]) -> dict[str, Any]:
    """Look up current best price and (for auto-mode watches) rolling min.

    Never raises for a single bad/unmatched watch — errors are folded into
    the returned dict so one broken entry doesn't abort the whole run.
    """
    product_query = str(entry.get("product_query") or "").strip()
    city = entry.get("city")
    result: dict[str, Any] = {
        "product_query": product_query,
        "current_price_bgn": None,
        "current_store_brand": None,
        "rolling_min_bgn": None,
        "error": None,
    }
    if not product_query:
        result["error"] = "empty product_query"
        return result
    try:
        item = ShoppingItem(name=product_query)
        catalog = search_catalog_for_list(connection, [item], city=city)
        offers = filter_offers_for_city(catalog.offers, city)
        ranking = rank_stores([item], offers, catalog.baselines)
        if ranking.ranked_baskets:
            best = ranking.ranked_baskets[0]
            result["current_price_bgn"] = best.total_bgn
            result["current_store_brand"] = best.store_brand
        if entry.get("max_price_bgn") is None:
            result["rolling_min_bgn"] = rolling_min_price(connection, product_query)
    except Exception as error:  # noqa: BLE001 - isolate one bad watch from the run
        result["error"] = str(error)[:300]
    return result


def _watch_is_triggered(
    *,
    entry: dict[str, Any],
    current_price: float,
    rolling_min: float | None,
) -> bool:
    """Threshold mode: price at/under the cap and different from last alert.
    Auto mode: a genuine new low, at least WATCH_MIN_DROP_FRACTION below the
    last-notified price (or never notified before)."""
    max_price_bgn = entry.get("max_price_bgn")
    last_notified = entry.get("last_notified_price")
    if max_price_bgn is not None:
        return current_price <= float(max_price_bgn) and (
            last_notified is None or current_price != float(last_notified)
        )
    is_new_low = rolling_min is None or current_price < rolling_min
    dropped_enough = last_notified is None or current_price <= float(last_notified) * (
        1.0 - WATCH_MIN_DROP_FRACTION
    )
    return is_new_low and dropped_enough


def default_report_path() -> Path:
    """Project-relative path for the last watch-check report."""
    return PROJECT_ROOT / WATCH_CHECK_REPORT_RELATIVE_PATH


def write_watch_check_report(payload: dict[str, Any], path: Path | None = None) -> Path:
    """Write the watch-check report JSON; return the path written."""
    target = path if path is not None else default_report_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def run_watch_check_cli(argv: list[str] | None = None) -> int:
    """Scan every peer's watches, alert on triggers, write a run report."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        memory_root = Path(args.memory_root) if args.memory_root else DEFAULT_MEMORY_ROOT
        watches_dir = memory_root / DEFAULT_WATCHES_DIRNAME
        watch_files = sorted(watches_dir.glob("*.json")) if watches_dir.is_dir() else []

        peers_scanned = 0
        watches_scanned = 0
        alerts_sent = 0
        errors: list[str] = []

        with connection_context() as connection:
            apply_all_migrations(connection)
            for watch_file in watch_files:
                peer_id = watch_file.stem
                peers_scanned += 1
                document = load_watches(watch_file)
                watches: dict[str, Any] = document.get("watches", {})
                for key, entry in watches.items():
                    watches_scanned += 1
                    evaluation = _evaluate_watch(connection, entry=entry)
                    if evaluation["error"]:
                        errors.append(f"{peer_id}/{key}: {evaluation['error']}")
                        continue
                    current_price = evaluation["current_price_bgn"]
                    if current_price is None:
                        continue

                    if not _watch_is_triggered(
                        entry=entry,
                        current_price=current_price,
                        rolling_min=evaluation["rolling_min_bgn"],
                    ):
                        continue

                    if args.dry_run:
                        alerts_sent += 1
                        continue

                    message = _format_alert_message(
                        product_query=evaluation["product_query"],
                        price_bgn=current_price,
                        store_brand=evaluation["current_store_brand"] or "?",
                        city=entry.get("city"),
                    )
                    sent, send_error = _send_telegram_alert(peer_id, message)
                    if send_error:
                        errors.append(f"{peer_id}/{key}: telegram send failed: {send_error}")
                    if sent:
                        alerts_sent += 1
                        save_watch(
                            watch_file,
                            name=entry.get("display_name") or key,
                            last_notified_price=current_price,
                            last_notified_at=datetime.now(timezone.utc).isoformat(),
                        )

        payload = {
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "dry_run": args.dry_run,
            "peers_scanned": peers_scanned,
            "watches_scanned": watches_scanned,
            "alerts_sent": alerts_sent,
            "errors": errors,
        }
        write_watch_check_report(payload)

        if args.format == FORMAT_TEXT:
            sys.stdout.write(
                f"peers={peers_scanned} watches={watches_scanned} "
                f"alerts={alerts_sent} errors={len(errors)}"
                + (" (dry-run)" if args.dry_run else "")
            )
            sys.stdout.write("\n")
        else:
            write_json(payload, sys.stdout, pretty=args.pretty)
        return success_code()
    except Exception as error:
        write_error_json(error)
        return exit_code_for_error(error)


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_watch_check_cli())


if __name__ == "__main__":
    main()
