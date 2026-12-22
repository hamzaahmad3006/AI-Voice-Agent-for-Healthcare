from __future__ import annotations

import logging
import time

import redis.asyncio as aioredis

from config import settings
from models.fsm_state import ConversationSession

logger = logging.getLogger(__name__)

# Redis key prefix — never embed PHI (caller number, patient name, etc.)
_KEY_PREFIX = "session:"

# Process-wide TTL-backed in-memory fallback when Redis is unreachable (dev/demo)
_FALLBACK_STORE: dict[str, tuple[float, str]] = {}


def _prune_fallback() -> None:
    now = time.monotonic()
    expired = [k for k, (exp, _) in _FALLBACK_STORE.items() if exp <= now]
    for k in expired:
        _FALLBACK_STORE.pop(k, None)


def clear_fallback_store() -> None:
    """Clear in-memory fallback store — tests only."""
    _FALLBACK_STORE.clear()


class SessionMemory:
    """Async Redis-backed session store with automatic in-memory fallback.

    Keys: "session:<uuid>" — TTL enforced by Redis (or monotonic TTL in fallback).
    Values: JSON-serialised ConversationSession (Pydantic model_dump_json).

    PHI note: the key is a UUID; no PHI appears in key names.
    """

    def __init__(self) -> None:
        self._redis: aioredis.Redis = aioredis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=1.5,
            socket_timeout=1.5,
        )

    async def save(self, session: ConversationSession) -> None:
        """Persist session state; refreshes the TTL on every write."""
        key = _KEY_PREFIX + session.session_id
        payload = session.model_dump_json()
        try:
            await self._redis.setex(
                key,
                settings.redis_session_ttl_seconds,
                payload,
            )
            logger.debug(
                "Session saved to Redis: %s (state=%s)",
                session.session_id,
                session.current_state,
            )
        except Exception as exc:
            logger.warning("Redis unavailable on save — using in-memory fallback: %s", exc)
            _prune_fallback()
            _FALLBACK_STORE[key] = (
                time.monotonic() + settings.redis_session_ttl_seconds,
                payload,
            )

    async def load(self, session_id: str) -> ConversationSession | None:
        """Return the session or None if expired / not found."""
        key = _KEY_PREFIX + session_id
        raw: str | bytes | None = None
        try:
            raw = await self._redis.get(key)
        except Exception as exc:
            logger.warning("Redis unavailable on load — checking in-memory fallback: %s", exc)
            _prune_fallback()
            entry = _FALLBACK_STORE.get(key)
            raw = entry[1] if entry is not None else None

        if raw is None:
            _prune_fallback()
            entry = _FALLBACK_STORE.get(key)
            if entry is not None:
                raw = entry[1]

        if raw is None:
            logger.debug("Session not found: %s", session_id)
            return None
        try:
            return ConversationSession.model_validate_json(raw)
        except Exception as exc:
            logger.error("Failed to deserialise session %s: %s", session_id, exc)
            return None

    async def delete(self, session_id: str) -> None:
        """Remove a session (call on graceful close or timeout)."""
        key = _KEY_PREFIX + session_id
        _FALLBACK_STORE.pop(key, None)
        try:
            await self._redis.delete(key)
            logger.debug("Session deleted: %s", session_id)
        except Exception as exc:
            logger.warning("Redis unavailable on delete: %s", exc)

    async def list_all(self) -> list[ConversationSession]:
        """Return all live sessions from Redis or in-memory fallback."""
        by_id: dict[str, ConversationSession] = {}

        _prune_fallback()
        for fallback_raw in (payload for _, payload in _FALLBACK_STORE.values()):
            try:
                sess = ConversationSession.model_validate_json(fallback_raw)
                by_id[sess.session_id] = sess
            except Exception as exc:
                logger.error("Failed to deserialise fallback session: %s", exc)

        try:
            async for key in self._redis.scan_iter(match=f"{_KEY_PREFIX}*"):
                redis_raw: str | bytes | None = await self._redis.get(key)
                if redis_raw is None:
                    continue
                try:
                    sess = ConversationSession.model_validate_json(redis_raw)
                    by_id[sess.session_id] = sess
                except Exception as exc:
                    logger.error("Failed to deserialise session during list: %s", exc)
        except Exception as exc:
            logger.warning("Redis unavailable on list_all — returning fallback store: %s", exc)

        return list(by_id.values())

    async def close(self) -> None:
        """Close the Redis connection pool."""
        await self._redis.aclose()
