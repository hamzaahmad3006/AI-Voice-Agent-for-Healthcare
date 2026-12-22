import type { AnalyticsSummary } from '@/types/analytics';
import type { BookingConfirmation } from '@/types/appointment';

const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000';

export async function fetchAnalyticsSummary(): Promise<AnalyticsSummary> {
  const res = await fetch(`${API}/analytics/summary`, { cache: 'no-store' });
  if (!res.ok) throw new Error(`GET /analytics/summary failed: ${res.status}`);
  const raw = (await res.json()) as Record<string, unknown>;
  const tools = (raw['tool_metrics'] as Array<Record<string, unknown>> | undefined) ?? [];

  return {
    totalSessions: (raw['total_sessions'] as number) ?? 0,
    activeSessions: (raw['active_sessions'] as number) ?? 0,
    bookedSessions: (raw['booked_sessions'] as number) ?? 0,
    handoffSessions: (raw['handoff_sessions'] as number) ?? 0,
    noBookingSessions: (raw['no_booking_sessions'] as number) ?? 0,
    errorSessions: (raw['error_sessions'] as number) ?? 0,
    bookingConversionRate: (raw['booking_conversion_rate'] as number) ?? 0,
    consentGrantRate: (raw['consent_grant_rate'] as number) ?? 0,
    avgTurnLatencyMs: (raw['avg_turn_latency_ms'] as number) ?? 0,
    p50TurnLatencyMs: (raw['p50_turn_latency_ms'] as number) ?? 0,
    p95TurnLatencyMs: (raw['p95_turn_latency_ms'] as number) ?? 0,
    stateDistribution: (raw['state_distribution'] as Record<string, number>) ?? {},
    toolMetrics: tools.map((t) => ({
      tool: t['tool'] as string,
      totalCalls: t['total_calls'] as number,
      okCalls: t['ok_calls'] as number,
      errorCalls: t['error_calls'] as number,
      successRate: t['success_rate'] as number,
      avgLatencyMs: t['avg_latency_ms'] as number,
    })),
  };
}

export async function fetchAppointments(): Promise<BookingConfirmation[]> {
  const res = await fetch(`${API}/appointments`, { cache: 'no-store' });
  if (!res.ok) throw new Error(`GET /appointments failed: ${res.status}`);
  const rows = (await res.json()) as Array<Record<string, unknown>>;
  return rows.map((raw) => ({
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
  }));
}
