from __future__ import annotations

import httpx

from config import settings
from models.patient import (
    PatientCreateRequest,
    PatientCreateResponse,
    PatientLookupRequest,
    PatientLookupResponse,
    PatientMatchStatus,
    PatientRecord,
)
from utils.time import utc_now_iso

_HTTP_TIMEOUT = 10.0


def _fhir_headers() -> dict[str, str]:
    headers: dict[str, str] = {
        "Accept": "application/fhir+json",
        "Content-Type": "application/fhir+json",
    }
    if settings.fhir_api_key:
        headers["Authorization"] = f"Bearer {settings.fhir_api_key}"
    return headers


def _require_fhir_url() -> str:
    base = settings.fhir_base_url.rstrip("/")
    if not base:
        raise RuntimeError("FHIR_BASE_URL must be configured when USE_MOCK_FHIR=false")
    return base


def _parse_fhir_patient(resource: dict[str, object]) -> PatientRecord:
    fhir_id = str(resource.get("id", ""))
    names = resource.get("name")
    first_name = ""
    last_name = ""
    if isinstance(names, list) and names:
        primary = names[0]
        if isinstance(primary, dict):
            last_name = str(primary.get("family", ""))
            given = primary.get("given")
            if isinstance(given, list) and given:
                first_name = str(given[0])

    telecom = resource.get("telecom")
    phone = ""
    email: str | None = None
    if isinstance(telecom, list):
        for entry in telecom:
            if not isinstance(entry, dict):
                continue
            system = entry.get("system")
            value = entry.get("value")
            if system == "phone" and isinstance(value, str) and not phone:
                phone = value
            elif system == "email" and isinstance(value, str) and email is None:
                email = value

    addresses = resource.get("address")
    postal_code: str | None = None
    if isinstance(addresses, list) and addresses:
        addr = addresses[0]
        if isinstance(addr, dict) and isinstance(addr.get("postalCode"), str):
            postal_code = str(addr["postalCode"])

    meta = resource.get("meta")
    created_at = utc_now_iso()
    if isinstance(meta, dict) and isinstance(meta.get("lastUpdated"), str):
        created_at = str(meta["lastUpdated"])

    return PatientRecord(
        patient_id=f"pat-{fhir_id}" if fhir_id and not fhir_id.startswith("pat-") else fhir_id,
        fhir_id=fhir_id,
        first_name=first_name,
        last_name=last_name,
        dob=str(resource.get("birthDate", "")),
        phone=phone,
        email=email,
        postal_code=postal_code,
        is_new=False,
        created_at=created_at,
    )


async def lookup_patient(request: PatientLookupRequest) -> PatientLookupResponse:
    """Route patient lookup to mock or real FHIR R4 server."""
    if settings.use_mock_fhir:
        from mocks import fhir_mock
        return await fhir_mock.lookup(request)

    base = _require_fhir_url()
    params = {
        "given": request.first_name,
        "family": request.last_name,
        "birthdate": request.date_of_birth,
        "phone": request.phone,
    }
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.get(f"{base}/Patient", params=params, headers=_fhir_headers())
        resp.raise_for_status()
        bundle = resp.json()

    entries = bundle.get("entry", []) if isinstance(bundle, dict) else []
    patients: list[PatientRecord] = []
    if isinstance(entries, list):
        for item in entries:
            if isinstance(item, dict) and isinstance(item.get("resource"), dict):
                patients.append(_parse_fhir_patient(item["resource"]))

    if len(patients) == 1:
        return PatientLookupResponse(
            status=PatientMatchStatus.EXISTING_PATIENT,
            patient=patients[0],
            candidates=[],
        )
    if len(patients) > 1:
        return PatientLookupResponse(
            status=PatientMatchStatus.AMBIGUOUS,
            patient=None,
            candidates=patients,
        )
    return PatientLookupResponse(
        status=PatientMatchStatus.NO_MATCH,
        patient=None,
        candidates=[],
    )


async def get_patient_by_id(patient_id: str) -> PatientRecord | None:
    """Fetch a patient by internal ID from FHIR (or the mock)."""
    if settings.use_mock_fhir:
        from mocks import fhir_mock
        return await fhir_mock.get_by_id(patient_id)

    base = _require_fhir_url()
    fhir_id = patient_id.removeprefix("pat-")
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.get(f"{base}/Patient/{fhir_id}", headers=_fhir_headers())
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        payload = resp.json()
    if not isinstance(payload, dict):
        return None
    return _parse_fhir_patient(payload)


async def create_patient(request: PatientCreateRequest) -> PatientCreateResponse:
    """Route patient creation to mock or real FHIR R4 server."""
    if settings.use_mock_fhir:
        from mocks import fhir_mock
        return await fhir_mock.create(request)

    base = _require_fhir_url()
    fhir_payload: dict[str, object] = {
        "resourceType": "Patient",
        "name": [{"family": request.last_name, "given": [request.first_name]}],
        "birthDate": request.date_of_birth,
        "telecom": [{"system": "phone", "value": request.phone}],
        "extension": [
            {
                "url": "https://vocalhealth.ai/fhir/StructureDefinition/consent-ref",
                "valueString": request.consent_ref,
            }
        ],
    }
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.post(
            f"{base}/Patient", json=fhir_payload, headers=_fhir_headers()
        )
        resp.raise_for_status()
        created = resp.json()

    fhir_id = str(created.get("id", "")) if isinstance(created, dict) else ""
    now = utc_now_iso()
    return PatientCreateResponse(
        patient_id=f"pat-{fhir_id}" if fhir_id else "",
        fhir_id=fhir_id,
        created=True,
        created_at=now,
    )
