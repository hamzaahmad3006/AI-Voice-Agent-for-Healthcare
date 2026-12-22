from __future__ import annotations

from fastapi import APIRouter

from controllers.booking_controller import list_all_appointments
from db.audit_store import AuditStore, audit_store
from models.analytics import AnalyticsSummary
from models.appointment import BookingConfirmation

router = APIRouter(tags=["analytics"])

_audit: AuditStore = audit_store


@router.get("/analytics/summary", response_model=AnalyticsSummary)
async def analytics_summary() -> AnalyticsSummary:
    """Return booking funnel metrics, turn latency SLA percentiles, and tool performance."""
    return await _audit.get_analytics_summary()


@router.get("/appointments", response_model=list[BookingConfirmation])
async def list_appointments() -> list[BookingConfirmation]:
    """Return all booked and cancelled appointments."""
    return await list_all_appointments()
