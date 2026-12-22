from __future__ import annotations

import httpx

from config import settings
from mocks.talkehr_mock import SlotTakenError
from models.appointment import (
    AppointmentResponse,
    BookingRequest,
    SlotResult,
    SlotSearchRequest,
    SlotSearchResponse,
)

_HTTP_TIMEOUT = 10.0


def _talkehr_headers(idempotency_key: str | None = None) -> dict[str, str]:
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if settings.talkehr_api_key:
        headers["Authorization"] = f"Bearer {settings.talkehr_api_key}"
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def _require_talkehr_url() -> str:
    base = settings.talkehr_base_url.rstrip("/")
    if not base:
        raise RuntimeError(
            "TALKEHR_BASE_URL must be configured when USE_MOCK_TALKEHR=false"
        )
    return base


async def search_slots(request: SlotSearchRequest) -> SlotSearchResponse:
    """Route slot search to mock or real Talkehr scheduling API."""
    if settings.use_mock_talkehr:
        from mocks import talkehr_mock
        return await talkehr_mock.search_slots(request)

    base = _require_talkehr_url()
    params: dict[str, str] = {
        "location_id": request.location_id,
        "visit_type": request.visit_type,
        "from_date": request.from_date,
        "to_date": request.to_date,
    }
    if request.provider_id:
        params["provider_id"] = request.provider_id

    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.get(
            f"{base}/slots", params=params, headers=_talkehr_headers()
        )
        resp.raise_for_status()
        payload = resp.json()

    raw_slots = payload.get("slots", []) if isinstance(payload, dict) else []
    slots = [SlotResult.model_validate(item) for item in raw_slots]
    return SlotSearchResponse(slots=slots)


async def book_appointment(request: BookingRequest) -> AppointmentResponse:
    """Route booking to mock or real Talkehr scheduling API.

    Raises mocks.talkehr_mock.SlotTakenError when the slot is already taken.
    Callers must catch this and route FSM to SLOT_SEARCH.
    """
    if settings.use_mock_talkehr:
        from mocks import talkehr_mock
        return await talkehr_mock.book(request)

    base = _require_talkehr_url()
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.post(
            f"{base}/appointments",
            json=request.model_dump(),
            headers=_talkehr_headers(idempotency_key=request.idempotency_key),
        )
        if resp.status_code == 409:
            raise SlotTakenError(request.slot_id)
        resp.raise_for_status()

    return AppointmentResponse.model_validate_json(resp.text)


async def cancel_appointment(appointment_id: str) -> bool:
    """Cancel an appointment via mock or real Talkehr scheduling API."""
    if settings.use_mock_talkehr:
        from mocks import talkehr_mock

        await talkehr_mock.cancel(appointment_id)
        return True

    base = _require_talkehr_url()
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.post(
            f"{base}/appointments/{appointment_id}/cancel",
            headers=_talkehr_headers(),
        )
        if resp.status_code == 404:
            return False
        resp.raise_for_status()
    return True
