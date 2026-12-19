"""FastAPI routes for ICP analysis and DB-backed prospect search."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..core.tenant import get_tenant_id
from . import get_store
from .search_engine import (
    analyze_icp_profile,
    improve_icp_text,
    list_available_locations,
    search_prospects_db,
)

router = APIRouter()


class TextBody(BaseModel):
    text: str


@router.post("/icp/analyze")
def analyze_icp(body: TextBody, _tenant_id: str = Depends(get_tenant_id)):
    """IcpProfile for the 'OUTZAAR understands' panel using Gemini/Groq + rule-based fallback."""
    profile, _ = analyze_icp_profile(body.text)
    return profile


@router.post("/icp/improve")
def improve_icp(body: TextBody, _tenant_id: str = Depends(get_tenant_id)):
    """Rewrite a vague ICP into a sharper ICP + updated IcpProfile."""
    return improve_icp_text(body.text)


@router.get("/prospects/locations")
def prospect_locations(_tenant_id: str = Depends(get_tenant_id)):
    """Return available cities in the company database for pre-search filtering."""
    return list_available_locations(get_store())


class ProspectSearch(BaseModel):
    icp_text: str | None = None
    text: str | None = None
    icp: dict | None = None
    industry: str | None = None
    location: str | None = None
    min_fit_score: int = Field(55, ge=0, le=100)
    limit: int = Field(30, ge=1, le=500)


@router.post("/prospects/search")
def prospects_search(body: ProspectSearch, _tenant_id: str = Depends(get_tenant_id)):
    """Database-first hybrid search (Postgres FTS/trigram + TF-IDF + rules) returning Prospect[]."""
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
    return search_prospects_db(
        get_store(),
        text,
        profile=body.icp,
        limit=body.limit,
        min_fit_score=body.min_fit_score,
        location_override=body.location,
    )
