"""Tests for audit persistence, booking/end routes, real HTTP clients, JWT auth, and FSM fixes."""
from __future__ import annotations

import base64
import hashlib
import json
import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from config import settings
from db.audit_store import AuditStore
from helpers import fhir_helper, insurance_helper, talkehr_helper
from main import app
from mocks.talkehr_mock import SlotTakenError
from models.appointment import BookingRequest, SlotSearchRequest
from models.fsm_state import (
    ConversationSession,
    FSMState,
    LLMToolCall,
    LLMTurn,
    SessionSlots,
    ToolCallType,
)
from models.insurance import EligibilityStatus, InsuranceCheckRequest
from models.patient import (
    PatientCreateRequest,
    PatientLookupRequest,
    PatientMatchStatus,
)
from models.session_log import (
    ConsentEvent,
    ConsentType,
    ConsentValue,
    SessionOutcome,
    ToolCallLog,
    TurnLog,
)
from orchestrator.fsm import FSM
from orchestrator.llm_client import GroqLLMClient
from orchestrator.states import STATE_HANDLERS
from orchestrator.tool_dispatcher import DomainToolDispatcher
from utils.crypto import (
    JWTVerificationError,
    create_hs256_jwt,
    hash_identifier,
    mask_phone,
    redact_phi,
    verify_hs256_jwt,
)
from utils.idempotency import build_idempotency_key

client = TestClient(app)


# ---------------------------------------------------------------------------
# Utils — crypto & idempotency
# ---------------------------------------------------------------------------


def test_hs256_jwt_roundtrip_and_body_digest() -> None:
    body = b'{"event":"room_started","room":{"name":"room-1"}}'
    digest = base64.b64encode(hashlib.sha256(body).digest()).decode("ascii")
    token = create_hs256_jwt(
        {"iss": "devkey", "exp": int(time.time()) + 60, "sha256": digest},
        secret="top-secret",
    )
    claims = verify_hs256_jwt(token, "top-secret", raw_body=body)
    assert claims["iss"] == "devkey"

    with pytest.raises(JWTVerificationError):
        verify_hs256_jwt(token, "wrong-secret", raw_body=body)

    with pytest.raises(JWTVerificationError):
        verify_hs256_jwt(token, "top-secret", raw_body=b'{"tampered":true}')


def test_hs256_jwt_rejects_expired_token() -> None:
    token = create_hs256_jwt({"exp": int(time.time()) - 120}, secret="secret")
    with pytest.raises(JWTVerificationError):
        verify_hs256_jwt(token, "secret")


def test_phi_helpers_and_idempotency_key() -> None:
    assert mask_phone("(555) 123-4567") == "***-***-4567"
    assert mask_phone("123") == "****"
    redacted = redact_phi({"phone": "5550001111", "state": "IDENTIFY"})
    assert redacted == {"phone": "[REDACTED]", "state": "IDENTIFY"}
    assert hash_identifier("pat-1") == hash_identifier("pat-1")
    key1 = build_idempotency_key("sess-123", "book")
    key2 = build_idempotency_key("sess-123", "book")
    assert key1 == key2
    assert key1.startswith("idem-book-")


# ---------------------------------------------------------------------------
# AuditStore persistence (SQLite async)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_audit_store_persists_full_session_lifecycle(
    isolated_audit_store: AuditStore,
) -> None:
    sid = str(uuid.uuid4())
    session = ConversationSession(
        session_id=sid,
        room_name="browser-1234",
        caller_number="browser",
        current_state=FSMState.CLOSING,
        slots=SessionSlots(
            patient_id="pat-001",
            appointment_id="appt-999",
            confirmation_code="CONF-ABCD1234",
            selected_slot_id="slot-2026-12-22-0900-0",
            selected_slot_start="2026-12-22T09:00:00+00:00",
            selected_slot_end="2026-12-22T09:30:00+00:00",
            selected_provider_id="prov-001",
            location_id="LOC001",
            visit_type="consult",
            reason_for_visit="annual checkup",
            insurer_name="BlueCross",
            insurance_status="eligible",
        ),
        started_at="2026-12-22T06:00:00+00:00",
    )

    assert await isolated_audit_store.ping() is True
    await isolated_audit_store.upsert_session(session, ended_at="2026-12-22T06:05:00+00:00")
    await isolated_audit_store.append_turn(
        sid,
        TurnLog(
            n=1,
            state=FSMState.IDENTIFY,
            agent_text="What is your first name?",
            caller_text="Yes I agree",
            latency_ms=140,
        ),
    )
    await isolated_audit_store.append_tool_call(
        sid,
        ToolCallLog(tool="book_appointment", status="ok", latency_ms=25),
    )
    await isolated_audit_store.append_consent_event(
        ConsentEvent(
            type=ConsentType.DATA_PROCESSING,
            value=ConsentValue.YES,
            at="2026-12-22T06:00:10+00:00",
            transcript_snippet="Yes I agree",
            session_id=sid,
        )
    )

    sessions = await isolated_audit_store.list_sessions()
    assert len(sessions) == 1
    assert sessions[0].session_id == sid
    assert sessions[0].outcome == SessionOutcome.BOOKED

    log = await isolated_audit_store.get_session_log(sid)
    assert log is not None
    assert len(log.turns) == 1
    assert len(log.tool_calls) == 1
    assert len(log.consent_events) == 1
    assert log.consent_events[0].transcript_snippet == "Yes I agree"

    booking = await isolated_audit_store.get_booking_confirmation(sid)
    assert booking is not None
    assert booking.confirmation_code == "CONF-ABCD1234"
    assert booking.provider_name == "Dr. Sarah Mitchell"
    assert booking.location_name == "VocalHealth Downtown Clinic"
    assert booking.insurance_status == "eligible"


# ---------------------------------------------------------------------------
# Routes — /sessions/{id}/booking, /sessions/{id}/end, /webhooks/livekit JWT
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_booking_and_end_routes_work_end_to_end(
    isolated_audit_store: AuditStore,
) -> None:
    sid = str(uuid.uuid4())
    session = ConversationSession(
        session_id=sid,
        room_name="browser-test",
        caller_number="browser",
        current_state=FSMState.CLOSING,
        slots=SessionSlots(
            patient_id="pat-001",
            appointment_id="appt-42",
            confirmation_code="CONF-TEST42",
            selected_slot_id="slot-2026-12-22-1100-1",
            selected_slot_start="2026-12-22T11:00:00+00:00",
            selected_slot_end="2026-12-22T11:30:00+00:00",
            selected_provider_id="prov-002",
            location_id="LOC002",
            reason_for_visit="follow-up",
            insurer_name="Aetna",
            insurance_status="eligible",
        ),
        started_at="2026-12-22T06:00:00+00:00",
    )
    await isolated_audit_store.upsert_session(session)

    mock_memory = MagicMock()
    mock_memory.load = AsyncMock(return_value=None)
    mock_memory.close = AsyncMock()

    with patch("controllers.booking_controller._memory", mock_memory):
        resp = client.get(f"/sessions/{sid}/booking")
    assert resp.status_code == 200
    data = resp.json()
    assert data["appointment_id"] == "appt-42"
    assert data["confirmation_code"] == "CONF-TEST42"
    assert data["provider_name"] == "Dr. David Patel"
    assert data["location_name"] == "VocalHealth Northside Center"

    with patch("controllers.conversation_controller.SessionMemory", return_value=mock_memory):
        end_resp = client.post(f"/sessions/{sid}/end")
    assert end_resp.status_code == 200
    assert end_resp.json()["ended"] is True


def test_livekit_webhook_enforces_jwt_when_secret_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "livekit_api_secret", "webhook-secret-123")
    payload = {"event": "room_started", "room": {"name": "room-secure"}}
    raw = json.dumps(payload).encode("utf-8")

    # Missing header -> 401
    resp_missing = client.post(
        "/webhooks/livekit", content=raw, headers={"Content-Type": "application/json"}
    )
    assert resp_missing.status_code == 401

    # Valid HS256 JWT + body SHA-256 -> 204
    digest = base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii")
    token = create_hs256_jwt(
        {"iss": "devkey", "exp": int(time.time()) + 60, "sha256": digest},
        secret="webhook-secret-123",
    )
    resp_valid = client.post(
        "/webhooks/livekit",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
    )
    assert resp_valid.status_code == 204


# ---------------------------------------------------------------------------
# Real HTTP helper clients (USE_MOCK_* = False)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_real_fhir_client_lookup_and_create(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "use_mock_fhir", False)
    monkeypatch.setattr(settings, "fhir_base_url", "https://fhir.example.test/r4")
    monkeypatch.setattr(settings, "fhir_api_key", "fhir-token")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer fhir-token"
        if request.method == "GET" and request.url.path.endswith("/Patient"):
            return httpx.Response(
                200,
                json={
                    "resourceType": "Bundle",
                    "entry": [
                        {
                            "resource": {
                                "resourceType": "Patient",
                                "id": "123",
                                "name": [{"family": "Johnson", "given": ["Sarah"]}],
                                "birthDate": "1985-04-12",
                                "telecom": [{"system": "phone", "value": "5550001001"}],
                            }
                        }
                    ],
                },
            )
        if request.method == "POST" and request.url.path.endswith("/Patient"):
            return httpx.Response(201, json={"resourceType": "Patient", "id": "999"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    real_client = httpx.AsyncClient

    def _patched_client(*args: object, **kwargs: object) -> httpx.AsyncClient:
        return real_client(transport=transport)

    with patch("helpers.fhir_helper.httpx.AsyncClient", side_effect=_patched_client):
        found = await fhir_helper.lookup_patient(
            PatientLookupRequest(
                first_name="Sarah",
                last_name="Johnson",
                date_of_birth="1985-04-12",
                phone="5550001001",
            )
        )
        created = await fhir_helper.create_patient(
            PatientCreateRequest(
                first_name="Ali",
                last_name="Khan",
                date_of_birth="1995-01-10",
                phone="5550009999",
                consent_ref="cref-1",
            )
        )

    assert found.status == PatientMatchStatus.EXISTING_PATIENT
    assert found.patient is not None
    assert found.patient.fhir_id == "123"
    assert created.fhir_id == "999"
    assert created.patient_id == "pat-999"


@pytest.mark.asyncio
async def test_real_talkehr_and_insurance_clients(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "use_mock_talkehr", False)
    monkeypatch.setattr(settings, "talkehr_base_url", "https://talkehr.example.test")
    monkeypatch.setattr(settings, "use_mock_insurance", False)
    monkeypatch.setattr(settings, "insurance_base_url", "https://ins.example.test")

    def talkehr_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "slots": [
                        {
                            "slot_id": "slot-1",
                            "start": "2026-12-23T09:00:00+00:00",
                            "end": "2026-12-23T09:30:00+00:00",
                            "provider_id": "prov-001",
                            "location_id": "LOC001",
                        }
                    ]
                },
            )
        if request.method == "POST":
            return httpx.Response(409, json={"detail": "already booked"})
        return httpx.Response(404)

    def insurance_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "eligibility": "ELIGIBLE",
                "in_network": True,
                "plan_name": "BlueCross PPO",
                "checked_at": "2026-12-22T06:00:00+00:00",
                "notes": None,
                "requires_staff_verification": False,
            },
        )

    real_client = httpx.AsyncClient
    talkehr_transport = httpx.MockTransport(talkehr_handler)
    ins_transport = httpx.MockTransport(insurance_handler)

    with patch(
        "helpers.talkehr_helper.httpx.AsyncClient",
        side_effect=lambda *a, **kw: real_client(transport=talkehr_transport),
    ):
        slots_resp = await talkehr_helper.search_slots(
            SlotSearchRequest(
                location_id="LOC001",
                visit_type="consult",
                from_date="2026-12-23",
                to_date="2026-12-30",
            )
        )
        assert len(slots_resp.slots) == 1
        with pytest.raises(SlotTakenError):
            await talkehr_helper.book_appointment(
                BookingRequest(
                    patient_id="pat-1",
                    slot_id="slot-1",
                    reason="checkup",
                    consent_ref="cref-1",
                    idempotency_key="idem-1",
                )
            )

    with patch(
        "helpers.insurance_helper.httpx.AsyncClient",
        side_effect=lambda *a, **kw: real_client(transport=ins_transport),
    ):
        ins_resp = await insurance_helper.check_insurance(
            InsuranceCheckRequest(
                payer_name="BlueCross",
                member_id="MBR1",
                patient_dob="1985-04-12",
                provider_id="prov-001",
            )
        )
        assert ins_resp.eligibility == EligibilityStatus.ELIGIBLE


# ---------------------------------------------------------------------------
# FSM context injection, consent event emission, and change_requested reset
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fsm_emits_consent_event_and_resets_change_request_flag() -> None:
    session = ConversationSession(
        session_id=str(uuid.uuid4()),
        room_name="test-room",
        caller_number="browser",
        current_state=FSMState.CONFIRM,
        slots=SessionSlots(
            selected_slot_id="slot-1",
            selected_slot_start="2026-12-23T09:00:00+00:00",
            location_id="LOC001",
            reason_for_visit="checkup",
            insurer_name="BlueCross",
            insurance_status="eligible",
        ),
        started_at="2026-12-22T06:00:00+00:00",
    )

    # Confirm prompt includes read-only booking context
    llm_client = GroqLLMClient()
    prompt = llm_client._build_system_prompt(STATE_HANDLERS[FSMState.CONFIRM], session)
    assert "2026-12-23T09:00:00+00:00" in prompt
    assert "LOC001" in prompt

    # Change request resets flag and clears selected slot so next visit to CONFIRM won't loop
    mock_llm = AsyncMock()
    mock_llm.call.return_value = LLMTurn(
        intent="change_request",
        slots={},
        response_text="Let's pick another time.",
        tool_call=None,
    )
    fsm = FSM(session=session, llm=mock_llm, tools=DomainToolDispatcher())
    res = await fsm.process_turn("Actually I want a different time")
    assert res.current_state == FSMState.SLOT_SEARCH
    assert session.slots.change_requested is True
    assert session.slots.selected_slot_id is None

    # Selecting a new slot resets change_requested so CONFIRM won't loop back
    mock_llm.call.return_value = LLMTurn(
        intent="slot_selected",
        slots={"selected_slot_id": "slot-2"},
        response_text="Selected slot 2.",
        tool_call=None,
    )
    res2 = await fsm.process_turn("Pick slot 2")
    assert res2.current_state == FSMState.INSURANCE_CHECK
    assert session.slots.change_requested is False
    assert session.slots.selected_slot_id == "slot-2"


@pytest.mark.asyncio
async def test_fsm_emits_immutable_consent_event_on_data_consent() -> None:
    session = ConversationSession(
        session_id=str(uuid.uuid4()),
        room_name="test-room",
        caller_number="browser",
        current_state=FSMState.CONSENT_DATA,
        slots=SessionSlots(),
        started_at="2026-12-22T06:00:00+00:00",
    )
    mock_llm = AsyncMock()
    mock_llm.call.return_value = LLMTurn(
        intent="consent_given",
        slots={},
        response_text="Thank you. What is your first name?",
        tool_call=LLMToolCall(
            name=ToolCallType.RECORD_CONSENT,
            arguments={"transcript_snippet": "Yes, go ahead"},
        ),
    )
    fsm = FSM(session=session, llm=mock_llm, tools=DomainToolDispatcher())
    res = await fsm.process_turn("Yes, go ahead")
    assert res.current_state == FSMState.IDENTIFY
    assert res.consent_event is not None
    assert res.consent_event.type == ConsentType.DATA_PROCESSING
    assert res.consent_event.value == ConsentValue.YES
    assert res.consent_event.transcript_snippet == "Yes, go ahead"
    assert res.tool_call_log is not None
    assert res.tool_call_log.tool == "record_consent"
    assert res.tool_call_log.status == "ok"
