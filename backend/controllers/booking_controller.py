from __future__ import annotations

import logging

from db.audit_store import AuditStore, audit_store
from db.catalog import resolve_location, resolve_provider
from models.appointment import (
    AppointmentStatus,
    AppointmentSummary,
    BookingConfirmation,
)
from orchestrator.session_memory import SessionMemory

logger = logging.getLogger(__name__)

_memory = SessionMemory()
_audit: AuditStore = audit_store


async def get_booking_status(session_id: str) -> AppointmentSummary | None:
    """Return booking summary for a session, or None if not booked / not found."""
    session = await _memory.load(session_id)
    if session is None:
        return None
    if session.slots.appointment_id is None:
        return None
    return AppointmentSummary(
        session_id=session_id,
        appointment_id=session.slots.appointment_id,
        confirmation_code=session.slots.confirmation_code,
        slot_id=session.slots.selected_slot_id,
        status=AppointmentStatus.BOOKED,
    )


async def get_booking_confirmation(session_id: str) -> BookingConfirmation | None:
    """Return rich booking confirmation details from live Redis or persisted AuditStore."""
    try:
        session = await _memory.load(session_id)
    except Exception as exc:
        logger.warning("Redis unavailable while reading booking %s: %s", session_id, exc)
        session = None

    if session is not None and session.slots.appointment_id is not None:
        slots = session.slots
        appointment_id = slots.appointment_id
        assert appointment_id is not None
        provider_id = slots.selected_provider_id or slots.provider_id or "prov-001"
        location_id = slots.location_id or "loc-default"
        provider = resolve_provider(provider_id)
        location = resolve_location(location_id)
        return BookingConfirmation(
            session_id=session_id,
            appointment_id=appointment_id,
            confirmation_code=slots.confirmation_code,
            slot_id=slots.selected_slot_id,
            status=AppointmentStatus.BOOKED,
            provider_id=provider_id,
            provider_name=provider.name if provider else None,
            provider_specialty=provider.specialty if provider else None,
            location_id=location_id,
            location_name=location.name if location else None,
            location_address=location.address if location else None,
            start=slots.selected_slot_start,
            end=slots.selected_slot_end,
            visit_type=slots.visit_type or "consult",
            reason=slots.reason_for_visit,
            insurer_name=slots.insurer_name,
            insurance_status=slots.insurance_status,
        )

    try:
        return await _audit.get_booking_confirmation(session_id)
    except Exception as exc:
        logger.warning("Audit DB lookup failed for booking %s: %s", session_id, exc)
        return None


async def cancel_session_booking(session_id: str) -> BookingConfirmation | None:
    """Cancel a confirmed appointment in Talkehr and mark it cancelled in the audit store."""
    from helpers import talkehr_helper

    booking = await get_booking_confirmation(session_id)
    if booking is None:
        return None

    await talkehr_helper.cancel_appointment(booking.appointment_id)

    try:
        session = await _memory.load(session_id)
        if session is not None:
            session.slots = session.slots.model_copy(
                update={"appointment_id": None, "confirmation_code": None}
            )
            await _memory.save(session)
    except Exception as exc:
        logger.warning("Failed to update live session during cancel %s: %s", session_id, exc)

    cancelled = await _audit.cancel_booking(session_id)
    if cancelled is not None:
        return cancelled
    return booking.model_copy(update={"status": AppointmentStatus.CANCELLED})


async def list_all_appointments() -> list[BookingConfirmation]:
    """Return all persisted booked and cancelled appointments."""
    return await _audit.list_appointments()
