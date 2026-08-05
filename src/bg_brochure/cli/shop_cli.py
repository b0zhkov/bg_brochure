"""CLI: single shopper entry for Telegram (city + confirm + rank + UI).

Designed so the agent can always run one command and paste final_answer /
ui_hints.presentation without freeform invention.

Multi-user: pass --user-id (Telegram peer / chat id). Session and profile are
isolated under memory/grocery-sessions/ and memory/grocery-profiles/.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from bg_brochure.cli.common import (
    default_format,
    exit_code_for_error,
    success_code,
    write_error_json,
    write_json,
)
from bg_brochure.constants import (
    DEFAULT_NEARBY_RADIUS_KM,
    FORMAT_JSON,
    FORMAT_TEXT,
)
from bg_brochure.graph.build import run_shopping_graph
from bg_brochure.graph.normalize_list import normalize_shopping_list
from bg_brochure.graph.ui_hints import (
    CALLBACK_ADD,
    CALLBACK_CANCEL,
    CALLBACK_CONFIRM,
    CALLBACK_CONFIRM_PRODUCT_NO,
    CALLBACK_DIRECTIONS,
    CALLBACK_EDIT,
    CALLBACK_NEED_LOCATION,
    CALLBACK_SPLIT,
    build_ui_hints,
    confirm_buttons,
    format_list_preview_bg,
    presentation_payload,
)
from bg_brochure.logging_util import configure_logging, log_event, timed_operation
from bg_brochure.session.store import (
    DEFAULT_MEMORY_ROOT,
    FeedbackRateLimitExceeded,
    RateLimitExceeded,
    append_spend_entry,
    check_feedback_rate_limit,
    check_rate_limit,
    delete_named_list,
    delete_watch,
    lists_path_for_peer,
    load_lists,
    load_profile,
    load_session,
    load_spend,
    load_watches,
    resolve_paths,
    sanitize_list_name,
    save_named_list,
    save_profile,
    save_session,
    save_watch,
    spend_path_for_peer,
    watches_path_for_peer,
)

DEFAULT_USER_MD = Path.home() / ".openclaw" / "workspace" / "USER.md"
DEFAULT_SESSION_PATH = DEFAULT_MEMORY_ROOT / "grocery-session.json"
CITY_CALLBACK_RE = re.compile(r"^grocery:city:(.+)$", re.IGNORECASE)
CALLBACK_PREFIX_RE = re.compile(
    r"^(?:callback_data:\s*)?(grocery:[^\s]+)\s*$",
    re.IGNORECASE,
)
# «грешна цена мляко в Lidl» / «wrong price: Samsung TV Zora»
WRONG_PRICE_RE = re.compile(
    r"(?is)^\s*(?:"
    r"грешн[а-я]*\s+цен[а-я]*|"
    r"wrong\s+price|"
    r"цена\s+е\s+грешн[а-я]*|"
    r"цена\s+грешн[а-я]*"
    r")\s*[:\-]?\s*(?P<body>.+)?\s*$",
)
STORE_IN_RE = re.compile(
    r"(?is)\s+(?:в|at|@)\s+(?P<store>[\w\-А-Яа-яЁё\"']+)\s*$",
)
# Saved/recurring shopping lists — «запази списъка като Седмична» / «save list Weekly»
SAVE_LIST_RE = re.compile(
    r"(?is)^\s*(?:запази\s+списъ(?:ка|к)|save\s+list)\s*(?:като|as)?\s*[:\-]?\s*(?P<name>.+)?\s*$",
)
# «моят списък Седмична» / «зареди списъка Седмична» / «load list Weekly»
LOAD_LIST_RE = re.compile(
    r"(?is)^\s*(?:мо(?:ят)\s+списък|зареди\s+списъ(?:ка|к)|load\s+list)\s*[:\-]?\s*(?P<name>.+)?\s*$",
)
# Bare «моите списъци» / «list lists» — no name, just enumerate saved lists
LIST_NAMES_RE = re.compile(
    r"(?is)^\s*(?:мои(?:те)?\s+списъци|list\s+lists|/list)\s*$",
)
# «изтрий списъка Седмична» / «delete list Weekly»
DELETE_LIST_RE = re.compile(
    r"(?is)^\s*(?:изтрий\s+списъ(?:ка|к)|delete\s+list)\s*[:\-]?\s*(?P<name>.+)?\s*$",
)
# Price watches — «следи мляко под 3 лв» / «watch milk under 3». The product
# name doubles as the watch's identifying key (no separate user-chosen name,
# unlike saved lists), so «спри да следиш мляко» looks it up the same way.
WATCH_ADD_RE = re.compile(
    r"(?is)^\s*(?:следи|watch)\s+(?P<body>.+)\s*$",
)
# Trailing «под 3 лв» / «under 3» threshold, peeled off WATCH_ADD_RE's body
# the same way STORE_IN_RE peels a trailing store off a wrong-price report.
PRICE_UNDER_RE = re.compile(
    r"(?is)\s+(?:под|for\s+under|under)\s+(?P<price>\d+(?:[.,]\d+)?)\s*(?:лв\.?|bgn)?\s*$",
)
# Bare «моите наблюдения» / «list watches» — enumerate active watches
WATCH_NAMES_RE = re.compile(
    r"(?is)^\s*(?:мои(?:те)?\s+наблюдения|list\s+watches)\s*$",
)
# «спри да следиш мляко» / «unwatch milk» / «stop watching milk»
WATCH_DELETE_RE = re.compile(
    r"(?is)^\s*(?:спри\s+да\s+следиш|unwatch|stop\s+watching)\s*[:\-]?\s*(?P<name>.+)?\s*$",
)
# Restock spend diff — «напазарувах пак от Седмична» / «restock Weekly»
RESTOCK_RE = re.compile(
    r"(?is)^\s*(?:напазарувах(?:\s+пак)?(?:\s+от)?|restock)\s*[:\-]?\s*(?P<name>.+)?\s*$",
)

logger = configure_logging("bg_brochure.shop")


def build_parser() -> argparse.ArgumentParser:
    """Parser for bg-brochure-shop."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-shop",
        description=(
            "Telegram-oriented shopper entry: parse message/callback, "
            "apply saved city, confirm or rank, emit final_answer + presentation."
        ),
    )
    parser.add_argument(
        "--message",
        type=str,
        default="",
        help="User free-text message (shopping question or list).",
    )
    parser.add_argument(
        "--callback",
        type=str,
        default=None,
        help="Telegram callback value, e.g. grocery:confirm or grocery:city:Plovdiv.",
    )
    parser.add_argument("--city", type=str, default=None)
    parser.add_argument("--lat", type=float, default=None)
    parser.add_argument("--lon", type=float, default=None)
    parser.add_argument(
        "--radius-km",
        type=float,
        default=DEFAULT_NEARBY_RADIUS_KM,
    )
    parser.add_argument(
        "--user-id",
        type=str,
        default=None,
        help=(
            "Telegram peer / chat id for isolated session + profile "
            "(recommended for multi-user)."
        ),
    )
    parser.add_argument(
        "--user-md",
        type=str,
        default=str(DEFAULT_USER_MD),
        help=(
            "Legacy USER.md for Default city when no --user-id profile exists. "
            "With --user-id, city is stored in the peer profile (not USER.md)."
        ),
    )
    parser.add_argument(
        "--session-file",
        type=str,
        default=None,
        help=(
            "Override session JSON path. Default: per-peer under "
            "memory/grocery-sessions/ when --user-id is set, else legacy "
            "grocery-session.json."
        ),
    )
    parser.add_argument(
        "--profile-file",
        type=str,
        default=None,
        help="Override profile JSON path (city/lat/lon). Default: per-peer profile.",
    )
    parser.add_argument(
        "--memory-root",
        type=str,
        default=None,
        help="Root for grocery-sessions/ and grocery-profiles/ (default: OpenClaw memory).",
    )
    parser.add_argument(
        "--list-json",
        type=str,
        default=None,
        help="Optional explicit shopping list JSON array.",
    )
    parser.add_argument(
        "--require-city",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Ask city chips when city unknown (default: true).",
    )
    parser.add_argument(
        "--use-vector",
        action="store_true",
        help="Enable vector hybrid search (loads embed model; slower).",
    )
    parser.add_argument(
        "--no-rate-limit",
        action="store_true",
        help="Disable per-user rate limiting for this invocation.",
    )
    parser.add_argument(
        "--write-user-md",
        action=argparse.BooleanOptionalAction,
        default=None,
        help=(
            "Write Default city to USER.md. Default: true only when --user-id "
            "is omitted (legacy single-user)."
        ),
    )
    parser.add_argument(
        "--format",
        choices=(FORMAT_JSON, FORMAT_TEXT),
        default=default_format(),
    )
    parser.add_argument("--pretty", action="store_true")
    return parser


def read_default_city(user_md_path: Path) -> str | None:
    """Parse 'Default city: X' from USER.md when set to a real city."""
    if not user_md_path.is_file():
        return None
    try:
        text = user_md_path.read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(
        r"(?im)^\s*[-*]?\s*\*?\*?Default city\*?\*?\s*:\s*(.+?)\s*$",
        text,
    )
    if not match:
        return None
    value = match.group(1).strip()
    # Ignore placeholders
    low = value.casefold()
    if not value or value.startswith("_") or "none" in low or "ask once" in low:
        return None
    # Strip trailing parenthetical notes
    value = re.split(r"\s+[—–-]\s+", value)[0].strip()
    value = value.strip("*_` ")
    if len(value) < 2:
        return None
    return value


def normalize_callback(raw: str | None) -> str | None:
    """Extract grocery:* callback token from agent/callback text."""
    if not raw:
        return None
    text = raw.strip()
    # Full agent line: callback_data: grocery:confirm
    match = CALLBACK_PREFIX_RE.match(text)
    if match:
        return match.group(1)
    if "grocery:" in text.casefold():
        found = re.search(r"(grocery:[^\s]+)", text, re.IGNORECASE)
        if found:
            return found.group(1)
    return None


def apply_callback(
    callback: str | None,
    *,
    message: str,
    city: str | None,
    shopping_list: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Translate callback into graph kwargs / control flags."""
    result: dict[str, Any] = {
        "message": message,
        "city": city,
        "shopping_list": shopping_list,
        "confirmed": False,
        "mode": None,
        "abort": False,
        "needs_location": False,
        "edit_mode": False,
        "add_mode": False,
        "reenter_product_mode": False,
        "city_set": None,
        "callback": callback,
    }
    if not callback:
        return result

    city_match = CITY_CALLBACK_RE.match(callback)
    if city_match:
        city_token = city_match.group(1).strip()
        if city_token.casefold() == "other":
            result["edit_mode"] = False
            result["city"] = None
            result["force_ask_city"] = True
            return result
        # Normalize known tokens
        mapping = {
            "sofia": "Sofia",
            "plovdiv": "Plovdiv",
            "varna": "Varna",
            "burgas": "Burgas",
        }
        city_name = mapping.get(city_token.casefold(), city_token)
        result["city"] = city_name
        result["city_set"] = city_name
        result["confirmed"] = True  # after city, run rank for simple Qs
        return result

    low = callback.casefold()
    if low == CALLBACK_CONFIRM.casefold():
        result["confirmed"] = True
    elif low == CALLBACK_CANCEL.casefold():
        result["abort"] = True
    elif low == CALLBACK_EDIT.casefold():
        result["edit_mode"] = True
    elif low == CALLBACK_ADD.casefold():
        result["add_mode"] = True
    elif low == CALLBACK_CONFIRM_PRODUCT_NO.casefold():
        result["reenter_product_mode"] = True
    elif low == CALLBACK_SPLIT.casefold():
        result["confirmed"] = True
        result["mode"] = "split"
    elif low in {
        CALLBACK_DIRECTIONS.casefold(),
        CALLBACK_NEED_LOCATION.casefold(),
    }:
        result["needs_location"] = True
        result["confirmed"] = True
    return result


def parse_wrong_price_message(message: str) -> dict[str, str] | None:
    """If message is a wrong-price report, return product/store fragments."""
    text = (message or "").strip()
    if not text:
        return None
    match = WRONG_PRICE_RE.match(text)
    if not match:
        return None
    body = (match.group("body") or "").strip()
    if not body:
        # Allow bare «грешна цена» → use last session product later
        return {"product": "", "store": ""}
    store = ""
    store_match = STORE_IN_RE.search(body)
    if store_match:
        store = store_match.group("store").strip(" .,;")
        body = body[: store_match.start()].strip(" .,;")
    return {"product": body, "store": store}


def write_city_to_user_md(user_md_path: Path, city: str) -> bool:
    """Update Default city line in USER.md; return True if written."""
    if not user_md_path.is_file():
        return False
    try:
        text = user_md_path.read_text(encoding="utf-8")
    except OSError:
        return False
    new_line = f"- **Default city:** {city}"
    if re.search(r"(?im)^\s*[-*]?\s*\*?\*?Default city\*?\*?", text):
        text = re.sub(
            r"(?im)^\s*[-*]?\s*\*?\*?Default city\*?\*?\s*:.*$",
            new_line,
            text,
            count=1,
        )
    else:
        text = text.rstrip() + f"\n\n{new_line}\n"
    try:
        user_md_path.write_text(text, encoding="utf-8")
    except OSError:
        return False
    return True


def _persist_city(
    *,
    city: str,
    peer_id: str | None,
    profile_path: Path | None,
    user_md: Path,
    write_user_md: bool,
    lat: float | None,
    lon: float | None,
) -> None:
    """Save city to peer profile (preferred) and optionally legacy USER.md."""
    from datetime import datetime, timezone

    if profile_path is not None:
        save_profile(
            profile_path,
            {
                "user_id": peer_id,
                "city": city,
                "lat": lat,
                "lon": lon,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
        )
    if write_user_md:
        write_city_to_user_md(user_md, city)


def run_shop_cli(argv: list[str] | None = None) -> int:
    """Parse args, run shop graph, print answer/UI."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        # Import here so vector flag can set env before search modules run
        import os

        if not args.use_vector:
            os.environ.setdefault("BG_BROCHURE_USE_VECTOR", "0")

        from datetime import datetime, timezone

        memory_root = Path(args.memory_root) if args.memory_root else None
        session_path, profile_path, peer_id = resolve_paths(
            user_id=args.user_id,
            session_file=args.session_file,
            profile_file=args.profile_file,
            memory_root=memory_root,
        )
        # Legacy default when neither --user-id nor --session-file
        if args.session_file is None and peer_id is None:
            session_path = DEFAULT_SESSION_PATH

        write_user_md = (
            bool(args.write_user_md)
            if args.write_user_md is not None
            else peer_id is None
        )

        with timed_operation(
            logger,
            "shop",
            user_id=peer_id,
            has_callback=bool(args.callback),
        ) as op:
            try:
                check_rate_limit(
                    profile_path,
                    user_id=peer_id,
                    enabled=not args.no_rate_limit and peer_id is not None,
                )
            except RateLimitExceeded as rl:
                op["outcome"] = "rate_limited"
                payload = {
                    "ok": False,
                    "stage": "rate_limited",
                    "final_answer": (
                        "Твърде много заявки. Изчакай малко и опитай отново "
                        f"(~{int(rl.retry_after_s)}s)."
                    ),
                    "errors": [str(rl)],
                    "user_id": peer_id,
                }
                return emit(payload, args)

            session = load_session(session_path)
            profile = load_profile(profile_path) if profile_path else {}

            message = (args.message or "").strip()
            callback = normalize_callback(args.callback)
            # Allow message that is only a callback
            if not callback:
                callback = normalize_callback(message)

            # Restore context for button taps when agent omits --message
            if callback and not message and not args.list_json:
                message = str(session.get("message") or "").strip()
            shopping_list = None
            if args.list_json:
                shopping_list = json.loads(args.list_json)
                if not isinstance(shopping_list, list):
                    raise ValueError("--list-json must be a JSON array")
            elif callback and session.get("shopping_list"):
                shopping_list = session.get("shopping_list")

            # Admin price paste (operator only) → inbox + ingest
            if message:
                from bg_brochure.catalog.admin_prices import (
                    is_admin_price_message,
                    is_admin_user,
                    write_admin_price_pack,
                )

                if is_admin_price_message(message) and is_admin_user(peer_id):
                    pack = write_admin_price_pack(
                        message,
                        ingest=True,
                        embed=True,
                    )
                    if pack.offers:
                        payload = {
                            "ok": True,
                            "stage": "admin_prices",
                            "final_answer": (
                                f"Админ: записах {pack.parsed_lines} оферти "
                                f"(upserted={pack.upserted})."
                                + (
                                    f"\nФайл: {pack.path}"
                                    if pack.path
                                    else ""
                                )
                            ),
                            "user_id": peer_id,
                            "admin_prices": {
                                "parsed": pack.parsed_lines,
                                "upserted": pack.upserted,
                                "path": pack.path,
                                "errors": pack.errors,
                            },
                        }
                    else:
                        payload = {
                            "ok": False,
                            "stage": "admin_prices",
                            "final_answer": (
                                "Админ цени: не успях да парсна редове.\n"
                                "Формат: `цени:\\nLidl | мляко 1л | 2.19 | 2.49`"
                            ),
                            "user_id": peer_id,
                            "errors": pack.errors,
                        }
                    op["outcome"] = "admin_prices"
                    return emit(payload, args)
                if is_admin_price_message(message) and not is_admin_user(peer_id):
                    payload = {
                        "ok": False,
                        "stage": "admin_prices",
                        "final_answer": (
                            "Само оператор може да качва цени (admin)."
                        ),
                        "user_id": peer_id,
                    }
                    op["outcome"] = "admin_denied"
                    return emit(payload, args)

            # Saved/recurring shopping lists — a session-management action,
            # not a shopping-graph stage, so it's resolved here (same slot
            # as the admin-price/wrong-price short-circuits) rather than in
            # graph/build.py. The "load" branch is the one that falls
            # through instead of returning: it populates `shopping_list` and
            # lets the normal graph invocation below handle it exactly like
            # a freshly typed list, so city-gating and the multi-item
            # confirm stage keep working with no graph changes needed.
            if message and peer_id:
                lists_path = lists_path_for_peer(peer_id, memory_root=memory_root)

                if LIST_NAMES_RE.match(message):
                    document = load_lists(lists_path)
                    names = sorted(
                        str(entry.get("display_name") or key)
                        for key, entry in document.get("lists", {}).items()
                    )
                    if names:
                        listing = "\n".join(
                            f"{i}. {n}" for i, n in enumerate(names, start=1)
                        )
                        final_answer = f"Твоите запазени списъци:\n{listing}"
                    else:
                        final_answer = (
                            "Нямаш запазени списъци още. Запази текущия с "
                            "«запази списъка като <име>»."
                        )
                    payload = {
                        "ok": True,
                        "stage": "list_names",
                        "final_answer": final_answer,
                        "user_id": peer_id,
                    }
                    op["outcome"] = "list_names"
                    return emit(payload, args)

                save_match = SAVE_LIST_RE.match(message)
                if save_match:
                    list_name = (save_match.group("name") or "").strip()
                    current_list = session.get("shopping_list") or []
                    if not list_name:
                        payload = {
                            "ok": False,
                            "stage": "list_save",
                            "final_answer": (
                                "Кажи име за списъка: «запази списъка като <име>»."
                            ),
                            "user_id": peer_id,
                        }
                        op["outcome"] = "list_save_need_name"
                        return emit(payload, args)
                    if not current_list:
                        payload = {
                            "ok": False,
                            "stage": "list_save",
                            "final_answer": (
                                "Нямаш активен списък за запазване все още — "
                                "напиши списък и го потвърди първо."
                            ),
                            "user_id": peer_id,
                        }
                        op["outcome"] = "list_save_empty"
                        return emit(payload, args)
                    saved = save_named_list(
                        lists_path,
                        name=list_name,
                        items=current_list,
                        updated_at=datetime.now(timezone.utc).isoformat(),
                    )
                    if saved:
                        payload = {
                            "ok": True,
                            "stage": "list_saved",
                            "final_answer": (
                                f"Запазих списъка «{list_name}» "
                                f"({len(current_list)} продукта). "
                                f"Кажи «моят списък {list_name}» за да го заредиш пак."
                            ),
                            "user_id": peer_id,
                        }
                        op["outcome"] = "list_saved"
                    else:
                        payload = {
                            "ok": False,
                            "stage": "list_save",
                            "final_answer": "Невалидно име за списък.",
                            "user_id": peer_id,
                        }
                        op["outcome"] = "list_save_invalid_name"
                    return emit(payload, args)

                delete_match = DELETE_LIST_RE.match(message)
                if delete_match:
                    list_name = (delete_match.group("name") or "").strip()
                    if list_name and delete_named_list(lists_path, name=list_name):
                        payload = {
                            "ok": True,
                            "stage": "list_deleted",
                            "final_answer": f"Изтрих списъка «{list_name}».",
                            "user_id": peer_id,
                        }
                        op["outcome"] = "list_deleted"
                    else:
                        payload = {
                            "ok": False,
                            "stage": "list_delete",
                            "final_answer": f"Не намерих списък «{list_name}».",
                            "user_id": peer_id,
                        }
                        op["outcome"] = "list_delete_not_found"
                    return emit(payload, args)

                load_match = LOAD_LIST_RE.match(message)
                if load_match:
                    list_name = (load_match.group("name") or "").strip()
                    key = sanitize_list_name(list_name)
                    entry = load_lists(lists_path).get("lists", {}).get(key or "")
                    if list_name and entry:
                        shopping_list = entry.get("items") or []
                        message = ""
                    else:
                        payload = {
                            "ok": False,
                            "stage": "list_not_found",
                            "final_answer": (
                                f"Не намерих списък «{list_name}». "
                                "Кажи «моите списъци» за да видиш имената."
                            ),
                            "user_id": peer_id,
                        }
                        op["outcome"] = "list_load_not_found"
                        return emit(payload, args)

                # Price watches — same session-management slot as saved
                # lists, but keyed by product query (not a user-chosen name):
                # the actual price lookup happens in the nightly
                # bg-brochure-watch-check job, not here.
                watches_path = watches_path_for_peer(
                    peer_id, memory_root=memory_root
                )

                if WATCH_NAMES_RE.match(message):
                    document = load_watches(watches_path)
                    lines = []
                    for key, entry in sorted(document.get("watches", {}).items()):
                        label = entry.get("display_name") or key
                        max_price = entry.get("max_price_bgn")
                        if max_price is not None:
                            lines.append(f"{label} — под {float(max_price):.2f} лв")
                        else:
                            lines.append(f"{label} — известявам при нов минимум")
                    if lines:
                        final_answer = "Твоите наблюдения:\n" + "\n".join(
                            f"{i}. {line}" for i, line in enumerate(lines, start=1)
                        )
                    else:
                        final_answer = (
                            "Нямаш активни наблюдения. Кажи «следи <продукт> под "
                            "<цена> лв» или «следи <продукт>» за известяване при "
                            "нов минимум."
                        )
                    payload = {
                        "ok": True,
                        "stage": "watch_names",
                        "final_answer": final_answer,
                        "user_id": peer_id,
                    }
                    op["outcome"] = "watch_names"
                    return emit(payload, args)

                watch_delete_match = WATCH_DELETE_RE.match(message)
                if watch_delete_match:
                    watch_query = (watch_delete_match.group("name") or "").strip()
                    if watch_query and delete_watch(watches_path, name=watch_query):
                        payload = {
                            "ok": True,
                            "stage": "watch_deleted",
                            "final_answer": f"Спрях да следя «{watch_query}».",
                            "user_id": peer_id,
                        }
                        op["outcome"] = "watch_deleted"
                    else:
                        payload = {
                            "ok": False,
                            "stage": "watch_delete",
                            "final_answer": f"Нямам наблюдение за «{watch_query}».",
                            "user_id": peer_id,
                        }
                        op["outcome"] = "watch_delete_not_found"
                    return emit(payload, args)

                watch_add_match = WATCH_ADD_RE.match(message)
                if watch_add_match:
                    watch_body = watch_add_match.group("body").strip()
                    watch_max_price: float | None = None
                    price_match = PRICE_UNDER_RE.search(watch_body)
                    if price_match:
                        watch_max_price = float(
                            price_match.group("price").replace(",", ".")
                        )
                        watch_body = watch_body[: price_match.start()].strip(" .,;")
                    watch_query = watch_body
                    if not watch_query:
                        payload = {
                            "ok": False,
                            "stage": "watch_add",
                            "final_answer": (
                                "Кажи какво да следя: «следи мляко под 3 лв» "
                                "или «следи мляко»."
                            ),
                            "user_id": peer_id,
                        }
                        op["outcome"] = "watch_add_need_product"
                        return emit(payload, args)
                    watch_saved = save_watch(
                        watches_path,
                        name=watch_query,
                        product_query=watch_query,
                        city=profile.get("city"),
                        max_price_bgn=watch_max_price,
                        created_at=datetime.now(timezone.utc).isoformat(),
                    )
                    if watch_saved:
                        if watch_max_price is not None:
                            final_answer = (
                                f"Ще следя «{watch_query}» — известявам при цена "
                                f"под {watch_max_price:.2f} лв."
                            )
                        else:
                            final_answer = (
                                f"Ще следя «{watch_query}» — известявам при нов минимум."
                            )
                        payload = {
                            "ok": True,
                            "stage": "watch_saved",
                            "final_answer": final_answer,
                            "user_id": peer_id,
                        }
                        op["outcome"] = "watch_saved"
                    else:
                        payload = {
                            "ok": False,
                            "stage": "watch_add",
                            "final_answer": "Невалиден продукт за наблюдение.",
                            "user_id": peer_id,
                        }
                        op["outcome"] = "watch_add_invalid"
                    return emit(payload, args)

                # Restock spend diff — re-ranks a saved list right now (unlike
                # save/load/delete/watch above, this touches the DB) and logs
                # what was actually paid, so the reply can show the delta vs.
                # the last time this list was restocked.
                restock_match = RESTOCK_RE.match(message)
                if restock_match:
                    restock_name = (restock_match.group("name") or "").strip()
                    if not restock_name:
                        payload = {
                            "ok": False,
                            "stage": "restock",
                            "final_answer": (
                                "Кажи кой списък — «напазарувах пак от <име>»."
                            ),
                            "user_id": peer_id,
                        }
                        op["outcome"] = "restock_need_name"
                        return emit(payload, args)
                    restock_key = sanitize_list_name(restock_name)
                    restock_list_entry = load_lists(lists_path).get("lists", {}).get(
                        restock_key or ""
                    )
                    if not restock_list_entry:
                        payload = {
                            "ok": False,
                            "stage": "restock",
                            "final_answer": (
                                f"Не намерих списък «{restock_name}». "
                                "Кажи «моите списъци» за да видиш имената."
                            ),
                            "user_id": peer_id,
                        }
                        op["outcome"] = "restock_list_not_found"
                        return emit(payload, args)

                    from bg_brochure.cli.io_models import parse_shopping_list
                    from bg_brochure.db.connection import connection_context
                    from bg_brochure.db.migrate import apply_all_migrations
                    from bg_brochure.db.search import search_catalog_for_list
                    from bg_brochure.geo.availability import filter_offers_for_city
                    from bg_brochure.ranking.rank import rank_stores

                    restock_city = profile.get("city")
                    restock_items = parse_shopping_list(
                        restock_list_entry.get("items") or []
                    )
                    with connection_context() as connection:
                        apply_all_migrations(connection)
                        restock_catalog = search_catalog_for_list(
                            connection, restock_items, city=restock_city
                        )
                    restock_offers = filter_offers_for_city(
                        restock_catalog.offers, restock_city
                    )
                    restock_result = rank_stores(
                        restock_items, restock_offers, restock_catalog.baselines
                    )

                    if not restock_result.ranked_baskets:
                        payload = {
                            "ok": False,
                            "stage": "restock",
                            "final_answer": (
                                f"Не намерих оферти за «{restock_name}» точно сега "
                                "— опитай пак по-късно."
                            ),
                            "user_id": peer_id,
                        }
                        op["outcome"] = "restock_no_offers"
                        return emit(payload, args)

                    restock_best = restock_result.ranked_baskets[0]
                    spend_path = spend_path_for_peer(
                        peer_id, memory_root=memory_root
                    )
                    prior_entries = (
                        load_spend(spend_path).get("spend", {}).get(restock_key or "", [])
                    )
                    prior_entry = prior_entries[-1] if prior_entries else None

                    spend_entry = {
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "city": restock_city,
                        "best_store_id": restock_best.store_id,
                        "best_store_brand": restock_best.store_brand,
                        "total_bgn": restock_best.total_bgn,
                        "line_items": [
                            {
                                "item_name": line.item_name,
                                "unit_price_bgn": line.unit_price_bgn,
                                "line_total_bgn": line.line_total_bgn,
                            }
                            for line in restock_best.line_items
                        ],
                    }
                    append_spend_entry(
                        spend_path, list_name=restock_name, entry=spend_entry
                    )

                    prior_total = (
                        prior_entry.get("total_bgn") if prior_entry else None
                    )
                    if prior_total is not None:
                        delta_pct = (
                            (restock_best.total_bgn - float(prior_total))
                            / float(prior_total)
                            * 100.0
                            if prior_total
                            else 0.0
                        )
                        final_answer = (
                            f"«{restock_name}»: {restock_best.total_bgn:.2f} лв "
                            f"в {restock_best.store_brand} (беше "
                            f"{float(prior_total):.2f} лв, {delta_pct:+.1f}%)."
                        )
                    else:
                        final_answer = (
                            f"Записах първата покупка на «{restock_name}»: "
                            f"{restock_best.total_bgn:.2f} лв в "
                            f"{restock_best.store_brand}."
                        )
                    payload = {
                        "ok": True,
                        "stage": "restock",
                        "final_answer": final_answer,
                        "user_id": peer_id,
                    }
                    op["outcome"] = "restock"
                    return emit(payload, args)

            # Wrong-price feedback path (before ranking)
            wrong = parse_wrong_price_message(message) if message else None
            if wrong is not None:
                product = wrong.get("product") or ""
                store = wrong.get("store") or None
                if not product:
                    # Fall back to last ranked list first item
                    for item in session.get("shopping_list") or []:
                        if isinstance(item, dict) and item.get("name"):
                            product = str(item["name"])
                            break
                if not product:
                    payload = {
                        "ok": False,
                        "stage": "feedback",
                        "final_answer": (
                            "За грешна цена напиши: «грешна цена <продукт> в <магазин>» "
                            "(напр. «грешна цена мляко в Lidl»)."
                        ),
                        "user_id": peer_id,
                    }
                    op["outcome"] = "feedback_need_product"
                    return emit(payload, args)

                try:
                    check_feedback_rate_limit(
                        profile_path,
                        user_id=peer_id,
                        enabled=not args.no_rate_limit and peer_id is not None,
                    )
                except FeedbackRateLimitExceeded as rl:
                    payload = {
                        "ok": False,
                        "stage": "feedback",
                        "final_answer": (
                            "Достигнат е дневният лимит за жалби за грешна цена "
                            f"(опитай пак след ~{int(rl.retry_after_s / 3600) + 1}ч)."
                        ),
                        "errors": [str(rl)],
                        "user_id": peer_id,
                    }
                    op["outcome"] = "feedback_rate_limited"
                    return emit(payload, args)

                from bg_brochure.db.connection import connection_context
                from bg_brochure.db.feedback import quarantine_wrong_price
                from bg_brochure.db.migrate import apply_all_migrations

                with connection_context() as connection:
                    apply_all_migrations(connection)
                    fb = quarantine_wrong_price(
                        connection,
                        product_query=product,
                        store_query=store or None,
                        user_id=peer_id,
                        note=message,
                    )
                payload = {
                    "ok": fb.quarantined > 0,
                    "stage": "feedback",
                    "final_answer": fb.message
                    + (
                        "\nБлагодаря — няма да препоръчвам тези оферти."
                        if fb.quarantined
                        else ""
                    ),
                    "user_id": peer_id,
                    "feedback": {
                        "quarantined": fb.quarantined,
                        "matched_ids": list(fb.matched_ids),
                        "product_query": fb.product_query,
                        "store_query": fb.store_query,
                    },
                }
                op["outcome"] = "feedback"
                op["quarantined"] = fb.quarantined
                return emit(payload, args)

            # City resolution: CLI > profile > session > legacy USER.md
            city = args.city
            user_md = Path(args.user_md)
            if not city and profile.get("city"):
                city = str(profile["city"])
            if not city and session.get("city"):
                city = session.get("city")
            if not city:
                city = read_default_city(user_md)

            lat = args.lat if args.lat is not None else session.get("lat")
            if lat is None and profile.get("lat") is not None:
                lat = profile.get("lat")
            lon = args.lon if args.lon is not None else session.get("lon")
            if lon is None and profile.get("lon") is not None:
                lon = profile.get("lon")
            # Coerce coords
            if lat is not None:
                lat = float(lat)
            if lon is not None:
                lon = float(lon)

            cb = apply_callback(
                callback,
                message=message,
                city=city,
                shopping_list=shopping_list,
            )
            city = cb.get("city") or city

            if cb.get("city_set"):
                _persist_city(
                    city=str(cb["city_set"]),
                    peer_id=peer_id,
                    profile_path=profile_path,
                    user_md=user_md,
                    write_user_md=write_user_md,
                    lat=lat,
                    lon=lon,
                )

            def _save(
                *,
                msg: str,
                items: list[dict[str, Any]] | None,
                stage: str | None,
                city_val: str | None = city,
            ) -> None:
                save_session(
                    session_path,
                    {
                        "message": msg,
                        "shopping_list": items or [],
                        "city": city_val,
                        "lat": lat,
                        "lon": lon,
                        "stage": stage,
                        "user_id": peer_id,
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    },
                )
                # Keep profile coords/city warm when we have a peer
                if profile_path is not None and (city_val or lat is not None):
                    save_profile(
                        profile_path,
                        {
                            "user_id": peer_id,
                            "city": city_val,
                            "lat": lat,
                            "lon": lon,
                            "updated_at": datetime.now(timezone.utc).isoformat(),
                        },
                    )

            # Session follow-ups: add_item / edit with free-text (no callback)
            session_stage = str(session.get("stage") or "")
            if (
                not callback
                and message
                and session_stage == "add_item"
                and not args.list_json
            ):
                current = list(session.get("shopping_list") or [])
                added = normalize_shopping_list(message)
                if added:
                    current.extend(added)
                    shopping_list = current
                    preview = format_list_preview_bg(shopping_list)
                    buttons = confirm_buttons()
                    payload = {
                        "ok": True,
                        "stage": "confirm",
                        "final_answer": preview,
                        "city": city,
                        "user_id": peer_id,
                        "shopping_list": shopping_list,
                        "ui_hints": {
                            "stage": "confirm",
                            "suggested_buttons": [
                                {"label": b["label"], "value": b["value"]}
                                for b in buttons
                            ],
                            "presentation": presentation_payload(preview, buttons),
                            "reply_text": preview,
                        },
                        "agent_instructions": (
                            "List updated. Send final_answer + presentation; "
                            "wait for grocery:confirm before ranking."
                        ),
                    }
                    _save(
                        msg=message,
                        items=shopping_list,
                        stage="confirm",
                    )
                    op["outcome"] = "confirm_after_add"
                    op["stage"] = "confirm"
                    return emit(payload, args)

            if (
                not callback
                and message
                and session_stage == "edit"
                and not args.list_json
            ):
                shopping_list = normalize_shopping_list(message)
                if shopping_list:
                    preview = format_list_preview_bg(shopping_list)
                    buttons = confirm_buttons()
                    payload = {
                        "ok": True,
                        "stage": "confirm",
                        "final_answer": preview,
                        "city": city,
                        "user_id": peer_id,
                        "shopping_list": shopping_list,
                        "ui_hints": {
                            "stage": "confirm",
                            "suggested_buttons": [
                                {"label": b["label"], "value": b["value"]}
                                for b in buttons
                            ],
                            "presentation": presentation_payload(preview, buttons),
                            "reply_text": preview,
                        },
                        "agent_instructions": (
                            "List replaced. Send confirm buttons; wait for grocery:confirm."
                        ),
                    }
                    _save(msg=message, items=shopping_list, stage="confirm")
                    op["outcome"] = "confirm_after_edit"
                    op["stage"] = "confirm"
                    return emit(payload, args)

            if (
                not callback
                and message
                and session_stage == "reenter_product"
                and not args.list_json
            ):
                words = message.strip().split()
                if not (1 <= len(words) <= 3):
                    payload = {
                        "ok": True,
                        "stage": "reenter_product",
                        "final_answer": (
                            "Само 1–3 думи, моля (напр. „кафе на зърна“). "
                            "Опитай пак."
                        ),
                        "city": city,
                        "user_id": peer_id,
                        "shopping_list": [],
                        "ui_hints": {
                            "stage": "reenter_product",
                            "presentation": None,
                        },
                    }
                    _save(msg=message, items=[], stage="reenter_product")
                    op["outcome"] = "reenter_product_bad_length"
                    return emit(payload, args)
                # Clean, user-typed name — trust it, rank directly (no
                # further confirm_product loop; that's what "Не" was for).
                shopping_list = [
                    {"name": message.strip(), "quantity": 1.0, "preferred_unit": None}
                ]
                cb["confirmed"] = True

            if cb.get("abort"):
                payload = {
                    "ok": True,
                    "stage": "cancelled",
                    "final_answer": "Добре, отменям. Пиши нов списък когато си готов.",
                    "city": city,
                    "user_id": peer_id,
                    "ui_hints": {"stage": "cancelled", "presentation": None},
                }
                _save(
                    msg=message,
                    items=shopping_list or [],
                    stage="cancelled",
                )
                op["outcome"] = "cancelled"
                return emit(payload, args)

            if cb.get("edit_mode"):
                current_list = shopping_list or session.get("shopping_list") or []
                payload = {
                    "ok": True,
                    "stage": "edit",
                    "final_answer": (
                        "Изпрати коригирания списък (напр. „2 л мляко, 10 яйца“)."
                    ),
                    "city": city,
                    "user_id": peer_id,
                    "shopping_list": current_list,
                    "ui_hints": {"stage": "edit", "presentation": None},
                    "agent_instructions": (
                        "User is editing the list. On next free-text message, "
                        "re-run bg-brochure-shop --message \"…\" "
                        "(session stage=edit merges)."
                    ),
                }
                _save(
                    msg=message or str(session.get("message") or ""),
                    items=current_list,
                    stage="edit",
                )
                op["outcome"] = "edit"
                return emit(payload, args)

            if cb.get("add_mode"):
                current = shopping_list or session.get("shopping_list") or []
                preview = ", ".join(
                    str(item.get("name") or "")
                    for item in current
                    if isinstance(item, dict)
                )
                payload = {
                    "ok": True,
                    "stage": "add_item",
                    "final_answer": (
                        "Напиши **един** продукт за добавяне (напр. „1 кг брашно“)."
                        + (f"\nТекущ списък: {preview}" if preview else "")
                    ),
                    "city": city,
                    "user_id": peer_id,
                    "shopping_list": current,
                    "ui_hints": {"stage": "add_item", "presentation": None},
                    "agent_instructions": (
                        "User will send one more product line. Append to shopping_list "
                        "and re-run bg-brochure-shop with --list-json of the full list "
                        "(or --message of full list). Do not rank until they confirm."
                    ),
                }
                _save(
                    msg=message or str(session.get("message") or ""),
                    items=current,
                    stage="add_item",
                )
                op["outcome"] = "add_item"
                return emit(payload, args)

            if cb.get("reenter_product_mode"):
                payload = {
                    "ok": True,
                    "stage": "reenter_product",
                    "final_answer": (
                        "Добре — напиши само продукта, кратко (1–3 думи), "
                        "напр. „кафе на зърна“."
                    ),
                    "city": city,
                    "user_id": peer_id,
                    "shopping_list": [],
                    "ui_hints": {"stage": "reenter_product", "presentation": None},
                    "agent_instructions": (
                        "User will retype a short product name (max 3 words). "
                        "On next free-text message, re-run bg-brochure-shop "
                        "(session stage=reenter_product ranks it directly)."
                    ),
                }
                _save(
                    msg=message or str(session.get("message") or ""),
                    items=[],
                    stage="reenter_product",
                )
                op["outcome"] = "reenter_product"
                return emit(payload, args)

            if cb.get("needs_location") and (lat is None or lon is None):
                payload = {
                    "ok": True,
                    "stage": "need_location",
                    "final_answer": (
                        "За разстояние и Google Maps: изпрати **локация** 📍\n"
                        "В Telegram: 📎 (Attach) → **Location** → избери точката на картата.\n"
                        "(Няма отделен бутон „Сподели локация“ — ползвай pin.)"
                    ),
                    "city": city,
                    "user_id": peer_id,
                    "ui_hints": {
                        "stage": "need_location",
                        "suggested_buttons": [
                            {
                                "label": "Сподели локация",
                                "value": "grocery:need_location",
                            }
                        ],
                        "presentation": {
                            "blocks": [
                                {
                                    "type": "text",
                                    "text": (
                                        "За разстояние и Google Maps: изпрати **локация** "
                                        "(Telegram pin 📍)."
                                    ),
                                }
                            ]
                        },
                    },
                    "agent_instructions": (
                        "Ask the user to send a Telegram location pin. "
                        "When LocationLat/LocationLon arrive, re-run shop with --lat --lon "
                        "and --callback grocery:directions or --confirm."
                    ),
                }
                _save(
                    msg=message or str(session.get("message") or ""),
                    items=shopping_list or session.get("shopping_list") or [],
                    stage="need_location",
                )
                op["outcome"] = "need_location"
                return emit(payload, args)

            # Directions with coordinates already known → re-rank with geo
            if (
                cb.get("needs_location")
                and lat is not None
                and lon is not None
                and not cb.get("mode")
            ):
                if shopping_list is None and session.get("shopping_list"):
                    shopping_list = session.get("shopping_list")
                if not message and session.get("message"):
                    message = str(session.get("message") or "")
                cb["confirmed"] = True
                # Persist pin on profile
                if profile_path is not None:
                    save_profile(
                        profile_path,
                        {
                            "user_id": peer_id,
                            "city": city,
                            "lat": lat,
                            "lon": lon,
                            "updated_at": datetime.now(timezone.utc).isoformat(),
                        },
                    )

            # Empty input
            if not message and not shopping_list and not cb.get("confirmed"):
                payload = {
                    "ok": False,
                    "stage": "error",
                    "final_answer": (
                        "Напиши продукт или списък (напр. „най-евтиното мляко“)."
                    ),
                    "errors": ["missing message"],
                    "user_id": peer_id,
                }
                op["outcome"] = "missing_message"
                return emit(payload, args)

            user_input = message or "list"
            require_city = bool(args.require_city) and not cb.get("force_ask_city") is False
            if cb.get("force_ask_city"):
                require_city = True
                city = None

            confirmed = bool(cb.get("confirmed"))
            mode = cb.get("mode")
            # Compare mode: rank immediately (2–3 models side-by-side)
            if not mode and user_input:
                from bg_brochure.graph.classify import classify_mode

                if classify_mode(user_input) == "compare":
                    mode = "compare"
                    confirmed = True

            state = run_shopping_graph(
                user_input=user_input,
                confirmed=confirmed,
                shopping_list=shopping_list,
                lat=lat,
                lon=lon,
                radius_km=args.radius_km,
                city=city,
                mode=mode,
                auto_confirm_simple=True,
                require_city=require_city
                and not city
                and (lat is None or lon is None),
            )

            if not state.get("ui_hints"):
                state["ui_hints"] = build_ui_hints(state)

            stage = (state.get("ui_hints") or {}).get("stage")
            payload = {
                "ok": True,
                "stage": stage,
                "city": city or state.get("city"),
                "city_saved": cb.get("city_set"),
                "user_id": peer_id,
                "confirmed": state.get("confirmed"),
                "shopping_list": state.get("shopping_list") or [],
                "ranking": state.get("ranking"),
                "split_result": state.get("split_result"),
                "compare_result": state.get("compare_result"),
                "unmatched_names": state.get("unmatched_names") or [],
                "final_answer": state.get("final_answer") or "",
                "pending_message": state.get("pending_message") or "",
                "errors": state.get("errors") or [],
                "ui_hints": state.get("ui_hints") or {},
                "agent_instructions": agent_instructions(
                    state,
                    city_saved=cb.get("city_set"),
                    peer_id=peer_id,
                ),
            }
            _save(
                msg=message or user_input,
                items=payload["shopping_list"],
                stage=stage,
                city_val=payload.get("city"),
            )
            op["outcome"] = str(stage or "ok")
            op["stage"] = stage
            op["unmatched"] = len(payload.get("unmatched_names") or [])
            op["city"] = payload.get("city")
            # Phase 1: log unmatched for seed expansion
            unmatched = payload.get("unmatched_names") or []
            if unmatched:
                try:
                    from bg_brochure.db.unmatched_log import log_unmatched_queries

                    log_unmatched_queries(
                        list(unmatched),
                        city=payload.get("city"),
                        user_id=peer_id,
                        message=message or user_input,
                    )
                except Exception:
                    pass
            return emit(payload, args)
    except Exception as error:
        log_event(
            logger,
            "shop.unhandled",
            level=40,  # ERROR
            error=str(error)[:300],
        )
        write_error_json(error)
        return exit_code_for_error(error)


def agent_instructions(
    state: dict[str, Any],
    city_saved: str | None,
    peer_id: str | None = None,
) -> str:
    """Short instruction for the LLM after tool output."""
    hints = state.get("ui_hints") or {}
    stage = hints.get("stage")
    parts = [
        "Reply to the user with final_answer (Bulgarian). Do not invent prices.",
    ]
    if city_saved and peer_id:
        parts.append(
            f"City '{city_saved}' was saved to this user's profile "
            f"(user-id={peer_id}); reuse --user-id next time."
        )
    elif city_saved:
        parts.append(
            f"City '{city_saved}' was saved to USER.md — reuse with --city next time."
        )
    if peer_id:
        parts.append(f"Always pass --user-id {peer_id} for this peer.")
    if hints.get("presentation"):
        parts.append(
            "If the channel supports inline buttons, send ui_hints.presentation "
            "via the message tool / openclaw message send --presentation."
        )
    if stage == "ask_city":
        parts.append("Do not rank until the user picks a city or sends a location pin.")
    if stage == "confirm":
        parts.append(
            "Wait for grocery:confirm, grocery:add, grocery:edit, or corrected list text."
        )
    if stage == "ranked" and not hints.get("has_location"):
        parts.append(
            "Offer location pin for Maps directions; do not invent coordinates."
        )
    return " ".join(parts)


def emit(payload: dict[str, Any], args: argparse.Namespace) -> int:
    """Write JSON or text answer."""
    if args.format == FORMAT_TEXT:
        sys.stdout.write(str(payload.get("final_answer") or ""))
        sys.stdout.write("\n")
    else:
        write_json(payload, sys.stdout, pretty=args.pretty)
    return success_code()


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_shop_cli())


if __name__ == "__main__":
    main()
