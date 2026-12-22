from __future__ import annotations

import logging
import uuid

from pydantic import BaseModel, ConfigDict

from config import settings
from db.audit_store import AuditStore, audit_store
from models.fsm_state import ConversationSession, FSMState, SessionSlots
from models.session_log import SessionOutcome, TurnLog
from orchestrator.demo_llm import DemoLLMClient
from orchestrator.fsm import FSM, LLMClientProtocol
from orchestrator.llm_client import GroqLLMClient
from orchestrator.session_memory import SessionMemory
from orchestrator.tool_dispatcher import DomainToolDispatcher
from utils.time import utc_now_iso

logger = logging.getLogger(__name__)

_GREETING = (
    "Hello, thank you for calling VocalHealth AI. "
    "This is your automated appointment scheduling assistant. "
    "Before we begin, I need your consent to collect and process your information "
    "to schedule your appointment. Do you agree?"
)

_audit: AuditStore = audit_store


def _build_llm_client() -> LLMClientProtocol:
    if settings.use_demo_llm:
        return DemoLLMClient()
    return GroqLLMClient()


class SessionStartResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    session_id: str
    greeting: str
    state: str = str(FSMState.CONSENT_DATA)
    demo_mode: bool = False


class TurnRequest(BaseModel):
    model_config = ConfigDict(strict=True)

    text: str


class TurnResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    response_text: str
    state: str
    session_ended: bool
    booking_confirmed: bool = False
    appointment_id: str | None = None
    confirmation_code: str | None = None


class SessionEndResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    session_id: str
    ended: bool
    ended_at: str


async def start_session() -> SessionStartResponse:
    now = utc_now_iso()
    session = ConversationSession(
        session_id=str(uuid.uuid4()),
        room_name=f"browser-{uuid.uuid4().hex[:8]}",
        caller_number="browser",
        current_state=FSMState.CONSENT_DATA,
        slots=SessionSlots(),
        started_at=now,
    )
    memory = SessionMemory()
    try:
        await memory.save(session)
    finally:
        await memory.close()

    await _audit.upsert_session(session)
    await _audit.append_turn(
        session.session_id,
        TurnLog(
            n=0,
            state=FSMState.GREETING,
            agent_text=_GREETING,
            caller_text=None,
            latency_ms=0,
        ),
    )
    return SessionStartResponse(
        session_id=session.session_id,
        greeting=_GREETING,
        state=str(session.current_state),
        demo_mode=settings.use_demo_llm,
    )


async def process_conversation_turn(session_id: str, text: str) -> TurnResponse:
    memory = SessionMemory()
    try:
        session = await memory.load(session_id)
        if session is None:
            return TurnResponse(
                response_text=(
                    "Your session has expired. Please refresh the page to start a new call."
                ),
                state=str(FSMState.ERROR_FALLBACK),
                session_ended=True,
            )

        fsm = FSM(
            session=session,
            llm=_build_llm_client(),
            tools=DomainToolDispatcher(),
        )
        try:
            result = await fsm.process_turn(text)
            await memory.save(session)

            await _audit.upsert_session(
                session,
                ended_at=utc_now_iso() if result.session_ended else None,
            )
            await _audit.append_turn(
                session.session_id,
                TurnLog(
                    n=session.turn_count,
                    state=result.current_state,
                    agent_text=result.response_text,
                    caller_text=text,
                    latency_ms=result.latency_ms,
                ),
            )
            if result.tool_call_log is not None:
                await _audit.append_tool_call(session.session_id, result.tool_call_log)
            if result.consent_event is not None:
                await _audit.append_consent_event(result.consent_event)

            return TurnResponse(
                response_text=result.response_text,
                state=str(result.current_state),
                session_ended=result.session_ended,
                booking_confirmed=session.slots.appointment_id is not None,
                appointment_id=session.slots.appointment_id,
                confirmation_code=session.slots.confirmation_code,
            )
        except Exception as exc:
            logger.exception("Turn failed for session %s: %s", session_id, exc)
            return TurnResponse(
                response_text=(
                    "I'm sorry, I encountered a technical issue. Please try again or say "
                    "'talk to a person' to speak with a human agent."
                ),
                state=str(session.current_state),
                session_ended=False,
            )
    finally:
        await memory.close()


async def end_session(session_id: str) -> SessionEndResponse:
    """Mark a browser call session as ended and persist the final audit state."""
    ended_at = utc_now_iso()
    memory = SessionMemory()
    try:
        session = await memory.load(session_id)
        if session is not None:
            outcome = (
                SessionOutcome.BOOKED
                if session.slots.appointment_id is not None
                else SessionOutcome.NO_BOOKING
            )
            await _audit.upsert_session(session, ended_at=ended_at, outcome=outcome)
            return SessionEndResponse(session_id=session_id, ended=True, ended_at=ended_at)
    except Exception as exc:
        logger.warning("Redis unavailable while ending session %s: %s", session_id, exc)
    finally:
        await memory.close()

    updated = await _audit.mark_session_ended(
        session_id,
        ended_at=ended_at,
        outcome=SessionOutcome.NO_BOOKING,
    )
    return SessionEndResponse(session_id=session_id, ended=updated, ended_at=ended_at)
