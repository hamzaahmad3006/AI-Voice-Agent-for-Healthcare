from __future__ import annotations

import json

import structlog
from fastapi import APIRouter, HTTPException, Request, Response

from config import settings
from utils.crypto import JWTVerificationError, verify_hs256_jwt

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

log = structlog.get_logger()

# LiveKit event types we handle explicitly; all others are silently ignored.
_TRACKED_EVENTS: frozenset[str] = frozenset(
    {"room_started", "room_finished", "participant_joined", "participant_left"}
)


def _extract_bearer_token(auth_header: str | None) -> str | None:
    if not auth_header:
        return None
    parts = auth_header.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return auth_header.strip()


@router.post("/livekit", status_code=204)
async def livekit_webhook(request: Request) -> Response:
    """Receive LiveKit room lifecycle events.

    Verifies the HS256 Authorization JWT (and SHA-256 payload digest if present)
    using `LIVEKIT_API_SECRET` whenever a secret is configured or in production.

    PHI note: room names are UUID-based — never patient names or phone numbers.
    """
    raw_body = await request.body()

    if settings.livekit_api_secret or settings.environment == "production":
        token = _extract_bearer_token(request.headers.get("Authorization"))
        if not token or not settings.livekit_api_secret:
            raise HTTPException(status_code=401, detail="Missing or invalid webhook signature")
        try:
            verify_hs256_jwt(token, settings.livekit_api_secret, raw_body=raw_body)
        except JWTVerificationError as exc:
            log.warning("livekit_webhook_unauthorized", reason=str(exc))
            raise HTTPException(status_code=401, detail="Invalid webhook signature") from exc

    try:
        body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc

    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Webhook payload must be a JSON object")

    event_type = str(body.get("event", ""))

    if event_type in _TRACKED_EVENTS:
        room = body.get("room", {})
        room_name = room.get("name", "") if isinstance(room, dict) else ""
        log.info("livekit_webhook", event=event_type, room=room_name)

    return Response(status_code=204)
