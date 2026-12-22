from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderInfo:
    provider_id: str
    name: str
    specialty: str


@dataclass(frozen=True)
class LocationInfo:
    location_id: str
    name: str
    address: str


PROVIDERS: dict[str, ProviderInfo] = {
    "prov-001": ProviderInfo("prov-001", "Dr. Sarah Mitchell", "Internal Medicine"),
    "prov-002": ProviderInfo("prov-002", "Dr. David Patel", "Family Medicine"),
    "prov-003": ProviderInfo("prov-003", "Dr. Elena Gomez", "Cardiology"),
}

LOCATIONS: dict[str, LocationInfo] = {
    "LOC001": LocationInfo("LOC001", "VocalHealth Downtown Clinic", "100 Main St, Suite 200"),
    "LOC002": LocationInfo("LOC002", "VocalHealth Northside Center", "450 North Ave, Floor 3"),
    "LOC003": LocationInfo("LOC003", "VocalHealth Eastside Medical", "820 East Blvd, Bldg B"),
    "loc-downtown": LocationInfo(
        "loc-downtown", "VocalHealth Downtown Clinic", "100 Main St, Suite 200"
    ),
    "loc-default": LocationInfo(
        "loc-default", "VocalHealth Main Medical Center", "100 Main St, Suite 200"
    ),
}


def resolve_provider(provider_id: str | None) -> ProviderInfo | None:
    if not provider_id:
        return None
    return PROVIDERS.get(
        provider_id,
        ProviderInfo(provider_id=provider_id, name=f"Provider {provider_id}", specialty="General"),
    )


def resolve_location(location_id: str | None) -> LocationInfo | None:
    if not location_id:
        return None
    return LOCATIONS.get(
        location_id,
        LocationInfo(location_id=location_id, name=location_id, address="Clinic Location"),
    )
