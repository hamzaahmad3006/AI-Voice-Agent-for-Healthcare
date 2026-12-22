from __future__ import annotations

import httpx

from config import settings
from models.insurance import InsuranceCheckRequest, InsuranceCheckResponse

_HTTP_TIMEOUT = 10.0


def _insurance_headers() -> dict[str, str]:
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if settings.insurance_api_key:
        headers["Authorization"] = f"Bearer {settings.insurance_api_key}"
    return headers


def _require_insurance_url() -> str:
    base = settings.insurance_base_url.rstrip("/")
    if not base:
        raise RuntimeError(
            "INSURANCE_BASE_URL must be configured when USE_MOCK_INSURANCE=false"
        )
    return base


async def check_insurance(request: InsuranceCheckRequest) -> InsuranceCheckResponse:
    """Route insurance eligibility check to mock or real eligibility API."""
    if settings.use_mock_insurance:
        from mocks import insurance_mock
        return await insurance_mock.check(request)

    base = _require_insurance_url()
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.post(
            f"{base}/eligibility/check",
            json=request.model_dump(),
            headers=_insurance_headers(),
        )
        resp.raise_for_status()

    return InsuranceCheckResponse.model_validate_json(resp.text)
