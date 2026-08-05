"""Atomic per-peer session + profile JSON store.

Paths (when --user-id is set):
  {memory_root}/grocery-sessions/{peer}.json
  {memory_root}/grocery-profiles/{peer}.json

Legacy single-file session still works when only --session-file is used.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

DEFAULT_MEMORY_ROOT = (
    Path.home() / ".openclaw" / "workspace" / "memory"
)
DEFAULT_SESSIONS_DIRNAME = "grocery-sessions"
DEFAULT_PROFILES_DIRNAME = "grocery-profiles"
DEFAULT_LISTS_DIRNAME = "grocery-lists"
DEFAULT_WATCHES_DIRNAME = "grocery-watches"
DEFAULT_SPEND_DIRNAME = "grocery-spend"
DEFAULT_LEGACY_SESSION = DEFAULT_MEMORY_ROOT / "grocery-session.json"

# Saved/recurring shopping lists (peer-scoped, low-volume — same atomic
# per-peer JSON pattern as sessions/profiles, not Postgres; see docs/RUNBOOK.md
# reasoning if this ever needs to move to a DB table for cross-user queries).
MAX_SAVED_LISTS_PER_PEER = 20
MAX_LIST_NAME_LEN = 40

# Price watches — same per-peer JSON pattern as lists. Capped lower than
# MAX_SAVED_LISTS_PER_PEER because the nightly watch-check job (bg-brochure-
# watch-check) re-queries every peer's watches on every run; keeping this
# small bounds that job's runtime as the user base grows.
MAX_WATCHES_PER_PEER = 10

# Restock spend ledger — append-only per list name (not keyed-overwrite like
# saved lists), capped per list so a peer who restocks weekly keeps roughly
# a year of history without the file growing unbounded.
MAX_SPEND_ENTRIES_PER_LIST = 52

# Safe peer token: alphanumerics, underscore, dash, colon → underscore
_UNSAFE = re.compile(r"[^A-Za-z0-9._@+-]+")
_MAX_PEER_LEN = 128

# Rate limit defaults (env override)
DEFAULT_RATE_LIMIT_MAX = 40
DEFAULT_RATE_LIMIT_WINDOW_S = 60.0

# Feedback (wrong-price quarantine) is a destructive action on shared catalog
# data — the generic chat rate limit above (40/60s) is far too loose for it.
DEFAULT_FEEDBACK_RATE_LIMIT_MAX = 3
DEFAULT_FEEDBACK_RATE_LIMIT_WINDOW_S = 86400.0  # 24h


class RateLimitExceeded(Exception):
    """Raised when a peer exceeds the per-window request budget."""

    def __init__(self, peer_id: str, retry_after_s: float) -> None:
        self.peer_id = peer_id
        self.retry_after_s = retry_after_s
        super().__init__(
            f"rate limit exceeded for peer={peer_id!r}; "
            f"retry after {retry_after_s:.1f}s"
        )


class FeedbackRateLimitExceeded(RateLimitExceeded):
    """Raised when a peer exceeds the (much tighter) wrong-price report budget."""


def sanitize_peer_id(raw: str | None) -> str | None:
    """Return a filesystem-safe peer id, or None if empty/invalid."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    # Collapse OpenClaw-style session keys to the last meaningful segment when possible
    # e.g. agent:main:telegram:dm:12345 → keep full but sanitize
    cleaned = _UNSAFE.sub("_", text)
    cleaned = cleaned.strip("._")
    if not cleaned:
        return None
    if len(cleaned) > _MAX_PEER_LEN:
        cleaned = cleaned[:_MAX_PEER_LEN]
    return cleaned


def session_path_for_peer(
    peer_id: str,
    *,
    memory_root: Path | None = None,
) -> Path:
    """Session JSON path for a peer."""
    root = memory_root or DEFAULT_MEMORY_ROOT
    safe = sanitize_peer_id(peer_id)
    if not safe:
        raise ValueError("peer_id is empty after sanitize")
    return root / DEFAULT_SESSIONS_DIRNAME / f"{safe}.json"


def profile_path_for_peer(
    peer_id: str,
    *,
    memory_root: Path | None = None,
) -> Path:
    """Profile JSON path for a peer (city, lat/lon, language)."""
    root = memory_root or DEFAULT_MEMORY_ROOT
    safe = sanitize_peer_id(peer_id)
    if not safe:
        raise ValueError("peer_id is empty after sanitize")
    return root / DEFAULT_PROFILES_DIRNAME / f"{safe}.json"


def lists_path_for_peer(
    peer_id: str,
    *,
    memory_root: Path | None = None,
) -> Path:
    """Saved shopping-lists JSON path for a peer."""
    root = memory_root or DEFAULT_MEMORY_ROOT
    safe = sanitize_peer_id(peer_id)
    if not safe:
        raise ValueError("peer_id is empty after sanitize")
    return root / DEFAULT_LISTS_DIRNAME / f"{safe}.json"


def watches_path_for_peer(
    peer_id: str,
    *,
    memory_root: Path | None = None,
) -> Path:
    """Price-watches JSON path for a peer."""
    root = memory_root or DEFAULT_MEMORY_ROOT
    safe = sanitize_peer_id(peer_id)
    if not safe:
        raise ValueError("peer_id is empty after sanitize")
    return root / DEFAULT_WATCHES_DIRNAME / f"{safe}.json"


def spend_path_for_peer(
    peer_id: str,
    *,
    memory_root: Path | None = None,
) -> Path:
    """Restock spend-ledger JSON path for a peer."""
    root = memory_root or DEFAULT_MEMORY_ROOT
    safe = sanitize_peer_id(peer_id)
    if not safe:
        raise ValueError("peer_id is empty after sanitize")
    return root / DEFAULT_SPEND_DIRNAME / f"{safe}.json"


def resolve_paths(
    *,
    user_id: str | None = None,
    session_file: str | Path | None = None,
    profile_file: str | Path | None = None,
    memory_root: Path | None = None,
) -> tuple[Path, Path | None, str | None]:
    """Resolve session path, optional profile path, and sanitized peer id.

    Priority:
    - Explicit session_file / profile_file always win when provided.
    - user_id → per-peer paths under memory_root.
    - else → legacy single session file; no profile.
    """
    peer = sanitize_peer_id(user_id)
    root = memory_root or DEFAULT_MEMORY_ROOT

    if session_file is not None:
        session_path = Path(session_file)
    elif peer:
        session_path = session_path_for_peer(peer, memory_root=root)
    else:
        session_path = DEFAULT_LEGACY_SESSION

    if profile_file is not None:
        profile_path: Path | None = Path(profile_file)
    elif peer:
        profile_path = profile_path_for_peer(peer, memory_root=root)
    else:
        profile_path = None

    return session_path, profile_path, peer


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write JSON atomically (temp file + os.replace) to avoid torn reads."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_json(path: Path) -> dict[str, Any]:
    """Load a JSON object from path; empty dict on missing/invalid."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def load_session(path: Path) -> dict[str, Any]:
    """Load last shopping session (list, city, stage, …)."""
    return load_json(path)


def save_session(path: Path, payload: dict[str, Any]) -> None:
    """Persist shopping context for callback follow-ups (atomic)."""
    document = {
        "message": payload.get("message") or "",
        "shopping_list": payload.get("shopping_list") or [],
        "city": payload.get("city"),
        "lat": payload.get("lat"),
        "lon": payload.get("lon"),
        "stage": payload.get("stage"),
        "user_id": payload.get("user_id"),
        "updated_at": payload.get("updated_at"),
    }
    atomic_write_json(path, document)


def load_profile(path: Path) -> dict[str, Any]:
    """Load durable user preferences (city, coords, language)."""
    return load_json(path)


def save_profile(path: Path, payload: dict[str, Any]) -> None:
    """Persist durable preferences (atomic). Merges with existing profile."""
    existing = load_profile(path)
    document = {
        "user_id": payload.get("user_id") or existing.get("user_id"),
        "city": payload.get("city", existing.get("city")),
        "lat": payload.get("lat", existing.get("lat")),
        "lon": payload.get("lon", existing.get("lon")),
        "language": payload.get("language", existing.get("language") or "bg"),
        "updated_at": payload.get("updated_at") or existing.get("updated_at"),
        # Rate-limit ring buffer of request timestamps (unix float)
        "request_times": payload.get(
            "request_times", existing.get("request_times") or []
        ),
        "feedback_times": payload.get(
            "feedback_times", existing.get("feedback_times") or []
        ),
    }
    # Drop null city only if explicitly set to None via clear?
    atomic_write_json(path, document)


def _rate_limit_config() -> tuple[int, float]:
    max_req = int(
        os.environ.get("BG_BROCHURE_RATE_LIMIT_MAX", DEFAULT_RATE_LIMIT_MAX)
    )
    window_s = float(
        os.environ.get(
            "BG_BROCHURE_RATE_LIMIT_WINDOW_S", DEFAULT_RATE_LIMIT_WINDOW_S
        )
    )
    return max(1, max_req), max(1.0, window_s)


def check_rate_limit(
    profile_path: Path | None,
    *,
    user_id: str | None = None,
    now: float | None = None,
    enabled: bool = True,
) -> None:
    """Enforce sliding-window rate limit using timestamps on the profile.

    No-op when disabled, no profile path, or BG_BROCHURE_RATE_LIMIT=0.
    Raises RateLimitExceeded when over budget.
    """
    if not enabled or profile_path is None:
        return
    if os.environ.get("BG_BROCHURE_RATE_LIMIT", "1").strip() in {
        "0",
        "false",
        "off",
        "no",
    }:
        return

    max_req, window_s = _rate_limit_config()
    ts = time.time() if now is None else now
    profile = load_profile(profile_path)
    raw_times = profile.get("request_times") or []
    times: list[float] = []
    for item in raw_times:
        try:
            times.append(float(item))
        except (TypeError, ValueError):
            continue
    cutoff = ts - window_s
    times = [t for t in times if t >= cutoff]
    if len(times) >= max_req:
        oldest = min(times) if times else ts
        retry_after = max(0.1, window_s - (ts - oldest))
        raise RateLimitExceeded(user_id or "unknown", retry_after)
    times.append(ts)
    # Cap stored timestamps
    if len(times) > max_req * 2:
        times = times[-max_req * 2 :]
    profile["request_times"] = times
    if user_id:
        profile["user_id"] = user_id
    profile["updated_at"] = profile.get("updated_at")
    atomic_write_json(profile_path, profile)


def sanitize_list_name(raw: str | None) -> str | None:
    """Casefolded, whitespace-collapsed lookup key for a saved-list name.

    This is a dict key, not a filesystem path — the concern here is
    case-insensitive lookup ("Мляко" == "мляко") and capping abuse-length
    input, not path-traversal safety (unlike sanitize_peer_id).
    """
    if raw is None:
        return None
    text = " ".join(str(raw).split())
    if not text:
        return None
    if len(text) > MAX_LIST_NAME_LEN:
        text = text[:MAX_LIST_NAME_LEN]
    return text.casefold()


def load_lists(path: Path) -> dict[str, Any]:
    """Load a peer's saved-lists document; always has a dict 'lists' key."""
    document = load_json(path)
    if not isinstance(document.get("lists"), dict):
        document["lists"] = {}
    return document


def save_named_list(
    path: Path,
    *,
    name: str,
    items: list[dict[str, Any]],
    updated_at: str | None = None,
) -> bool:
    """Save (or overwrite-by-name) one named list, atomically.

    Evicts the least-recently-updated other list when this would push the
    peer over MAX_SAVED_LISTS_PER_PEER, rather than silently refusing to
    save for an otherwise-active user. Returns False only when `name`
    sanitizes to empty (caller should treat that as invalid input).
    """
    key = sanitize_list_name(name)
    if not key:
        return False
    document = load_lists(path)
    lists: dict[str, Any] = document["lists"]
    is_new = key not in lists
    lists[key] = {
        "display_name": " ".join(str(name).split())[:MAX_LIST_NAME_LEN],
        "items": items,
        "updated_at": updated_at,
    }
    if is_new and len(lists) > MAX_SAVED_LISTS_PER_PEER:
        oldest_key = min(
            (k for k in lists if k != key),
            key=lambda k: lists[k].get("updated_at") or "",
            default=None,
        )
        if oldest_key is not None:
            del lists[oldest_key]
    document["updated_at"] = updated_at
    atomic_write_json(path, document)
    return True


def delete_named_list(path: Path, *, name: str) -> bool:
    """Delete one named list; returns True if it existed."""
    key = sanitize_list_name(name)
    if not key:
        return False
    document = load_lists(path)
    if key not in document["lists"]:
        return False
    del document["lists"][key]
    atomic_write_json(path, document)
    return True


def load_watches(path: Path) -> dict[str, Any]:
    """Load a peer's price-watches document; always has a dict 'watches' key."""
    document = load_json(path)
    if not isinstance(document.get("watches"), dict):
        document["watches"] = {}
    return document


def save_watch(
    path: Path,
    *,
    name: str,
    product_query: str | None = None,
    city: str | None = None,
    max_price_bgn: float | None = None,
    created_at: str | None = None,
    last_notified_price: float | None = None,
    last_notified_at: str | None = None,
) -> bool:
    """Save (or update) one named price watch, atomically.

    `max_price_bgn=None` is a meaningful value, not "unset" — it means
    "auto mode" (alert on a new rolling-window low rather than a fixed
    threshold), so it is only defaulted from the existing entry, never
    forced. Creating a new watch evicts the least-recently-created other
    watch when this would push the peer over MAX_WATCHES_PER_PEER. Calling
    this again for an existing name (e.g. bg-brochure-watch-check recording
    that it just alerted) updates only the fields explicitly passed and
    preserves the rest — this is how the nightly job updates
    last_notified_price/last_notified_at without touching product_query/
    city/max_price_bgn. Returns False only when `name` sanitizes to empty.
    """
    key = sanitize_list_name(name)
    if not key:
        return False
    document = load_watches(path)
    watches: dict[str, Any] = document["watches"]
    existing = watches.get(key) or {}
    is_new = key not in watches
    watches[key] = {
        "display_name": " ".join(str(name).split())[:MAX_LIST_NAME_LEN],
        "product_query": (
            product_query if product_query is not None else existing.get("product_query")
        ),
        "city": city if city is not None else existing.get("city"),
        "max_price_bgn": (
            max_price_bgn if max_price_bgn is not None else existing.get("max_price_bgn")
        ),
        "created_at": existing.get("created_at") or created_at,
        "last_notified_price": (
            last_notified_price
            if last_notified_price is not None
            else existing.get("last_notified_price")
        ),
        "last_notified_at": (
            last_notified_at if last_notified_at is not None else existing.get("last_notified_at")
        ),
    }
    if is_new and len(watches) > MAX_WATCHES_PER_PEER:
        oldest_key = min(
            (k for k in watches if k != key),
            key=lambda k: watches[k].get("created_at") or "",
            default=None,
        )
        if oldest_key is not None:
            del watches[oldest_key]
    atomic_write_json(path, document)
    return True


def delete_watch(path: Path, *, name: str) -> bool:
    """Delete one named price watch; returns True if it existed."""
    key = sanitize_list_name(name)
    if not key:
        return False
    document = load_watches(path)
    if key not in document["watches"]:
        return False
    del document["watches"][key]
    atomic_write_json(path, document)
    return True


def load_spend(path: Path) -> dict[str, Any]:
    """Load a peer's restock spend-ledger document; always has a dict 'spend' key."""
    document = load_json(path)
    if not isinstance(document.get("spend"), dict):
        document["spend"] = {}
    return document


def append_spend_entry(
    path: Path,
    *,
    list_name: str,
    entry: dict[str, Any],
) -> bool:
    """Append one restock checkout entry for a named list, atomically.

    Trims to the most recent MAX_SPEND_ENTRIES_PER_LIST entries for that
    list. Returns False only when `list_name` sanitizes to empty.
    """
    key = sanitize_list_name(list_name)
    if not key:
        return False
    document = load_spend(path)
    entries: list[dict[str, Any]] = document["spend"].setdefault(key, [])
    entries.append(entry)
    if len(entries) > MAX_SPEND_ENTRIES_PER_LIST:
        del entries[: len(entries) - MAX_SPEND_ENTRIES_PER_LIST]
    atomic_write_json(path, document)
    return True


def _feedback_rate_limit_config() -> tuple[int, float]:
    max_req = int(
        os.environ.get(
            "BG_BROCHURE_FEEDBACK_RATE_LIMIT_MAX", DEFAULT_FEEDBACK_RATE_LIMIT_MAX
        )
    )
    window_s = float(
        os.environ.get(
            "BG_BROCHURE_FEEDBACK_RATE_LIMIT_WINDOW_S",
            DEFAULT_FEEDBACK_RATE_LIMIT_WINDOW_S,
        )
    )
    return max(1, max_req), max(1.0, window_s)


def check_feedback_rate_limit(
    profile_path: Path | None,
    *,
    user_id: str | None = None,
    now: float | None = None,
    enabled: bool = True,
) -> None:
    """Sliding-window limit for wrong-price reports — separate, much tighter
    bucket than check_rate_limit() (stored under profile["feedback_times"]),
    so ordinary shopping queries never consume or are consumed by this budget.

    No-op when disabled, no profile path, or BG_BROCHURE_FEEDBACK_RATE_LIMIT=0.
    Raises FeedbackRateLimitExceeded when over budget.
    """
    if not enabled or profile_path is None:
        return
    if os.environ.get("BG_BROCHURE_FEEDBACK_RATE_LIMIT", "1").strip() in {
        "0",
        "false",
        "off",
        "no",
    }:
        return

    max_req, window_s = _feedback_rate_limit_config()
    ts = time.time() if now is None else now
    profile = load_profile(profile_path)
    raw_times = profile.get("feedback_times") or []
    times: list[float] = []
    for item in raw_times:
        try:
            times.append(float(item))
        except (TypeError, ValueError):
            continue
    cutoff = ts - window_s
    times = [t for t in times if t >= cutoff]
    if len(times) >= max_req:
        oldest = min(times) if times else ts
        retry_after = max(0.1, window_s - (ts - oldest))
        raise FeedbackRateLimitExceeded(user_id or "unknown", retry_after)
    times.append(ts)
    if len(times) > max_req * 2:
        times = times[-max_req * 2 :]
    profile["feedback_times"] = times
    if user_id:
        profile["user_id"] = user_id
    atomic_write_json(profile_path, profile)
