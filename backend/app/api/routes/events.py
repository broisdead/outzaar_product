"""Server-Sent Events (SSE) endpoint for real-time conversation and delivery updates."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from backend.app.core.tenant import resolve_sse_tenant
from backend.app.services.events import event_bus

router = APIRouter()


@router.get("/events")
async def stream_events(request: Request, token: str | None = Query(default=None)):
    tenant_id = resolve_sse_tenant(token)

    async def generator():
        with event_bus.subscribe(tenant_id=tenant_id) as queue:
            yield ": connected\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=25.0)
                    yield msg
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
