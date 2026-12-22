from __future__ import annotations

from fastapi import APIRouter, HTTPException

from controllers.booking_controller import (
    cancel_session_booking,
    get_booking_confirmation,
)
from controllers.conversation_controller import (
    SessionEndResponse,
    SessionStartResponse,
    TurnRequest,
    TurnResponse,
    end_session,
    process_conversation_turn,
    start_session,
)
from controllers.patient_controller import get_patient_for_session
from controllers.session_controller import get_active_sessions, get_session_detail
from models.appointment import BookingConfirmation
from models.patient import PatientRecord
from models.session_log import SessionListItem, SessionLog

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.get("", response_model=list[SessionListItem])
async def list_sessions() -> list[SessionListItem]:
    """Return all live Redis sessions merged with persisted audit history."""
    return await get_active_sessions()


@router.post("", response_model=SessionStartResponse, status_code=201)
async def create_session() -> SessionStartResponse:
    """Start a new browser-based conversation session."""
    return await start_session()


@router.get("/{session_id}", response_model=SessionLog)
async def get_session(session_id: str) -> SessionLog:
    """Return full session audit log for one session."""
    detail = await get_session_detail(session_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return detail


@router.post("/{session_id}/turn", response_model=TurnResponse)
async def conversation_turn(session_id: str, body: TurnRequest) -> TurnResponse:
    """Process one caller utterance and return the agent response."""
    return await process_conversation_turn(session_id, body.text)


@router.post("/{session_id}/end", response_model=SessionEndResponse)
async def finish_session(session_id: str) -> SessionEndResponse:
    """Gracefully end a session and record its end timestamp in the audit log."""
    return await end_session(session_id)


@router.get("/{session_id}/booking", response_model=BookingConfirmation)
async def get_session_booking(session_id: str) -> BookingConfirmation:
    """Return rich booking confirmation details for a booked session."""
    booking = await get_booking_confirmation(session_id)
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found for session")
    return booking


@router.post("/{session_id}/booking/cancel", response_model=BookingConfirmation)
async def cancel_booking(session_id: str) -> BookingConfirmation:
    """Cancel a confirmed appointment and release its slot."""
    cancelled = await cancel_session_booking(session_id)
    if cancelled is None:
        raise HTTPException(status_code=404, detail="Booking not found for session")
    return cancelled


@router.get("/{session_id}/patient", response_model=PatientRecord)
async def get_session_patient(session_id: str) -> PatientRecord:
    """Return resolved patient record for a session."""
    patient = await get_patient_for_session(session_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found for session")
    return patient
