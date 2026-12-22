from __future__ import annotations

import time
import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from config import settings
from utils.crypto import create_hs256_jwt

router = APIRouter(prefix="/livekit", tags=["livekit"])


class LiveKitTokenRequest(BaseModel):
    model_config = ConfigDict(strict=True)

    room_name: str | None = None
    participant_identity: str | None = None
    participant_name: str | None = None


class LiveKitTokenResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    token: str
    room_name: str
    participant_identity: str
    livekit_url: str


@router.post("/token", response_model=LiveKitTokenResponse)
async def create_livekit_token(body: LiveKitTokenRequest) -> LiveKitTokenResponse:
    """Mint a short-lived HS256 LiveKit room join token for WebRTC callers.

    Room names default to opaque UUIDs so PHI never leaks into LiveKit room metadata.
    """
    if not settings.livekit_api_key or not settings.livekit_api_secret:
        raise HTTPException(
            status_code=503,
            detail="LiveKit credentials are not configured on the server",
        )

    room_name = body.room_name or f"call-{uuid.uuid4().hex[:12]}"
    identity = body.participant_identity or f"caller-{uuid.uuid4().hex[:8]}"
    now = int(time.time())

    claims: dict[str, object] = {
        "iss": settings.livekit_api_key,
        "sub": identity,
        "name": body.participant_name or identity,
        "nbf": now,
        "exp": now + 3600,
        "video": {
            "roomJoin": True,
            "room": room_name,
            "canPublish": True,
            "canSubscribe": True,
        },
    }
    token = create_hs256_jwt(claims, settings.livekit_api_secret)
    return LiveKitTokenResponse(
        token=token,
        room_name=room_name,
        participant_identity=identity,
        livekit_url=settings.livekit_url or "ws://localhost:7880",
    )
