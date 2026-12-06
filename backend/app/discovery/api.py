"""FastAPI routes for discovery. Mount with:  app.include_router(discovery_router, prefix="/api")"""
from __future__ import annotations

import csv
import io
import json
import time

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import get_engine
from .adapters import company_to_prospect
from .icp import interpret_icp
from .search_engine import analyze_icp_profile, improve_icp_text, list_available_locations, search_prospects_db

router = APIRouter()


class RunRequest(BaseModel):
    icp_text: str = Field(min_length=3)
    providers: list[str] | None = None            # default: all enabled
    cities: list[str] | None = None               # extra cities on top of the ICP's
    states: list[str] | None = None
    max_queries_per_provider: int | None = Field(None, ge=1, le=5000)
    max_pages: int | None = Field(None, ge=1, le=20)
    target_unique: int | None = Field(None, ge=1)  # stop early once this many unique companies found
    use_ollama: bool = True


def _run_or_404(run_id: int) -> dict:
    run = get_engine().store.get_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return run


def _run_view(run: dict) -> dict:
    st = get_engine().store
    counts = {r["status"]: r["n"] for r in st._all(
        "SELECT status, COUNT(*) n FROM discovery_queries WHERE run_id=? GROUP BY status", (run["id"],))}
    finished = sum(counts.get(k, 0) for k in ("done", "partial", "failed", "skipped"))
    run = dict(run)
    run["options"] = json.loads(run.pop("options_json") or "{}")
    run["icp_spec"] = json.loads(run.pop("icp_spec_json") or "{}")
    run["query_status_counts"] = counts
    run["progress"] = round(finished / run["queries_total"], 3) if run["queries_total"] else 0.0
    return run


@router.get("/discovery/providers")
def providers():
    e = get_engine()
    return [{"name": p.name, "kind": p.kind, "confidence": p.confidence} for p in e.providers]


@router.post("/discovery/runs", status_code=202)
def start_run(req: RunRequest):
    e = get_engine()
    opts = req.model_dump(exclude={"icp_text"}, exclude_none=True)
    run_id = e.create_run(req.icp_text, opts)
    e.start_background(run_id)
    return _run_view(e.store.get_run(run_id))


@router.get("/discovery/runs")
def list_runs(limit: int = Query(50, le=200), offset: int = 0):
    return [_run_view(r) for r in get_engine().store.list_runs(limit, offset)]


@router.get("/discovery/runs/{run_id}")
def get_run(run_id: int):
    v = _run_view(_run_or_404(run_id))
    v["providers"] = get_engine().store.provider_breakdown(run_id)
    return v


@router.post("/discovery/runs/{run_id}/cancel")
def cancel_run(run_id: int):
    _run_or_404(run_id)
    get_engine().cancel(run_id)
    return {"ok": True}


@router.get("/discovery/runs/{run_id}/queries")
def run_queries(run_id: int, provider: str | None = None, status: str | None = None,
                limit: int = Query(100, le=1000), offset: int = 0):
    _run_or_404(run_id)
    return get_engine().store.list_queries(run_id, provider, status, limit, offset)


@router.get("/discovery/runs/{run_id}/errors")
def run_errors(run_id: int, limit: int = Query(100, le=1000), offset: int = 0):
    _run_or_404(run_id)
    return get_engine().store.list_errors(run_id, limit, offset)


@router.get("/discovery/runs/{run_id}/raw-results")
def run_raw(run_id: int, provider: str | None = None, limit: int = Query(100, le=1000), offset: int = 0):
    _run_or_404(run_id)
    return get_engine().store.list_raw(run_id, provider, limit, offset)


@router.get("/discovery/runs/{run_id}/companies")
def run_companies(run_id: int, q: str | None = None, limit: int = Query(100, le=1000), offset: int = 0):
    _run_or_404(run_id)
    st = get_engine().store
    return {"total": st.count_companies(run_id), "items": st.list_companies(run_id, q, limit, offset)}


@router.get("/discovery/runs/{run_id}/companies.csv")
def export_csv(run_id: int):
    _run_or_404(run_id)
    st = get_engine().store
    cols = ["id", "name", "domain", "website", "city", "state", "country", "phone", "address", "confidence"]

    def gen():
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(cols + ["sources"])
        yield buf.getvalue(); buf.seek(0); buf.truncate()
        offset = 0
        while True:
            rows = st.list_companies(run_id, None, 1000, offset)
            if not rows:
                return
            for r in rows:
                w.writerow([r.get(c, "") for c in cols] + [";".join(s["provider"] for s in r["sources"])])
            yield buf.getvalue(); buf.seek(0); buf.truncate()
            offset += 1000

    return StreamingResponse(gen(), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="discovery_run_{run_id}.csv"'})


# ---- frontend contract (src/services/api.ts) --------------------------------------------------

class TextBody(BaseModel):
    text: str


@router.post("/icp/analyze")
def analyze_icp(body: TextBody):
    """IcpProfile for the 'OUTZAAR understands' panel using local Ollama + rule-based fallback."""
    profile, _ = analyze_icp_profile(body.text)
    return profile


@router.post("/icp/improve")
def improve_icp(body: TextBody):
    """Rewrite a vague ICP into a sharper ICP + updated IcpProfile."""
    return improve_icp_text(body.text)


@router.get("/prospects/locations")
def prospect_locations():
    """Return available cities in the company database for pre-search filtering."""
    return list_available_locations(get_engine().store)


class ProspectSearch(BaseModel):
    icp_text: str | None = None
    text: str | None = None
    icp: dict | None = None
    industry: str | None = None
    location: str | None = None
    min_fit_score: int = Field(55, ge=0, le=100)
    limit: int = Field(30, ge=1, le=500)


@router.post("/prospects/search")
def prospects_search(body: ProspectSearch):
    """Database-first hybrid search (TF-IDF vector + rules) returning Prospect[]."""
    icp = body.icp or {}
    text = (
        body.icp_text
        or body.text
        or " ".join(
            str(x)
            for x in (
                icp.get("industry") or body.industry,
                icp.get("potentialNeed"),
                icp.get("location") or body.location,
                icp.get("companySize"),
            )
            if x
        )
    )
    if len(text.strip()) < 3:
        raise HTTPException(422, "No ICP text supplied")
    e = get_engine()
    return search_prospects_db(
        e.store,
        text,
        profile=body.icp,
        limit=body.limit,
        min_fit_score=body.min_fit_score,
        location_override=body.location,
    )
