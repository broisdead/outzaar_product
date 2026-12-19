"""OUTZAAR Discovery store (DB-only prospect search; scraping happens externally)."""
from __future__ import annotations

from .config import DiscoverySettings
from .store import Store

_store: Store | None = None


def get_store() -> Store:
    """Lazily-built singleton database store."""
    global _store
    if _store is None:
        settings = DiscoverySettings.from_env()
        _store = Store(settings.effective_db_url)
    return _store


def init_discovery() -> None:
    get_store()
