"""Database engine builder for Neon PostgreSQL (and SQLite for local/unit tests)."""
from __future__ import annotations

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.pool import StaticPool

from ..core.database import normalize_database_url


def build_engine(dsn: str) -> Engine:
    """Create a configured SQLAlchemy engine from a PostgreSQL URL or SQLite path."""
    url = normalize_database_url(dsn)
    if url.startswith("sqlite"):
        kwargs: dict = {"connect_args": {"check_same_thread": False, "timeout": 30}}
        if url.endswith(":memory:"):
            kwargs["poolclass"] = StaticPool
        engine = create_engine(url, **kwargs)
        if not url.endswith(":memory:"):
            @event.listens_for(engine, "connect")
            def _set_sqlite_wal(dbapi_conn, _record):
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.close()
        return engine

    return create_engine(
        url,
        pool_pre_ping=True,
        pool_recycle=300,
        pool_size=5,
        max_overflow=10,
    )
