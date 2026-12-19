"""Thread-safe in-process SSE event bus for live UI updates (scoped by tenant_id)."""
from __future__ import annotations

import asyncio
import json
import threading
from contextlib import contextmanager
from typing import Any, Iterator


class EventBus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[str], str | None]] = []

    @contextmanager
    def subscribe(self, tenant_id: str | None = None) -> Iterator[asyncio.Queue[str]]:
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
        entry = (loop, q, tenant_id)
        with self._lock:
            self._subs.append(entry)
        try:
            yield q
        finally:
            with self._lock:
                if entry in self._subs:
                    self._subs.remove(entry)

    def publish(self, event: dict[str, Any], tenant_id: str | None = None) -> None:
        payload = f"data: {json.dumps(event)}\n\n"
        with self._lock:
            subs = list(self._subs)
        for loop, q, sub_tenant in subs:
            if tenant_id is not None and sub_tenant is not None and sub_tenant != tenant_id:
                continue
            if loop.is_closed():
                continue

            def _put(queue: asyncio.Queue[str] = q, data: str = payload) -> None:
                if queue.full():
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    queue.put_nowait(data)
                except asyncio.QueueFull:
                    pass

            try:
                loop.call_soon_threadsafe(_put)
            except RuntimeError:
                pass


event_bus = EventBus()
