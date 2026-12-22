from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from config import settings
from db.audit_store import audit_store

router = APIRouter(tags=["health"])


class HealthStatus(BaseModel):
    model_config = ConfigDict(strict=True)

    status: str        # "ok" | "degraded"
    environment: str
    redis: str         # "ok" | "unreachable"
    database: str      # "ok" | "unreachable"


@router.get("/health", response_model=HealthStatus)
async def health_check() -> HealthStatus:
    """Deep health check — verifies Redis and audit database connectivity."""
    redis_status = await _ping_redis()
    db_status = await _ping_database()
    overall = "ok" if redis_status == "ok" and db_status == "ok" else "degraded"
    return HealthStatus(
        status=overall,
        environment=settings.environment,
        redis=redis_status,
        database=db_status,
    )


async def _ping_redis() -> str:
    try:
        import redis.asyncio as aioredis  # noqa: PLC0415

        r: aioredis.Redis = aioredis.from_url(
            settings.redis_url, decode_responses=True
        )
        await r.ping()
        await r.aclose()
        return "ok"
    except Exception:
        return "unreachable"


async def _ping_database() -> str:
    return "ok" if await audit_store.ping() else "unreachable"
