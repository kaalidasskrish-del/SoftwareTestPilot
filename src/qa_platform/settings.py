"""Runtime configuration resolved from the environment.

Brick 1 keeps configuration in one place so the CLI, the control API, and the
tests all agree on where data lives. Nothing here is secret: real secrets are
read from the environment only and never defaulted to a committed value.
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_TENANT_SLUG = "default"
DEFAULT_PROJECT_KEY = "sample-orders"


def data_dir() -> Path:
    """Directory for the local database and stored evidence."""
    raw = os.environ.get("QA_DATA_DIR", "").strip()
    path = Path(raw) if raw else Path.cwd() / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def database_url() -> str:
    """Database URL.

    Defaults to SQLite for zero-config local development. Set `QA_DATABASE_URL`
    to `postgresql+psycopg://user:pass@host/db` to use PostgreSQL.
    """
    raw = os.environ.get("QA_DATABASE_URL", "").strip()
    if raw:
        return raw
    sqlite_path = (data_dir() / "qa_platform.sqlite3").as_posix()
    return f"sqlite:///{sqlite_path}"


def evidence_dir() -> Path:
    path = data_dir() / "evidence"
    path.mkdir(parents=True, exist_ok=True)
    return path


def api_key() -> str | None:
    """Shared API key. When unset the API runs in local single-user mode."""
    raw = os.environ.get("QA_API_KEY", "").strip()
    return raw or None


def auth_mode() -> str:
    return "api_key" if api_key() else "local"
