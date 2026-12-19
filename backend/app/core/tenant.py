"""Tenant resolution via Supabase Auth JWT (with local dev fallback when unconfigured)."""
from __future__ import annotations

import httpx
import jwt
from fastapi import Header, HTTPException

from backend.app.core.config import settings


def auth_enabled() -> bool:
    return bool(settings.SUPABASE_JWT_SECRET or (settings.SUPABASE_URL and settings.SUPABASE_ANON_KEY))


def verify_supabase_token(token: str) -> str:
    """Validate a Supabase access token and return the tenant/user ID."""
    if not token:
        raise HTTPException(status_code=401, detail="Missing bearer token")

    secret = (settings.SUPABASE_JWT_SECRET or "").strip()
    if secret:
        try:
            payload = jwt.decode(
                token,
                secret,
                algorithms=["HS256"],
                audience="authenticated",
            )
            tenant = (
                (payload.get("app_metadata") or {}).get("tenant_id")
                or (payload.get("user_metadata") or {}).get("tenant_id")
                or payload.get("sub")
            )
            if not tenant:
                raise HTTPException(status_code=401, detail="Token missing subject")
            return str(tenant)[:64]
        except jwt.PyJWTError as e:
            raise HTTPException(status_code=401, detail=f"Invalid token: {e}")

    # Fallback: verify via Supabase Auth REST endpoint when only URL + ANON_KEY are set
    try:
        r = httpx.get(
            f"{settings.SUPABASE_URL.rstrip('/')}/auth/v1/user",
            headers={
                "Authorization": f"Bearer {token}",
                "apikey": settings.SUPABASE_ANON_KEY,
            },
            timeout=5,
        )
        if r.status_code != 200:
            raise HTTPException(status_code=401, detail="Invalid or expired Supabase session")
        user = r.json()
        tenant = (
            (user.get("app_metadata") or {}).get("tenant_id")
            or (user.get("user_metadata") or {}).get("tenant_id")
            or user.get("id")
        )
        if not tenant:
            raise HTTPException(status_code=401, detail="User ID missing")
        return str(tenant)[:64]
    except HTTPException:
        raise
    except httpx.HTTPError:
        raise HTTPException(status_code=503, detail="Could not reach Supabase Auth")


def get_tenant_id(
    authorization: str | None = Header(default=None),
    x_tenant_id: str | None = Header(default=None),
) -> str:
    if auth_enabled():
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(status_code=401, detail="Authentication required")
        return verify_supabase_token(authorization.split(" ", 1)[1].strip())

    cleaned = (x_tenant_id or "").strip()
    return cleaned[:64] or "default"


def resolve_sse_tenant(token: str | None) -> str:
    """Resolve tenant for EventSource (/api/events?token=...) since browsers can't set headers."""
    if auth_enabled():
        if not token:
            raise HTTPException(status_code=401, detail="Authentication required")
        return verify_supabase_token(token.strip())
    return "default"
