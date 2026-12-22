from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class UrgencyLevel(StrEnum):
    ROUTINE = "routine"
    SOON = "soon"
    URGENT = "urgent"


class AppointmentStatus(StrEnum):
    BOOKED = "booked"
    CANCELLED = "cancelled"
    PENDING = "pending"


class VisitRequest(BaseModel):
    """Structured intake collected during VISIT_INTAKE state."""

    model_config = ConfigDict(strict=True)

    reason: str
    location_id: str
    provider_id: str | None = None
    urgency: UrgencyLevel = UrgencyLevel.ROUTINE
    visit_type: str = "consult"


class SlotResult(BaseModel):
    """A single available appointment slot from the scheduling backend."""

    model_config = ConfigDict(strict=True)

    slot_id: str
    start: str      # ISO 8601 datetime
    end: str        # ISO 8601 datetime
    provider_id: str
    location_id: str


class SlotSearchRequest(BaseModel):
    model_config = ConfigDict(strict=True)

    provider_id: str | None = None
    location_id: str
    visit_type: str
    from_date: str  # ISO 8601 date
    to_date: str    # ISO 8601 date


class SlotSearchResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    slots: list[SlotResult]


class BookingRequest(BaseModel):
    model_config = ConfigDict(strict=True)

    patient_id: str
    slot_id: str
    reason: str
    consent_ref: str        # booking consent must exist before this fires
    idempotency_key: str    # prevents double-booking on retry


class AppointmentSummary(BaseModel):
    """Minimal appointment view surfaced by the dashboard API."""

    model_config = ConfigDict(strict=True)

    session_id: str
    appointment_id: str
    confirmation_code: str | None = None
    slot_id: str | None = None
    status: AppointmentStatus = AppointmentStatus.BOOKED


class AppointmentResponse(BaseModel):
    """Confirmed appointment returned from the scheduling backend."""

    model_config = ConfigDict(strict=True)

    appointment_id: str
    patient_id: str
    provider_id: str
    location_id: str
    slot_id: str
    visit_type: str
    reason: str
    start: str              # ISO 8601 datetime
    end: str                # ISO 8601 datetime
    status: AppointmentStatus
    confirmation_code: str
    consent_ref: str
    created_at: str         # ISO 8601


class BookingConfirmation(BaseModel):
    """Rich appointment confirmation payload returned to the confirmation page."""

    model_config = ConfigDict(strict=True)

    session_id: str
    appointment_id: str
    confirmation_code: str | None = None
    slot_id: str | None = None
    status: AppointmentStatus = AppointmentStatus.BOOKED
    provider_id: str | None = None
    provider_name: str | None = None
    provider_specialty: str | None = None
    location_id: str | None = None
    location_name: str | None = None
    location_address: str | None = None
    start: str | None = None
    end: str | None = None
    visit_type: str | None = None
    reason: str | None = None
    insurer_name: str | None = None
    insurance_status: str | None = None

