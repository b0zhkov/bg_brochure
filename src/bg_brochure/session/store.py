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
DEFAULT_LEGACY_SESSION = DEFAULT_MEMORY_ROOT / "grocery-session.json"

# Safe peer token: alphanumerics, underscore, dash, colon → underscore
_UNSAFE = re.compile(r"[^A-Za-z0-9._@+-]+")
_MAX_PEER_LEN = 128

# Rate limit defaults (env override)
DEFAULT_RATE_LIMIT_MAX = 40
DEFAULT_RATE_LIMIT_WINDOW_S = 60.0


class RateLimitExceeded(Exception):
    """Raised when a peer exceeds the per-window request budget."""

    def __init__(self, peer_id: str, retry_after_s: float) -> None:
        self.peer_id = peer_id
        self.retry_after_s = retry_after_s
        super().__init__(
            f"rate limit exceeded for peer={peer_id!r}; "
            f"retry after {retry_after_s:.1f}s"
        )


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
