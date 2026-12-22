from __future__ import annotations

import time
from datetime import UTC, datetime


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO 8601 format."""
    return datetime.now(UTC).isoformat()


def monotonic_ms() -> float:
    """Return a high-resolution monotonic clock reading in milliseconds."""
    return time.perf_counter() * 1000.0


def elapsed_ms(started_ms: float) -> int:
    """Return non-negative elapsed milliseconds since `started_ms`."""
    return max(0, int(round(monotonic_ms() - started_ms)))
