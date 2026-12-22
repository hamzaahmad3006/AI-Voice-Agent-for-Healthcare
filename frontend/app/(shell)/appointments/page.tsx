'use client';

import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';

import { fetchAppointments } from '@/services/analyticsService';
import { cancelBooking } from '@/services/conversationService';
import type { BookingConfirmation } from '@/types/appointment';

function formatSlot(iso: string | null): string {
  if (!iso) return 'Scheduled';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });
}

export default function AppointmentsPage(): JSX.Element {
  const [appointments, setAppointments] = useState<BookingConfirmation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [cancellingId, setCancellingId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await fetchAppointments();
      setAppointments(list);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load appointments');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleCancel = async (sessionId: string): Promise<void> => {
    setCancellingId(sessionId);
    try {
      const updated = await cancelBooking(sessionId);
      setAppointments((prev) =>
        prev.map((item) => (item.sessionId === sessionId ? updated : item)),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to cancel appointment');
    } finally {
      setCancellingId(null);
    }
  };

  return (
    <div>
      <div className="mb-md flex items-center justify-between">
        <div>
          <h2 className="font-headline-md text-headline-md text-on-surface">Appointments</h2>
          <p className="font-body-md text-body-md text-on-surface-variant mt-xs">
            All scheduled and cancelled appointments from audited voice calls.
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            void load();
          }}
          className="flex items-center gap-xs rounded-lg border border-outline-variant bg-surface-container-lowest px-sm py-xs font-label-caps text-label-caps text-on-surface-variant shadow-sm hover:bg-surface-container-low transition-colors"
        >
          <span className="material-symbols-outlined text-[16px]">refresh</span>
          REFRESH
        </button>
      </div>

      {error !== null && (
        <div className="mb-md rounded-lg bg-error-container px-md py-sm">
          <p className="font-caption text-caption text-on-error-container">{error}</p>
        </div>
      )}

      {loading && (
        <div className="flex justify-center py-xl">
          <p className="font-body-md text-body-md text-on-surface-variant">
            Loading appointments…
          </p>
        </div>
      )}

      {!loading && appointments.length === 0 && error === null && (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-outline-variant bg-surface-container-lowest py-xl text-center">
          <span className="material-symbols-outlined text-[48px] text-outline mb-sm">
            event_note
          </span>
          <p className="font-body-md text-body-md text-on-surface-variant mb-sm">
            No appointments booked yet
          </p>
          <Link
            href="/call"
            className="inline-flex items-center gap-xs rounded-lg bg-primary px-md py-xs font-label-caps text-label-caps text-on-primary"
          >
            <span className="material-symbols-outlined text-[16px]">mic</span>
            BOOK VIA VOICE AGENT
          </Link>
        </div>
      )}

      {appointments.length > 0 && (
        <div className="grid grid-cols-1 gap-md">
          {appointments.map((appt) => {
            const isCancelled = appt.status === 'cancelled';
            return (
              <div
                key={appt.sessionId}
                className="rounded-xl border border-outline-variant bg-surface-container-lowest p-md shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-md"
              >
                <div className="space-y-xs">
                  <div className="flex flex-wrap items-center gap-xs">
                    <span className="font-label-caps text-label-caps text-primary">
                      {appt.confirmationCode ?? appt.appointmentId}
                    </span>
                    <span
                      className={`rounded-full px-sm py-xs font-label-caps text-label-caps ${
                        isCancelled
                          ? 'bg-error-container text-on-error-container'
                          : 'bg-secondary-container text-on-secondary-container'
                      }`}
                    >
                      {appt.status.toUpperCase()}
                    </span>
                    {appt.insuranceStatus && (
                      <span className="rounded-full bg-surface-container-high px-sm py-xs font-caption text-caption text-on-surface-variant">
                        {appt.insurerName ?? 'Insurance'}: {appt.insuranceStatus}
                      </span>
                    )}
                  </div>
                  <p className="font-body-lg text-body-lg text-on-surface font-semibold">
                    {appt.providerName ?? appt.providerId ?? 'Assigned Provider'} ·{' '}
                    {formatSlot(appt.start)}
                  </p>
                  <p className="font-caption text-caption text-on-surface-variant">
                    {appt.locationName ?? appt.locationId ?? 'VocalHealth Clinic'}
                    {appt.reason ? ` — ${appt.reason}` : ''}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-xs">
                  <Link
                    href={`/confirmation?session_id=${encodeURIComponent(appt.sessionId)}`}
                    className="rounded-lg border border-outline-variant px-sm py-xs font-label-caps text-label-caps text-primary hover:bg-surface-container-low transition-colors"
                  >
                    RECEIPT
                  </Link>
                  <Link
                    href={`/sessions/${appt.sessionId}`}
                    className="rounded-lg border border-outline-variant px-sm py-xs font-label-caps text-label-caps text-on-surface-variant hover:bg-surface-container-low transition-colors"
                  >
                    AUDIT LOG
                  </Link>
                  {!isCancelled && (
                    <button
                      type="button"
                      disabled={cancellingId === appt.sessionId}
                      onClick={() => {
                        void handleCancel(appt.sessionId);
                      }}
                      className="rounded-lg bg-error-container px-sm py-xs font-label-caps text-label-caps text-on-error-container hover:opacity-85 disabled:opacity-50 transition-opacity"
                    >
                      {cancellingId === appt.sessionId ? 'CANCELLING…' : 'CANCEL'}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
