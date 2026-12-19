from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from backend.app.core.config import settings


class Base(DeclarativeBase):
    pass


def normalize_database_url(raw: str) -> str:
    """Normalize a database URL or SQLite path for SQLAlchemy (supports Neon PostgreSQL & SQLite)."""
    target = (raw or "").strip()
    if not target or target == ":memory:":
        return "sqlite+pysqlite:///:memory:"
    if "://" not in target:
        return f"sqlite+pysqlite:///{target}"
    if target.startswith("postgres://"):
        target = "postgresql+psycopg2://" + target[len("postgres://"):]
    elif target.startswith("postgresql://"):
        target = "postgresql+psycopg2://" + target[len("postgresql://"):]

    if target.startswith("postgresql+psycopg2://"):
        parsed = urlparse(target)
        host = (parsed.hostname or "").lower()
        params = dict(parse_qsl(parsed.query, keep_blank_values=True))
        if ".neon.tech" in host and "sslmode" not in params:
            params["sslmode"] = "require"
            target = urlunparse(parsed._replace(query=urlencode(params)))
    return target


_db_url = normalize_database_url(settings.DATABASE_URL)

if _db_url.startswith("sqlite"):
    engine = create_engine(
        _db_url,
        connect_args={"check_same_thread": False},
    )
else:
    engine = create_engine(
        _db_url,
        pool_pre_ping=True,
        pool_recycle=300,
        pool_size=5,
        max_overflow=10,
    )


SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


def get_db():
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()


def init_db():
    insp = inspect(engine)
    if insp.has_table("conversations"):
        cols = {c["name"] for c in insp.get_columns("conversations")}
        with engine.begin() as conn:
            if "tenant_id" not in cols:
                conn.execute(text("ALTER TABLE conversations ADD COLUMN tenant_id VARCHAR(64) DEFAULT 'default'"))
            if "phone_number_id" not in cols:
                conn.execute(text("ALTER TABLE conversations ADD COLUMN phone_number_id VARCHAR(64) DEFAULT ''"))
    Base.metadata.create_all(bind=engine)