"""Runtime configuration loaded from environment and optional .env file."""

from __future__ import annotations

import os
from pathlib import Path

from bg_brochure.constants import (
    DB_CONNECT_TIMEOUT_SECONDS,
    DEFAULT_DATABASE_URL,
    ENV_DATABASE_URL,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DOTENV_PATH = PROJECT_ROOT / ".env"


def load_dotenv_file(path: Path = DOTENV_PATH) -> None:
    """Load KEY=VALUE pairs from a .env file into os.environ if unset."""
    if not path.is_file():
        return
    raw_text = path.read_text(encoding="utf-8")
    for line in raw_text.splitlines():
        apply_dotenv_line(line)


def apply_dotenv_line(line: str) -> None:
    """Apply one dotenv line when the key is not already set in the environment."""
    stripped = line.strip()
    if stripped == "" or stripped.startswith("#"):
        return
    if "=" not in stripped:
        return
    key, value = stripped.split("=", maxsplit=1)
    env_key = key.strip()
    env_value = value.strip().strip("'").strip('"')
    if env_key and env_key not in os.environ:
        os.environ[env_key] = env_value


def get_database_url() -> str:
    """Return DATABASE_URL from the environment (after optional .env load)."""
    load_dotenv_file()
    configured = os.environ.get(ENV_DATABASE_URL, "").strip()
    if configured:
        return configured
    return DEFAULT_DATABASE_URL


def get_db_connect_timeout_seconds() -> int:
    """Connection timeout in seconds for Postgres clients."""
    return DB_CONNECT_TIMEOUT_SECONDS
