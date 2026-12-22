from __future__ import annotations

import hashlib


def build_idempotency_key(session_id: str, action: str = "book") -> str:
    """Build a deterministic, collision-resistant idempotency key for retries."""
    raw = f"{action}:{session_id}".encode()
    digest = hashlib.sha256(raw).hexdigest()[:24]
    return f"idem-{action}-{digest}"
