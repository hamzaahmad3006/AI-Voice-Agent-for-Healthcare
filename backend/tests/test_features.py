"""Tests for Demo LLM E2E, Redis fallback, analytics, cancel flow, and LiveKit tokens."""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from config import settings
from main import app
from mocks import fhir_mock, talkehr_mock
from models.fsm_state import ConversationSession, FSMState, SessionSlots
from orchestrator.session_memory import SessionMemory
from utils.crypto import verify_hs256_jwt

client = TestClient(app)


# ---------------------------------------------------------------------------
# End-to-end zero-config Demo Mode booking + analytics + cancellation
# ---------------------------------------------------------------------------


def test_full_demo_mode_booking_analytics_and_cancel_flow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Complete an entire call via HTTP with DemoLLMClient + in-memory fallback (no Redis/Groq)."""
    fhir_mock.reset()
    talkehr_mock.reset()
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "redis_url", "redis://127.0.0.1:1")

    start_resp = client.post("/sessions")
    assert start_resp.status_code == 201
    assert "X-Request-ID" in start_resp.headers
    start_data = start_resp.json()
    assert start_data["demo_mode"] is True
    sid = start_data["session_id"]

    turns = [
        "Yes, I consent",
        "Sarah Johnson 1985-04-12 5550001001",
        "Continue",
        "Annual checkup at Downtown",
        "Search slots",
        "Option 1",
        "BlueCross MBR12345",
        "Yes, confirm booking",
        "Confirm booking",
    ]
    last_turn: dict[str, object] = {}
    for utterance in turns:
        resp = client.post(f"/sessions/{sid}/turn", json={"text": utterance})
        assert resp.status_code == 200
        last_turn = resp.json()

    assert last_turn["session_ended"] is True
    assert last_turn["booking_confirmed"] is True
    assert isinstance(last_turn["confirmation_code"], str)
    assert last_turn["confirmation_code"].startswith("CONF-")

    # Verify full persisted session audit log
    detail_resp = client.get(f"/sessions/{sid}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["outcome"] == "booked"
    assert len(detail["turns"]) >= 9
    assert len(detail["consent_events"]) == 2
    assert len(detail["tool_calls"]) >= 4

    # Verify appointments listing
    appts_resp = client.get("/appointments")
    assert appts_resp.status_code == 200
    appts = appts_resp.json()
    assert len(appts) == 1
    assert appts[0]["session_id"] == sid
    assert appts[0]["status"] == "booked"

    # Verify analytics summary
    analytics_resp = client.get("/analytics/summary")
    assert analytics_resp.status_code == 200
    summary = analytics_resp.json()
    assert summary["total_sessions"] == 1
    assert summary["booked_sessions"] == 1
    assert summary["booking_conversion_rate"] == 100.0
    assert summary["consent_grant_rate"] == 100.0
    assert len(summary["tool_metrics"]) >= 4

    # Cancel appointment and verify slot released & status updated
    cancel_resp = client.post(f"/sessions/{sid}/booking/cancel")
    assert cancel_resp.status_code == 200
    cancelled = cancel_resp.json()
    assert cancelled["status"] == "cancelled"

    appts_after = client.get("/appointments").json()
    assert appts_after[0]["status"] == "cancelled"


# ---------------------------------------------------------------------------
# SessionMemory Redis fallback
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_session_memory_falls_back_to_memory_when_redis_unreachable() -> None:
    memory = SessionMemory()
    broken_redis = MagicMock()
    broken_redis.setex = AsyncMock(side_effect=ConnectionError("redis down"))
    broken_redis.get = AsyncMock(side_effect=ConnectionError("redis down"))
    broken_redis.delete = AsyncMock(side_effect=ConnectionError("redis down"))

    async def _broken_scan(*args: object, **kwargs: object) -> object:
        raise ConnectionError("redis down")
        yield  # pragma: no cover

    broken_redis.scan_iter = _broken_scan
    broken_redis.aclose = AsyncMock()
    memory._redis = broken_redis

    session = ConversationSession(
        session_id=str(uuid.uuid4()),
        room_name="fallback-room",
        caller_number="browser",
        current_state=FSMState.CONSENT_DATA,
        slots=SessionSlots(),
        started_at="2026-12-22T10:00:00+00:00",
    )

    await memory.save(session)
    loaded = await memory.load(session.session_id)
    assert loaded is not None
    assert loaded.session_id == session.session_id

    all_sessions = await memory.list_all()
    assert any(s.session_id == session.session_id for s in all_sessions)

    await memory.delete(session.session_id)
    assert await memory.load(session.session_id) is None
    await memory.close()


# ---------------------------------------------------------------------------
# LiveKit token minting & X-Request-ID echo
# ---------------------------------------------------------------------------


def test_livekit_token_endpoint_mints_valid_jwt_and_handles_unconfigured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "livekit_api_key", "")
    monkeypatch.setattr(settings, "livekit_api_secret", "")
    unconfigured = client.post("/livekit/token", json={})
    assert unconfigured.status_code == 503

    monkeypatch.setattr(settings, "livekit_api_key", "devkey")
    monkeypatch.setattr(settings, "livekit_api_secret", "devsecret")
    monkeypatch.setattr(settings, "livekit_url", "ws://localhost:7880")

    resp = client.post(
        "/livekit/token",
        json={"room_name": "room-abc", "participant_identity": "caller-99"},
        headers={"X-Request-ID": "req-custom-123"},
    )
    assert resp.status_code == 200
    assert resp.headers["X-Request-ID"] == "req-custom-123"
    body = resp.json()
    assert body["room_name"] == "room-abc"
    assert body["participant_identity"] == "caller-99"
    assert body["livekit_url"] == "ws://localhost:7880"

    claims = verify_hs256_jwt(body["token"], "devsecret")
    assert claims["iss"] == "devkey"
    assert claims["sub"] == "caller-99"
    video = claims["video"]
    assert isinstance(video, dict)
    assert video["roomJoin"] is True
    assert video["room"] == "room-abc"


def test_health_endpoint_sets_request_id_header() -> None:
    with patch("routes.health._ping_redis", new_callable=AsyncMock, return_value="ok"):
        resp = client.get("/health")
    assert resp.status_code == 200
    assert "X-Request-ID" in resp.headers
    assert resp.json()["database"] == "ok"
