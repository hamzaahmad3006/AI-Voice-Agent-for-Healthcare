from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from config import settings
from db.audit_store import audit_store
from routes.analytics import router as analytics_router
from routes.health import router as health_router
from routes.livekit import router as livekit_router
from routes.sessions import router as sessions_router
from routes.webhooks import router as webhooks_router
from utils.time import elapsed_ms, monotonic_ms

log = structlog.get_logger()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await audit_store.init_db()
    log.info(
        "audit_store_initialized",
        environment=settings.environment,
        demo_mode=settings.use_demo_llm,
    )
    try:
        yield
    finally:
        await audit_store.close()


app = FastAPI(
    title="AI Voice Agent — Healthcare Scheduling",
    version="1.0.0",
    docs_url="/docs" if settings.environment == "development" else None,
    redoc_url=None,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_audit_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Attach X-Request-ID and emit PHI-free operational latency logs."""
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    started = monotonic_ms()
    response = await call_next(request)
    duration_ms = elapsed_ms(started)
    response.headers["X-Request-ID"] = request_id
    log.info(
        "http_request",
        request_id=request_id,
        method=request.method,
        path=request.url.path,
        status_code=response.status_code,
        duration_ms=duration_ms,
    )
    return response


app.include_router(health_router)
app.include_router(sessions_router)
app.include_router(analytics_router)
app.include_router(livekit_router)
app.include_router(webhooks_router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=settings.environment == "development",
        log_level=settings.log_level.lower(),
    )
