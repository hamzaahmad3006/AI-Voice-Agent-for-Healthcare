import type { BookingConfirmation } from '@/types/appointment';
import type {
  SessionEndResponse,
  SessionStartResponse,
  TurnResponse,
} from '@/types/conversation';

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000';

export async function startSession(): Promise<SessionStartResponse> {
  const res = await fetch(`${API_BASE}/sessions`, { method: 'POST' });
  if (!res.ok) throw new Error(`Failed to start session: ${res.status}`);
  return res.json() as Promise<SessionStartResponse>;
}

export async function sendTurn(
  sessionId: string,
  text: string,
): Promise<TurnResponse> {
  const res = await fetch(`${API_BASE}/sessions/${sessionId}/turn`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  });
  if (!res.ok) throw new Error(`Turn failed: ${res.status}`);
  return res.json() as Promise<TurnResponse>;
}

export async function endSession(sessionId: string): Promise<SessionEndResponse> {
  const res = await fetch(`${API_BASE}/sessions/${sessionId}/end`, {
    method: 'POST',
  });
  if (!res.ok) throw new Error(`Failed to end session: ${res.status}`);
  return res.json() as Promise<SessionEndResponse>;
}

export async function fetchBookingConfirmation(
  sessionId: string,
): Promise<BookingConfirmation | null> {
  const res = await fetch(`${API_BASE}/sessions/${sessionId}/booking`, {
    cache: 'no-store',
  });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`Failed to load booking: ${res.status}`);
  const raw = (await res.json()) as Record<string, unknown>;
  return {
    sessionId: raw['session_id'] as string,
    appointmentId: raw['appointment_id'] as string,
    confirmationCode: (raw['confirmation_code'] as string | null) ?? null,
    slotId: (raw['slot_id'] as string | null) ?? null,
    status: raw['status'] as BookingConfirmation['status'],
    providerId: (raw['provider_id'] as string | null) ?? null,
    providerName: (raw['provider_name'] as string | null) ?? null,
    providerSpecialty: (raw['provider_specialty'] as string | null) ?? null,
    locationId: (raw['location_id'] as string | null) ?? null,
    locationName: (raw['location_name'] as string | null) ?? null,
    locationAddress: (raw['location_address'] as string | null) ?? null,
    start: (raw['start'] as string | null) ?? null,
    end: (raw['end'] as string | null) ?? null,
    visitType: (raw['visit_type'] as string | null) ?? null,
    reason: (raw['reason'] as string | null) ?? null,
    insurerName: (raw['insurer_name'] as string | null) ?? null,
    insuranceStatus: (raw['insurance_status'] as string | null) ?? null,
  };
}

export async function cancelBooking(sessionId: string): Promise<BookingConfirmation> {
  const res = await fetch(`${API_BASE}/sessions/${sessionId}/booking/cancel`, {
    method: 'POST',
  });
  if (!res.ok) throw new Error(`Failed to cancel booking: ${res.status}`);
  const raw = (await res.json()) as Record<string, unknown>;
  return {
    sessionId: raw['session_id'] as string,
    appointmentId: raw['appointment_id'] as string,
    confirmationCode: (raw['confirmation_code'] as string | null) ?? null,
    slotId: (raw['slot_id'] as string | null) ?? null,
    status: raw['status'] as BookingConfirmation['status'],
    providerId: (raw['provider_id'] as string | null) ?? null,
    providerName: (raw['provider_name'] as string | null) ?? null,
    providerSpecialty: (raw['provider_specialty'] as string | null) ?? null,
    locationId: (raw['location_id'] as string | null) ?? null,
    locationName: (raw['location_name'] as string | null) ?? null,
    locationAddress: (raw['location_address'] as string | null) ?? null,
    start: (raw['start'] as string | null) ?? null,
    end: (raw['end'] as string | null) ?? null,
    visitType: (raw['visit_type'] as string | null) ?? null,
    reason: (raw['reason'] as string | null) ?? null,
    insurerName: (raw['insurer_name'] as string | null) ?? null,
    insuranceStatus: (raw['insurance_status'] as string | null) ?? null,
  };
}
