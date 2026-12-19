"""PostgreSQL & SQLite persistence via SQLAlchemy Core. Thread-safe for the engine's worker pools."""
from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from sqlalchemy import and_, case, func, insert, inspect, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .config import DiscoverySettings
from .db import build_engine
from .models import (
    Base,
    Company,
    CompanySource,
    DiscoveryQuery,
    DiscoveryRun,
    ProviderError,
    RawResult,
    RunCompany,
)
from .normalize import NormalizedItem

RUN_COUNTERS = {
    "queries_done", "queries_failed", "raw_count", "unique_count", "new_count",
    "duplicate_count", "unresolved_count", "listing_count", "extracted_count",
    "resolved_count", "error_count", "queries_total",
}

_COMPANY_MIGRATIONS = [
    ("phone_norm", "TEXT DEFAULT ''"),
    ("category", "TEXT DEFAULT ''"),
    ("rating", "REAL"),
    ("reviews_count", "INTEGER"),
    ("place_id", "TEXT DEFAULT ''"),
    ("maps_url", "TEXT DEFAULT ''"),
    ("latitude", "REAL"),
    ("longitude", "REAL"),
    ("icp_fit_score", "INTEGER DEFAULT 0"),
    ("icp_fit_reason", "TEXT DEFAULT ''"),
]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, dsn: str | None = None):
        target = dsn if dsn is not None else DiscoverySettings.from_env().effective_db_url
        self.engine = build_engine(target)
        self.is_postgres = self.engine.dialect.name == "postgresql"
        self._has_trgm = False
        self.lock = threading.RLock()
        with self.lock:
            self._ensure_schema()

    def _ensure_schema(self) -> None:
        insp = inspect(self.engine)
        if insp.has_table("companies"):
            existing = {c["name"] for c in insp.get_columns("companies")}
            missing = [(col, col_def) for col, col_def in _COMPANY_MIGRATIONS if col not in existing]
            if missing:
                with self.engine.begin() as conn:
                    for col, col_def in missing:
                        conn.execute(text(f"ALTER TABLE companies ADD COLUMN {col} {col_def}"))
        Base.metadata.create_all(bind=self.engine)
        if self.is_postgres:
            self._ensure_postgres_search_indexes()

    def _ensure_postgres_search_indexes(self) -> None:
        try:
            with self.engine.begin() as conn:
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
                conn.execute(text(
                    "CREATE INDEX IF NOT EXISTS ix_c_city_state_norm ON companies (city_norm, state_norm)"
                ))
                conn.execute(text(
                    "CREATE INDEX IF NOT EXISTS ix_c_fts ON companies USING GIN ("
                    "to_tsvector('english', coalesce(name,'') || ' ' || coalesce(category,'') || ' ' || "
                    "coalesce(description,'') || ' ' || coalesce(address,'')))"
                ))
                conn.execute(text(
                    "CREATE INDEX IF NOT EXISTS ix_c_name_trgm ON companies USING GIN (name_norm gin_trgm_ops)"
                ))
                conn.execute(text(
                    "CREATE INDEX IF NOT EXISTS ix_c_cat_trgm ON companies USING GIN (category gin_trgm_ops)"
                ))
            self._has_trgm = True
        except Exception:
            self._has_trgm = False

    @contextmanager
    def tx(self):
        with self.lock:
            with self.engine.begin() as conn:
                yield conn

    def _all(self, stmt, params=None) -> list[dict]:
        with self.lock:
            with self.engine.connect() as conn:
                if isinstance(stmt, str):
                    res = conn.execute(text(stmt), params or {})
                else:
                    res = conn.execute(stmt)
                return [dict(r._mapping) for r in res.fetchall()]

    def _one(self, stmt, params=None) -> dict | None:
        rows = self._all(stmt, params)
        return rows[0] if rows else None

    def _insert_ignore(self, conn, table, values: dict, conflict_cols: list[str]) -> int:
        if self.is_postgres:
            stmt = pg_insert(table).values(**values).on_conflict_do_nothing(index_elements=conflict_cols)
        else:
            stmt = sqlite_insert(table).values(**values).on_conflict_do_nothing(index_elements=conflict_cols)
        return int(conn.execute(stmt).rowcount or 0)

    # ---- runs -----------------------------------------------------------
    def create_run(self, icp_text: str, options: dict) -> int:
        with self.tx() as conn:
            res = conn.execute(
                insert(DiscoveryRun)
                .values(icp_text=icp_text, options_json=json.dumps(options), created_at=now())
                .returning(DiscoveryRun.id)
            )
            return int(res.scalar_one())

    def get_run(self, run_id: int) -> dict | None:
        return self._one(select(DiscoveryRun).where(DiscoveryRun.id == run_id))

    def list_runs(self, limit: int = 50, offset: int = 0) -> list[dict]:
        return self._all(
            select(DiscoveryRun).order_by(DiscoveryRun.id.desc()).limit(limit).offset(offset)
        )

    def update_run(self, run_id: int, **fields) -> None:
        if not fields:
            return
        with self.tx() as conn:
            conn.execute(update(DiscoveryRun).where(DiscoveryRun.id == run_id).values(**fields))

    def bump_run(self, conn, run_id: int, **deltas) -> None:
        """Increment counters inside an open transaction."""
        if not deltas:
            return
        values = {}
        for k, v in deltas.items():
            assert k in RUN_COUNTERS, k
            col = getattr(DiscoveryRun, k)
            values[k] = func.coalesce(col, 0) + int(v)
        conn.execute(update(DiscoveryRun).where(DiscoveryRun.id == run_id).values(**values))

    def bump(self, run_id: int, **deltas) -> None:
        with self.tx() as conn:
            self.bump_run(conn, run_id, **deltas)

    # ---- queries / errors -----------------------------------------------
    def add_queries(self, run_id: int, provider: str, queries: list[tuple[str, dict]]) -> list[int]:
        ids: list[int] = []
        ts = now()
        with self.tx() as conn:
            for q_text, params in queries:
                res = conn.execute(
                    insert(DiscoveryQuery)
                    .values(
                        run_id=run_id,
                        provider=provider,
                        query_text=q_text,
                        params_json=json.dumps(params),
                        created_at=ts,
                    )
                    .returning(DiscoveryQuery.id)
                )
                ids.append(int(res.scalar_one()))
            self.bump_run(conn, run_id, queries_total=len(ids))
        return ids

    def update_query(self, qid: int, **fields) -> None:
        if not fields:
            return
        with self.tx() as conn:
            conn.execute(update(DiscoveryQuery).where(DiscoveryQuery.id == qid).values(**fields))

    def add_error(self, run_id: int, provider: str | None, query_id: int | None, message: str) -> None:
        with self.tx() as conn:
            conn.execute(
                insert(ProviderError).values(
                    run_id=run_id,
                    provider=provider,
                    query_id=query_id,
                    message=message[:1000],
                    created_at=now(),
                )
            )
            self.bump_run(conn, run_id, error_count=1)

    def list_queries(self, run_id: int, provider=None, status=None, limit: int = 100, offset: int = 0) -> list[dict]:
        stmt = select(DiscoveryQuery).where(DiscoveryQuery.run_id == run_id)
        if provider:
            stmt = stmt.where(DiscoveryQuery.provider == provider)
        if status:
            stmt = stmt.where(DiscoveryQuery.status == status)
        return self._all(stmt.order_by(DiscoveryQuery.id).limit(limit).offset(offset))

    def query_status_counts(self, run_id: int) -> dict[str, int]:
        rows = self._all(
            select(DiscoveryQuery.status, func.count().label("n"))
            .where(DiscoveryQuery.run_id == run_id)
            .group_by(DiscoveryQuery.status)
        )
        return {r["status"]: int(r["n"]) for r in rows}

    def list_errors(self, run_id: int, limit: int = 100, offset: int = 0) -> list[dict]:
        return self._all(
            select(ProviderError)
            .where(ProviderError.run_id == run_id)
            .order_by(ProviderError.id)
            .limit(limit)
            .offset(offset)
        )

    # ---- dedup + ingest ---------------------------------------------------
    def _find_company(self, conn, provider: str, n: NormalizedItem) -> tuple[int | None, str]:
        place_id = getattr(n, "place_id", "") or ""
        phone_norm = getattr(n, "phone_norm", "") or ""
        if place_id:
            r = conn.execute(select(Company.id).where(Company.place_id == place_id).limit(1)).fetchone()
            if r:
                return int(r[0]), "place_id"
        if n.domain:
            r = conn.execute(select(Company.id).where(Company.domain == n.domain).limit(1)).fetchone()
            if r:
                return int(r[0]), "domain"
        if n.source_id:
            r = conn.execute(
                select(CompanySource.company_id).where(
                    and_(CompanySource.provider == provider, CompanySource.source_id == n.source_id)
                )
            ).fetchone()
            if r:
                return int(r[0]), "source_id"
        if phone_norm and n.name_norm:
            rows = conn.execute(
                select(Company.id, Company.domain).where(
                    and_(Company.phone_norm == phone_norm, Company.name_norm == n.name_norm)
                )
            ).fetchall()
            for r in rows:
                if r[1] and n.domain and r[1] != n.domain:
                    continue
                return int(r[0]), "phone_name"
        if n.name_norm:
            if n.city_norm:
                rows = conn.execute(
                    select(Company.id, Company.domain).where(
                        and_(Company.name_norm == n.name_norm, Company.city_norm == n.city_norm)
                    )
                ).fetchall()
            else:
                rows = conn.execute(
                    select(Company.id, Company.domain).where(
                        and_(
                            Company.name_norm == n.name_norm,
                            Company.city_norm == "",
                            Company.state_norm == n.state_norm,
                        )
                    )
                ).fetchall()
            for r in rows:
                if r[1] and n.domain and r[1] != n.domain:
                    continue
                return int(r[0]), "name_location"
        return None, ""

    def ingest_item(
        self,
        run_id: int,
        query_id: int,
        provider: str,
        query_text: str,
        page: int,
        n: NormalizedItem,
        raw: dict,
        confidence: str,
    ) -> dict:
        """Store one raw result and resolve it to a unique company. One transaction, all-or-nothing."""
        ts = now()
        phone_norm = getattr(n, "phone_norm", "") or ""
        category = getattr(n, "category", "") or ""
        rating = getattr(n, "rating", None)
        reviews_count = getattr(n, "reviews_count", None)
        place_id = getattr(n, "place_id", "") or ""
        maps_url = getattr(n, "maps_url", "") or ""
        latitude = getattr(n, "latitude", None)
        longitude = getattr(n, "longitude", None)
        icp_fit_score = int(getattr(n, "icp_fit_score", 0) or 0)
        icp_fit_reason = getattr(n, "icp_fit_reason", "") or ""

        with self.tx() as conn:
            company_id, created, matched_by, in_run_new = None, False, "", False
            if n.resolvable:
                company_id, matched_by = self._find_company(conn, provider, n)
                if company_id is None:
                    res = conn.execute(
                        insert(Company)
                        .values(
                            name=n.name,
                            name_norm=n.name_norm,
                            domain=n.domain,
                            website=n.website,
                            city=n.city,
                            city_norm=n.city_norm,
                            state=n.state,
                            state_norm=n.state_norm,
                            phone=n.phone,
                            phone_norm=phone_norm,
                            address=n.address,
                            description=n.description,
                            category=category,
                            rating=rating,
                            reviews_count=reviews_count,
                            place_id=place_id,
                            maps_url=maps_url,
                            latitude=latitude,
                            longitude=longitude,
                            icp_fit_score=icp_fit_score,
                            icp_fit_reason=icp_fit_reason,
                            confidence=confidence,
                            first_run_id=run_id,
                            created_at=ts,
                            updated_at=ts,
                        )
                        .returning(Company.id)
                    )
                    company_id, created, matched_by = int(res.scalar_one()), True, "new"
                else:
                    def _fill(col, val):
                        return func.coalesce(func.nullif(col, ""), val)

                    conn.execute(
                        update(Company)
                        .where(Company.id == company_id)
                        .values(
                            name=_fill(Company.name, n.name),
                            name_norm=_fill(Company.name_norm, n.name_norm),
                            domain=_fill(Company.domain, n.domain),
                            website=_fill(Company.website, n.website),
                            city=_fill(Company.city, n.city),
                            city_norm=_fill(Company.city_norm, n.city_norm),
                            state=_fill(Company.state, n.state),
                            state_norm=_fill(Company.state_norm, n.state_norm),
                            phone=_fill(Company.phone, n.phone),
                            phone_norm=_fill(Company.phone_norm, phone_norm),
                            address=_fill(Company.address, n.address),
                            description=_fill(Company.description, n.description),
                            category=_fill(Company.category, category),
                            rating=func.coalesce(Company.rating, rating),
                            reviews_count=case(
                                (
                                    or_(Company.reviews_count.is_(None), reviews_count > Company.reviews_count),
                                    reviews_count,
                                ),
                                else_=Company.reviews_count,
                            ) if reviews_count is not None else Company.reviews_count,
                            place_id=_fill(Company.place_id, place_id),
                            maps_url=_fill(Company.maps_url, maps_url),
                            latitude=func.coalesce(Company.latitude, latitude),
                            longitude=func.coalesce(Company.longitude, longitude),
                            icp_fit_reason=case(
                                (icp_fit_score > func.coalesce(Company.icp_fit_score, 0), icp_fit_reason),
                                else_=Company.icp_fit_reason,
                            ),
                            icp_fit_score=case(
                                (icp_fit_score > func.coalesce(Company.icp_fit_score, 0), icp_fit_score),
                                else_=Company.icp_fit_score,
                            ),
                            confidence="high" if confidence == "high" else Company.confidence,
                            updated_at=ts,
                        )
                    )
                if n.source_id:
                    self._insert_ignore(
                        conn,
                        CompanySource,
                        {
                            "company_id": company_id,
                            "provider": provider,
                            "source_id": n.source_id,
                            "source_url": n.source_url,
                            "run_id": run_id,
                            "created_at": ts,
                        },
                        ["provider", "source_id"],
                    )
                in_run_new = (
                    self._insert_ignore(
                        conn,
                        RunCompany,
                        {"run_id": run_id, "company_id": company_id},
                        ["run_id", "company_id"],
                    )
                    == 1
                )
            is_dup = bool(company_id) and not in_run_new
            conn.execute(
                insert(RawResult).values(
                    run_id=run_id,
                    query_id=query_id,
                    provider=provider,
                    query_text=query_text,
                    page=page,
                    source_id=n.source_id,
                    source_url=n.source_url,
                    name=n.name,
                    website=n.website,
                    city=n.city,
                    state=n.state,
                    company_id=company_id,
                    is_duplicate=int(is_dup),
                    matched_by=matched_by,
                    note=n.note,
                    raw_json=json.dumps(raw, default=str)[:20000],
                    created_at=ts,
                )
            )
            self.bump_run(
                conn,
                run_id,
                raw_count=1,
                unique_count=1 if in_run_new else 0,
                new_count=1 if created else 0,
                duplicate_count=1 if is_dup else 0,
                unresolved_count=0 if company_id else 1,
            )
        return {"company_id": company_id, "created": created, "duplicate": is_dup, "matched_by": matched_by}

    # ---- reads & search ---------------------------------------------------
    def list_available_cities(self) -> list[str]:
        stmt = (
            select(func.distinct(Company.city))
            .where(
                and_(
                    Company.city.is_not(None),
                    Company.city != "",
                    or_(
                        and_(Company.category.is_not(None), Company.category != ""),
                        and_(Company.description.is_not(None), Company.description != ""),
                    ),
                )
            )
            .order_by(Company.city)
        )
        with self.lock:
            with self.engine.connect() as conn:
                return [str(r[0]) for r in conn.execute(stmt).fetchall() if r[0]]

    def search_company_candidates(
        self,
        *,
        cities: set[str] | None = None,
        states: set[str] | None = None,
        query_text: str = "",
        limit: int = 200,
    ) -> list[dict]:
        """Push location filtering + Postgres FTS/trigram ranking into SQL."""
        conditions = [
            or_(
                and_(Company.category.is_not(None), Company.category != ""),
                and_(Company.description.is_not(None), Company.description != ""),
            )
        ]
        loc_conds = []
        if cities:
            loc_conds.append(Company.city_norm.in_(sorted(cities)))
        if states:
            loc_conds.append(Company.state_norm.in_(sorted(states)))
        if loc_conds:
            conditions.append(or_(*loc_conds))

        if self.is_postgres and query_text.strip():
            q_clean = query_text.strip()
            tsv = func.to_tsvector(
                "english",
                func.coalesce(Company.name, "")
                + " "
                + func.coalesce(Company.category, "")
                + " "
                + func.coalesce(Company.description, "")
                + " "
                + func.coalesce(Company.address, ""),
            )
            tsq = func.websearch_to_tsquery("english", q_clean)
            fts_rank = func.ts_rank_cd(tsv, tsq)
            if self._has_trgm:
                trgm_score = func.greatest(
                    func.similarity(func.coalesce(Company.name_norm, ""), q_clean.lower()),
                    func.similarity(func.coalesce(Company.category, ""), q_clean),
                )
                score_expr = fts_rank * 2.0 + trgm_score
            else:
                score_expr = fts_rank

            stmt = (
                select(Company, score_expr.label("sql_text_score"))
                .where(and_(*conditions))
                .order_by(
                    score_expr.desc(),
                    func.coalesce(Company.icp_fit_score, 0).desc(),
                    func.coalesce(Company.reviews_count, 0).desc(),
                    Company.id.asc(),
                )
                .limit(limit)
            )
            return self._all(stmt)

        stmt = (
            select(Company)
            .where(and_(*conditions))
            .order_by(
                func.coalesce(Company.icp_fit_score, 0).desc(),
                func.coalesce(Company.reviews_count, 0).desc(),
                Company.id.asc(),
            )
            .limit(limit)
        )
        return self._all(stmt)

    def list_companies(self, run_id=None, q=None, limit: int = 100, offset: int = 0) -> list[dict]:
        stmt = select(Company)
        if run_id is not None:
            stmt = stmt.join(RunCompany, RunCompany.company_id == Company.id).where(RunCompany.run_id == run_id)
        if q:
            pat = f"%{q.lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(func.coalesce(Company.name, "")).like(pat),
                    func.lower(func.coalesce(Company.domain, "")).like(pat),
                    func.lower(func.coalesce(Company.category, "")).like(pat),
                )
            )
        stmt = stmt.order_by(Company.id).limit(limit).offset(offset)
        rows = self._all(stmt)
        if not rows:
            return rows
        company_ids = [r["id"] for r in rows]
        src_rows = self._all(
            select(
                CompanySource.company_id,
                CompanySource.provider,
                CompanySource.source_id,
                CompanySource.source_url,
            ).where(CompanySource.company_id.in_(company_ids))
        )
        by_cid: dict[int, list[dict]] = {}
        for s in src_rows:
            by_cid.setdefault(s["company_id"], []).append(
                {"provider": s["provider"], "source_id": s["source_id"], "source_url": s["source_url"]}
            )
        for r in rows:
            r["sources"] = by_cid.get(r["id"], [])
        return rows

    def list_raw(self, run_id: int, provider=None, limit: int = 100, offset: int = 0) -> list[dict]:
        stmt = select(RawResult).where(RawResult.run_id == run_id)
        if provider:
            stmt = stmt.where(RawResult.provider == provider)
        return self._all(stmt.order_by(RawResult.id).limit(limit).offset(offset))

    def provider_breakdown(self, run_id: int) -> list[dict]:
        raw_count_sub = (
            select(func.count())
            .select_from(RawResult)
            .where(and_(RawResult.run_id == DiscoveryQuery.run_id, RawResult.provider == DiscoveryQuery.provider))
            .correlate(DiscoveryQuery)
            .scalar_subquery()
        )
        comp_count_sub = (
            select(func.count(func.distinct(RawResult.company_id)))
            .select_from(RawResult)
            .where(
                and_(
                    RawResult.run_id == DiscoveryQuery.run_id,
                    RawResult.provider == DiscoveryQuery.provider,
                    RawResult.company_id.is_not(None),
                )
            )
            .correlate(DiscoveryQuery)
            .scalar_subquery()
        )
        stmt = (
            select(
                DiscoveryQuery.provider,
                func.count().label("queries"),
                func.coalesce(func.sum(case((DiscoveryQuery.status == "done", 1), else_=0)), 0).label("done"),
                func.coalesce(func.sum(case((DiscoveryQuery.status == "partial", 1), else_=0)), 0).label("partial"),
                func.coalesce(func.sum(case((DiscoveryQuery.status == "failed", 1), else_=0)), 0).label("failed"),
                func.coalesce(func.sum(case((DiscoveryQuery.status == "skipped", 1), else_=0)), 0).label("skipped"),
                func.coalesce(raw_count_sub, 0).label("raw_results"),
                func.coalesce(comp_count_sub, 0).label("companies"),
            )
            .where(DiscoveryQuery.run_id == run_id)
            .group_by(DiscoveryQuery.provider, DiscoveryQuery.run_id)
        )
        rows = self._all(stmt)
        for r in rows:
            for k in ("queries", "done", "partial", "failed", "skipped", "raw_results", "companies"):
                r[k] = int(r[k] or 0)
        return rows

    def count_companies(self, run_id=None) -> int:
        if run_id is not None:
            row = self._one(select(func.count().label("n")).select_from(RunCompany).where(RunCompany.run_id == run_id))
            return int(row["n"]) if row else 0
        row = self._one(select(func.count().label("n")).select_from(Company))
        return int(row["n"]) if row else 0

    # ---- website resolution helpers ---------------------------------------
    def find_unresolved_companies(self, run_id: int, limit: int = 500) -> list[dict]:
        """Return companies in this run that have a name but no domain yet."""
        stmt = (
            select(Company.id, Company.name, Company.city, Company.state)
            .join(RunCompany, RunCompany.company_id == Company.id)
            .where(
                and_(
                    RunCompany.run_id == run_id,
                    or_(Company.domain.is_(None), Company.domain == ""),
                    Company.name.is_not(None),
                    Company.name != "",
                )
            )
            .order_by(Company.id)
            .limit(limit)
        )
        return self._all(stmt)

    def update_company_domain(self, company_id: int, domain: str, website: str) -> bool:
        """Fill domain/website for a company that previously had none. Returns True if updated."""
        with self.tx() as conn:
            res = conn.execute(
                update(Company)
                .where(
                    and_(
                        Company.id == company_id,
                        or_(Company.domain.is_(None), Company.domain == ""),
                    )
                )
                .values(domain=domain, website=website, updated_at=now())
            )
        return (res.rowcount or 0) > 0
