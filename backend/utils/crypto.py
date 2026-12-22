from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Mapping, Sequence


class JWTVerificationError(ValueError):
    """Raised when an incoming HS256 JWT fails signature or claim validation."""


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def create_hs256_jwt(payload: Mapping[str, object], secret: str) -> str:
    """Sign a compact HS256 JWT (used for LiveKit webhook auth and testing)."""
    header_b64 = _b64url_encode(
        json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8")
    )
    payload_b64 = _b64url_encode(
        json.dumps(dict(payload), separators=(",", ":")).encode("utf-8")
    )
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def verify_hs256_jwt(
    token: str,
    secret: str,
    *,
    raw_body: bytes | None = None,
    leeway_seconds: int = 30,
) -> dict[str, object]:
    """Verify an HS256 JWT signature, expiry, and optional LiveKit SHA-256 body hash."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise JWTVerificationError("Malformed JWT")

    header_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64))
        payload = json.loads(_b64url_decode(payload_b64))
    except Exception as exc:
        raise JWTVerificationError("Invalid JWT encoding") from exc

    if not isinstance(header, dict) or header.get("alg") != "HS256":
        raise JWTVerificationError("Unsupported JWT algorithm")
    if not isinstance(payload, dict):
        raise JWTVerificationError("Invalid JWT payload")

    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    try:
        actual_sig = _b64url_decode(sig_b64)
    except Exception as exc:
        raise JWTVerificationError("Invalid JWT signature encoding") from exc

    if not hmac.compare_digest(actual_sig, expected_sig):
        raise JWTVerificationError("Invalid JWT signature")

    now = time.time()
    exp = payload.get("exp")
    if isinstance(exp, (int, float)) and now > exp + leeway_seconds:
        raise JWTVerificationError("JWT has expired")

    nbf = payload.get("nbf")
    if isinstance(nbf, (int, float)) and now < nbf - leeway_seconds:
        raise JWTVerificationError("JWT not yet valid")

    sha_claim = payload.get("sha256")
    if raw_body is not None and isinstance(sha_claim, str) and sha_claim:
        body_digest = base64.b64encode(hashlib.sha256(raw_body).digest()).decode("ascii")
        if not hmac.compare_digest(sha_claim, body_digest):
            raise JWTVerificationError("JWT body digest mismatch")

    return {str(k): v for k, v in payload.items()}


def mask_phone(phone: str) -> str:
    """Mask all but the last four digits of a phone number for safe display/logging."""
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) <= 4:
        return "****"
    return f"***-***-{digits[-4:]}"


def redact_phi(
    payload: Mapping[str, object],
    phi_keys: Sequence[str] = (
        "caller_number",
        "first_name",
        "last_name",
        "date_of_birth",
        "phone",
        "member_id",
    ),
) -> dict[str, object]:
    """Return a copy of `payload` with PHI keys replaced by `[REDACTED]`."""
    phi_set = set(phi_keys)
    return {k: ("[REDACTED]" if k in phi_set else v) for k, v in payload.items()}


def hash_identifier(value: str, salt: str = "") -> str:
    """Return a deterministic SHA-256 hex digest for correlating records without raw PHI."""
    return hashlib.sha256(f"{salt}:{value}".encode()).hexdigest()
