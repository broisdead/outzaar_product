"""Discovery database settings. Read from environment (and a local .env if present)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from ..core.database import normalize_database_url


def _load_dotenv(path: str = ".env") -> None:
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


@dataclass
class DiscoverySettings:
    db_path: str = "outzaar_discovery.db"
    database_url: str = ""

    @property
    def effective_db_url(self) -> str:
        raw = self.database_url or self.db_path
        return normalize_database_url(raw)

    @classmethod
    def from_env(cls) -> "DiscoverySettings":
        _load_dotenv()
        e = os.environ.get
        return cls(
            db_path=e("DISCOVERY_DB_PATH", "outzaar_discovery.db"),
            database_url=e("DISCOVERY_DATABASE_URL", "") or e("DATABASE_URL", ""),
        )
