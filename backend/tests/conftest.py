from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from controllers import (
    booking_controller,
    conversation_controller,
    session_controller,
)
from db.audit_store import AuditStore
from orchestrator.session_memory import clear_fallback_store
from routes import analytics as analytics_route
from routes import health as health_route


@pytest.fixture(autouse=True)
async def isolated_audit_store(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AuditStore]:
    """Provide an isolated in-memory SQLite AuditStore for every test."""
    clear_fallback_store()
    store = AuditStore("sqlite+aiosqlite:///:memory:")
    await store.init_db()
    monkeypatch.setattr(conversation_controller, "_audit", store)
    monkeypatch.setattr(session_controller, "_audit", store)
    monkeypatch.setattr(booking_controller, "_audit", store)
    monkeypatch.setattr(analytics_route, "_audit", store)
    monkeypatch.setattr(health_route, "audit_store", store)
    try:
        yield store
    finally:
        clear_fallback_store()
        await store.close()
