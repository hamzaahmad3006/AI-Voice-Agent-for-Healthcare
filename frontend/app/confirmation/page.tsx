'use client';

import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { Suspense, useEffect, useState } from 'react';
import { cancelBooking, fetchBookingConfirmation } from '@/services/conversationService';
import type { BookingConfirmation } from '@/types/appointment';

function formatDate(iso: string | null): string {
  if (!iso) return 'Scheduled date';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleDateString(undefined, {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  });
}

function formatTime(iso: string | null): string {
  if (!iso) return 'Scheduled time';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleTimeString(undefined, {
    hour: 'numeric',
    minute: '2-digit',
  });
}

function toIcsTimestamp(iso: string | null, fallbackOffsetMinutes = 0): string {
  const date = iso ? new Date(iso) : new Date(Date.now() + fallbackOffsetMinutes * 60_000);
  const safe = Number.isNaN(date.getTime()) ? new Date() : date;
  return safe.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}Z$/, 'Z');
}

function triggerDownload(filename: string, content: string, mimeType: string): void {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}

function insuranceBadge(booking: BookingConfirmation): { label: string; style: string } {
  const status = booking.insuranceStatus?.toLowerCase();
  if (status === 'eligible') {
    return {
      label: booking.insurerName ? `Verified (${booking.insurerName})` : 'Verified',
      style: 'bg-secondary text-on-secondary',
    };
  }
  if (status === 'self_pay' || booking.insurerName?.toLowerCase() === 'self_pay') {
    return {
      label: 'Self-Pay',
      style: 'bg-primary-fixed text-on-primary-fixed-variant',
    };
  }
  if (status === 'ineligible') {
    return {
      label: 'Out of Network',
      style: 'bg-error-container text-on-error-container',
    };
  }
  return {
    label: 'Pending Staff Review',
    style: 'bg-surface-container-highest text-on-surface-variant',
  };
}

function ConfirmationContent(): JSX.Element {
  const searchParams = useSearchParams();
  const sessionId = searchParams.get('session_id');

  const [booking, setBooking] = useState<BookingConfirmation | null>(null);
  const [loading, setLoading] = useState<boolean>(Boolean(sessionId));
  const [error, setError] = useState<string | null>(null);
  const [confirmingCancel, setConfirmingCancel] = useState(false);
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => {
    if (!sessionId) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);

    fetchBookingConfirmation(sessionId)
      .then((data) => {
        if (!cancelled) {
          setBooking(data);
          setLoading(false);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Unable to load booking details');
          setLoading(false);
        }
      });

    return (): void => {
      cancelled = true;
    };
  }, [sessionId]);

  const handleCancelBooking = async (): Promise<void> => {
    if (!booking) return;
    setCancelling(true);
    try {
      const updated = await cancelBooking(booking.sessionId);
      setBooking(updated);
      setConfirmingCancel(false);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Unable to cancel appointment');
    } finally {
      setCancelling(false);
    }
  };

  const handleDownloadReceipt = (): void => {
    if (!booking) return;
    const lines = [
      '========================================',
      '  VOCALHEALTH AI — APPOINTMENT RECEIPT  ',
      '========================================',
      `Confirmation Code : ${booking.confirmationCode ?? 'N/A'}`,
      `Appointment ID    : ${booking.appointmentId}`,
      `Status            : ${booking.status.toUpperCase()}`,
      `Provider          : ${booking.providerName ?? booking.providerId ?? 'Assigned Provider'}`,
      `Specialty         : ${booking.providerSpecialty ?? 'General'}`,
      `Date              : ${formatDate(booking.start)}`,
      `Time              : ${formatTime(booking.start)}`,
      `Location          : ${booking.locationName ?? booking.locationId ?? 'Clinic'}`,
      `Address           : ${booking.locationAddress ?? ''}`,
      `Reason for Visit  : ${booking.reason ?? 'Consultation'}`,
      `Insurance         : ${booking.insurerName ?? 'Not specified'} (${booking.insuranceStatus ?? 'pending'})`,
      '========================================',
    ];
    triggerDownload(
      `appointment-${booking.confirmationCode ?? booking.appointmentId}.txt`,
      lines.join('\n'),
      'text/plain;charset=utf-8',
    );
  };

  const handleAddToCalendar = (): void => {
    if (!booking) return;
    const dtStart = toIcsTimestamp(booking.start, 0);
    const dtEnd = toIcsTimestamp(booking.end, 30);
    const summary = `Medical Appointment — ${booking.providerName ?? 'VocalHealth AI'}`;
    const location = [booking.locationName, booking.locationAddress].filter(Boolean).join(', ');
    const description = `Confirmation Code: ${booking.confirmationCode ?? booking.appointmentId}\\nReason: ${booking.reason ?? 'Consultation'}`;

    const ics = [
      'BEGIN:VCALENDAR',
      'VERSION:2.0',
      'PRODID:-//VocalHealth AI//Appointment Scheduler//EN',
      'BEGIN:VEVENT',
      `UID:${booking.appointmentId}@vocalhealth.ai`,
      `DTSTAMP:${toIcsTimestamp(null)}`,
      `DTSTART:${dtStart}`,
      `DTEND:${dtEnd}`,
      `SUMMARY:${summary}`,
      `LOCATION:${location}`,
      `DESCRIPTION:${description}`,
      'END:VEVENT',
      'END:VCALENDAR',
    ].join('\r\n');

    triggerDownload(
      `appointment-${booking.confirmationCode ?? booking.appointmentId}.ics`,
      ics,
      'text/calendar;charset=utf-8',
    );
  };

  if (loading) {
    return (
      <div className="glass-card rounded-xl p-xl flex flex-col items-center text-center">
        <span className="material-symbols-outlined text-primary text-5xl animate-pulse mb-sm">
          hourglass_top
        </span>
        <h1 className="font-headline-md text-headline-md text-on-surface">
          Loading Confirmation...
        </h1>
      </div>
    );
  }

  if (error !== null || booking === null) {
    return (
      <div className="glass-card rounded-xl p-md md:p-lg flex flex-col items-center text-center">
        <div className="w-20 h-20 bg-surface-container-high rounded-full flex items-center justify-center mb-md">
          <span className="material-symbols-outlined text-on-surface-variant text-4xl">
            event_busy
          </span>
        </div>
        <h1 className="font-headline-lg-mobile md:font-headline-lg text-headline-lg-mobile md:text-headline-lg text-on-surface mb-xs">
          No Confirmed Booking Found
        </h1>
        <p className="font-body-md text-body-md text-on-surface-variant mb-lg max-w-md">
          {error ??
            'This call ended before an appointment was finalized. You can start a new voice session or review the call audit log in the dashboard.'}
        </p>
        <div className="flex flex-col md:flex-row gap-md w-full">
          <Link
            href="/call"
            className="flex-1 bg-primary text-on-primary hover:bg-primary/90 transition-all duration-300 py-md rounded-lg font-body-md font-bold flex items-center justify-center gap-sm"
          >
            <span className="material-symbols-outlined">mic</span>
            Start New Call
          </Link>
          <Link
            href={sessionId ? `/sessions/${sessionId}` : '/dashboard'}
            className="flex-1 border-2 border-outline hover:bg-surface-variant transition-all duration-300 py-md rounded-lg font-body-md font-bold text-on-surface flex items-center justify-center gap-sm"
          >
            <span className="material-symbols-outlined">receipt_long</span>
            {sessionId ? 'View Session Audit' : 'Open Dashboard'}
          </Link>
        </div>
      </div>
    );
  }

  const badge = insuranceBadge(booking);
  const isCancelled = booking.status === 'cancelled';

  return (
    <div className="glass-card rounded-xl p-md md:p-lg flex flex-col items-center text-center">
      {/* Status icon */}
      <div
        className={`w-20 h-20 md:w-24 md:h-24 rounded-full flex items-center justify-center mb-md ${
          isCancelled ? 'bg-error-container' : 'bg-secondary-container success-glow'
        }`}
      >
        <span
          className={`material-symbols-outlined text-5xl md:text-6xl font-bold ${
            isCancelled ? 'text-on-error-container' : 'text-on-secondary-container'
          }`}
          style={{ fontVariationSettings: "'wght' 700" }}
        >
          {isCancelled ? 'event_busy' : 'check'}
        </span>
      </div>

      <h1 className="font-headline-lg-mobile md:font-headline-lg text-headline-lg-mobile md:text-headline-lg text-on-surface mb-xs">
        {isCancelled ? 'Appointment Cancelled' : 'Appointment Confirmed'}
      </h1>
      {booking.confirmationCode !== null && (
        <span
          className={`mb-sm rounded-full px-md py-xs font-label-caps text-label-caps ${
            isCancelled
              ? 'bg-error-container text-on-error-container'
              : 'bg-primary-fixed text-on-primary-fixed-variant'
          }`}
        >
          {isCancelled ? 'CANCELLED' : 'CONFIRMATION CODE'}: {booking.confirmationCode}
        </span>
      )}
      <p className="font-body-md text-body-md text-on-surface-variant mb-lg">
        {isCancelled
          ? 'This appointment has been cancelled and the slot has been released.'
          : 'Your appointment has been booked and recorded in our audited scheduling system.'}
      </p>

      {/* Details card */}
      <div className="w-full bg-surface-container-low rounded-lg p-md md:p-gutter mb-lg text-left border-l-4 border-secondary">
        <div className="grid grid-cols-1 gap-md">
          {/* Doctor */}
          <div className="flex items-start gap-md">
            <span className="material-symbols-outlined text-primary mt-1">person</span>
            <div>
              <p className="font-label-caps text-label-caps text-on-surface-variant uppercase tracking-wider">
                Doctor
              </p>
              <p className="font-headline-md text-headline-md text-on-surface">
                {booking.providerName ?? booking.providerId ?? 'Assigned Provider'}
              </p>
              <p className="font-caption text-caption text-secondary">
                {booking.providerSpecialty ?? 'Healthcare Specialist'}
              </p>
            </div>
          </div>

          <div className="h-px bg-outline-variant/30 w-full" />

          {/* Date + Time */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-md">
            <div className="flex items-start gap-md">
              <span className="material-symbols-outlined text-primary mt-1">calendar_today</span>
              <div>
                <p className="font-label-caps text-label-caps text-on-surface-variant uppercase">
                  Date
                </p>
                <p className="font-body-lg text-body-lg text-on-surface">
                  {formatDate(booking.start)}
                </p>
              </div>
            </div>
            <div className="flex items-start gap-md">
              <span className="material-symbols-outlined text-primary mt-1">schedule</span>
              <div>
                <p className="font-label-caps text-label-caps text-on-surface-variant uppercase">
                  Time
                </p>
                <p className="font-body-lg text-body-lg text-on-surface">
                  {formatTime(booking.start)}
                </p>
              </div>
            </div>
          </div>

          <div className="h-px bg-outline-variant/30 w-full" />

          {/* Location & Reason */}
          <div className="flex items-start gap-md">
            <span className="material-symbols-outlined text-primary mt-1">location_on</span>
            <div className="flex-grow">
              <p className="font-label-caps text-label-caps text-on-surface-variant uppercase">
                Location
              </p>
              <p className="font-body-lg text-body-lg text-on-surface">
                {booking.locationName ?? booking.locationId ?? 'VocalHealth Medical Center'}
              </p>
              {booking.locationAddress && (
                <p className="font-caption text-caption text-on-surface-variant">
                  {booking.locationAddress}
                </p>
              )}
              {booking.reason && (
                <p className="mt-xs font-caption text-caption text-secondary">
                  Visit Reason: {booking.reason}
                </p>
              )}
            </div>
          </div>

          <div className="h-px bg-outline-variant/30 w-full" />

          {/* Insurance */}
          <div className="flex items-center justify-between bg-secondary/5 p-sm rounded-lg">
            <div className="flex items-center gap-md">
              <span className="material-symbols-outlined text-secondary">verified_user</span>
              <p className="font-body-md text-body-md text-on-surface">Insurance Status</p>
            </div>
            <span
              className={`${badge.style} px-sm py-xs rounded-full font-label-caps text-label-caps`}
            >
              {badge.label}
            </span>
          </div>
        </div>
      </div>

      {/* Action buttons */}
      {!isCancelled ? (
        <div className="flex flex-col md:flex-row gap-md w-full">
          <button
            type="button"
            onClick={handleDownloadReceipt}
            className="flex-1 border-2 border-outline hover:bg-surface-variant transition-all duration-300 py-md rounded-lg font-body-md font-bold text-on-surface flex items-center justify-center gap-sm active:scale-95"
          >
            <span className="material-symbols-outlined">download</span>
            Download Receipt
          </button>
          <button
            type="button"
            onClick={handleAddToCalendar}
            className="flex-1 bg-primary text-on-primary hover:bg-primary/90 transition-all duration-300 py-md rounded-lg font-body-md font-bold flex items-center justify-center gap-sm active:scale-95 shadow-lg shadow-primary/20"
          >
            <span className="material-symbols-outlined">calendar_add_on</span>
            Add to Calendar
          </button>
        </div>
      ) : (
        <Link
          href="/call"
          className="w-full bg-primary text-on-primary hover:bg-primary/90 transition-all duration-300 py-md rounded-lg font-body-md font-bold flex items-center justify-center gap-sm"
        >
          <span className="material-symbols-outlined">mic</span>
          Book a New Appointment
        </Link>
      )}

      {/* Inline cancel confirmation */}
      {!isCancelled && confirmingCancel && (
        <div className="mt-md w-full rounded-lg border border-error/30 bg-error-container/40 p-sm flex flex-wrap items-center justify-between gap-sm">
          <p className="font-caption text-caption text-on-error-container">
            Cancel this appointment and release the time slot?
          </p>
          <div className="flex gap-xs">
            <button
              type="button"
              disabled={cancelling}
              onClick={() => {
                void handleCancelBooking();
              }}
              className="rounded-lg bg-error px-sm py-xs font-label-caps text-label-caps text-on-error disabled:opacity-50"
            >
              {cancelling ? 'Cancelling…' : 'Confirm Cancel'}
            </button>
            <button
              type="button"
              onClick={() => setConfirmingCancel(false)}
              className="rounded-lg border border-outline-variant px-sm py-xs font-label-caps text-label-caps text-on-surface-variant"
            >
              Keep
            </button>
          </div>
        </div>
      )}

      <div className="mt-lg flex flex-wrap items-center justify-center gap-md">
        <Link
          href={`/sessions/${booking.sessionId}`}
          className="font-caption text-caption text-primary hover:underline"
        >
          View Session Audit Log
        </Link>
        <span className="text-outline">•</span>
        <Link
          href="/appointments"
          className="font-caption text-caption text-on-surface-variant hover:text-primary transition-colors underline decoration-dotted"
        >
          All Appointments
        </Link>
        {!isCancelled && !confirmingCancel && (
          <>
            <span className="text-outline">•</span>
            <button
              type="button"
              onClick={() => setConfirmingCancel(true)}
              className="font-caption text-caption text-error hover:underline"
            >
              Cancel Appointment
            </button>
          </>
        )}
      </div>
    </div>
  );
}

export default function ConfirmationPage(): JSX.Element {
  return (
    <>
      {/* Top Nav */}
      <header className="fixed top-0 left-0 w-full z-50 flex justify-between items-center px-margin-mobile md:px-margin-desktop h-16 bg-surface/70 backdrop-blur-xl shadow-sm">
        <Link href="/" className="flex items-center gap-xs">
          <span className="material-symbols-outlined text-primary text-3xl fill-icon">
            health_metrics
          </span>
          <span className="font-headline-md text-headline-md font-bold text-primary">
            VocalHealth AI
          </span>
        </Link>
        <div className="flex items-center gap-md">
          <Link
            href="/dashboard"
            aria-label="Dashboard"
            className="material-symbols-outlined text-on-surface-variant hover:text-primary transition-colors duration-300 active:scale-95"
          >
            dashboard
          </Link>
          <Link
            href="/health"
            aria-label="Service Health"
            className="material-symbols-outlined text-on-surface-variant hover:text-primary transition-colors duration-300 active:scale-95"
          >
            monitor_heart
          </Link>
        </div>
      </header>

      {/* Main */}
      <main className="flex-grow pt-24 pb-12 px-margin-mobile flex items-center justify-center relative overflow-hidden">
        <div className="absolute -top-24 -left-24 w-96 h-96 bg-primary/5 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute top-1/2 -right-24 w-64 h-64 bg-secondary/5 rounded-full blur-3xl pointer-events-none" />

        <div className="w-full max-w-xl animate-fade-up">
          <Suspense
            fallback={
              <div className="glass-card rounded-xl p-xl text-center">
                <p className="font-body-md text-on-surface-variant">Loading confirmation…</p>
              </div>
            }
          >
            <ConfirmationContent />
          </Suspense>
        </div>
      </main>

      {/* Footer */}
      <footer className="w-full py-md px-margin-mobile md:px-margin-desktop flex flex-col md:flex-row justify-between items-center gap-sm bg-surface-container border-t border-outline-variant">
        <div className="flex flex-col items-center md:items-start gap-xs">
          <span className="font-label-caps text-label-caps text-on-surface-variant">
            VocalHealth AI
          </span>
          <p className="font-caption text-caption text-secondary">
            © 2026 VocalHealth AI. HIPAA Aligned &amp; Audited.
          </p>
        </div>
        <div className="flex gap-md flex-wrap justify-center">
          <Link
            className="font-caption text-caption text-on-surface-variant hover:text-primary underline transition-all duration-300"
            href="/dashboard"
          >
            Dashboard
          </Link>
          <Link
            className="font-caption text-caption text-on-surface-variant hover:text-primary underline transition-all duration-300"
            href="/sessions"
          >
            Sessions
          </Link>
          <Link
            className="font-caption text-caption text-on-surface-variant hover:text-primary underline transition-all duration-300"
            href="/health"
          >
            Health
          </Link>
        </div>
      </footer>
    </>
  );
}
