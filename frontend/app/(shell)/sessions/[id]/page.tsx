'use client';

import Link from 'next/link';
import { useState } from 'react';

import StateBadge from '@/components/StateBadge';
import TurnLog from '@/components/TurnLog';
import { useSessionDetail } from '@/hooks/useSessionDetail';

interface Props {
  params: { id: string };
}

function maskValue(value: string | null): string {
  if (!value) return '—';
  if (value.length <= 4) return '••••';
  return `••••${value.slice(-4)}`;
}

export default function SessionDetailPage({ params }: Props): JSX.Element {
  const { id } = params;
  const { session, loading, error } = useSessionDetail(id);
  const [revealPhi, setRevealPhi] = useState(false);

  const handleExportJson = (): void => {
    if (!session) return;
    const blob = new Blob([JSON.stringify(session, null, 2)], {
      type: 'application/json;charset=utf-8',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `audit-${session.sessionId.slice(0, 8)}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center py-xl">
        <p className="font-body-md text-body-md text-on-surface-variant">Loading session…</p>
      </div>
    );
  }

  if (error !== null || session === null) {
    return (
      <div>
        <Link href="/sessions" className="mb-md inline-flex items-center gap-xs font-label-caps text-label-caps text-primary hover:underline">
          <span className="material-symbols-outlined text-[16px]">arrow_back</span>
          SESSIONS
        </Link>
        <div className="rounded-lg bg-error-container px-md py-sm">
          <p className="font-body-md text-body-md text-on-error-container">{error ?? 'Session not found.'}</p>
        </div>
      </div>
    );
  }

  return (
    <div>
      {/* Breadcrumb */}
      <Link href="/sessions" className="mb-md inline-flex items-center gap-xs font-label-caps text-label-caps text-on-surface-variant hover:text-primary transition-colors">
        <span className="material-symbols-outlined text-[16px]">arrow_back</span>
        SESSIONS
      </Link>

      {/* Header */}
      <div className="mb-md flex flex-wrap items-center gap-sm">
        <h2 className="font-headline-md text-headline-md text-on-surface font-mono">
          {session.sessionId.slice(0, 8).toUpperCase()}
        </h2>
        <StateBadge state={session.finalState} />
        {session.outcome !== null && (
          <span className="rounded-full bg-secondary-container px-sm py-xs font-label-caps text-label-caps text-on-secondary-container">
            {session.outcome.toUpperCase()}
          </span>
        )}
        <div className="ml-auto flex flex-wrap items-center gap-xs">
          <button
            type="button"
            onClick={() => setRevealPhi((prev) => !prev)}
            className="inline-flex items-center gap-xs rounded-lg border border-outline-variant bg-surface-container-lowest px-sm py-xs font-label-caps text-label-caps text-on-surface-variant hover:bg-surface-container-low transition-colors"
          >
            <span className="material-symbols-outlined text-[16px]">
              {revealPhi ? 'visibility_off' : 'visibility'}
            </span>
            {revealPhi ? 'HIDE PHI' : 'REVEAL PHI'}
          </button>
          <button
            type="button"
            onClick={handleExportJson}
            className="inline-flex items-center gap-xs rounded-lg border border-outline-variant bg-surface-container-lowest px-sm py-xs font-label-caps text-label-caps text-primary hover:bg-surface-container-low transition-colors"
          >
            <span className="material-symbols-outlined text-[16px]">download</span>
            EXPORT JSON
          </button>
          {session.outcome === 'booked' && (
            <Link
              href={`/confirmation?session_id=${encodeURIComponent(session.sessionId)}`}
              className="inline-flex items-center gap-xs rounded-lg bg-primary px-sm py-xs font-label-caps text-label-caps text-on-primary hover:opacity-90 transition-opacity"
            >
              <span className="material-symbols-outlined text-[16px]">verified</span>
              VIEW CONFIRMATION
            </Link>
          )}
        </div>
      </div>

      {/* Meta cards */}
      <div className="mb-md grid grid-cols-2 gap-md md:grid-cols-4">
        {[
          { icon: 'meeting_room', label: 'ROOM',    value: session.roomName },
          { icon: 'schedule',     label: 'STARTED', value: new Date(session.startedAt).toLocaleString() },
          { icon: 'event',        label: 'ENDED',   value: session.endedAt !== null ? new Date(session.endedAt).toLocaleString() : '—' },
          {
            icon: 'person',
            label: revealPhi ? 'PATIENT (PHI)' : 'PATIENT (MASKED)',
            value: revealPhi ? (session.patientId ?? '—') : maskValue(session.patientId),
          },
        ].map(({ icon, label, value }) => (
          <div key={label} className="rounded-xl border border-outline-variant bg-surface-container-lowest p-sm shadow-sm">
            <div className="flex items-center gap-xs mb-xs">
              <span className="material-symbols-outlined text-[16px] text-on-surface-variant">{icon}</span>
              <p className="font-label-caps text-label-caps text-on-surface-variant">{label}</p>
            </div>
            <p className="font-body-md text-body-md text-on-surface truncate">{value}</p>
          </div>
        ))}
      </div>

      {/* Consent events */}
      {session.consentEvents.length > 0 && (
        <div className="mb-md rounded-xl border border-outline-variant bg-surface-container-lowest shadow-sm overflow-hidden">
          <div className="border-b border-outline-variant px-md py-sm flex items-center justify-between">
            <span className="font-label-caps text-label-caps text-on-surface-variant">CONSENT AUDIT TRAIL</span>
            <span className="font-label-caps text-label-caps text-secondary">
              {session.consentEvents.length} RECORDED
            </span>
          </div>
          <div className="divide-y divide-outline-variant">
            {session.consentEvents.map((evt, i) => (
              <div key={i} className="px-md py-sm flex flex-wrap items-center justify-between gap-sm">
                <div>
                  <p className="font-label-caps text-label-caps text-on-surface">
                    {evt.type.replace('_', ' ').toUpperCase()}
                  </p>
                  {evt.transcriptSnippet && (
                    <p className="font-caption text-caption text-on-surface-variant">
                      &ldquo;{evt.transcriptSnippet}&rdquo;
                    </p>
                  )}
                </div>
                <div className="flex items-center gap-sm">
                  <span
                    className={`rounded-full px-sm py-xs font-label-caps text-label-caps ${
                      evt.value === 'yes'
                        ? 'bg-secondary-container text-on-secondary-container'
                        : 'bg-error-container text-on-error-container'
                    }`}
                  >
                    {evt.value.toUpperCase()}
                  </span>
                  <span className="font-caption text-caption text-outline">
                    {new Date(evt.at).toLocaleTimeString()}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Tool calls */}
      {session.toolCalls.length > 0 && (
        <div className="mb-md rounded-xl border border-outline-variant bg-surface-container-lowest shadow-sm overflow-hidden">
          <div className="border-b border-outline-variant px-md py-sm">
            <span className="font-label-caps text-label-caps text-on-surface-variant">TOOL CALLS</span>
          </div>
          <table className="min-w-full">
            <thead>
              <tr className="bg-surface-container-low">
                <th className="px-md py-xs text-left font-label-caps text-label-caps text-on-surface-variant">TOOL</th>
                <th className="px-md py-xs text-left font-label-caps text-label-caps text-on-surface-variant">STATUS</th>
                <th className="px-md py-xs text-left font-label-caps text-label-caps text-on-surface-variant">LATENCY</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-outline-variant">
              {session.toolCalls.map((tc, i) => (
                <tr key={i}>
                  <td className="px-md py-xs font-label-caps text-label-caps text-on-surface">{tc.tool}</td>
                  <td className="px-md py-xs">
                    <span className={`font-label-caps text-label-caps ${tc.status === 'ok' ? 'text-secondary' : 'text-error'}`}>
                      {tc.status.toUpperCase()}
                    </span>
                  </td>
                  <td className="px-md py-xs font-caption text-caption text-on-surface-variant">{tc.latencyMs} ms</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Turn log */}
      <div className="rounded-xl border border-outline-variant bg-surface-container-lowest shadow-sm overflow-hidden">
        <div className="border-b border-outline-variant px-md py-sm flex items-center justify-between">
          <span className="font-label-caps text-label-caps text-on-surface-variant">CONVERSATION</span>
          <span className="font-label-caps text-label-caps text-on-surface-variant">{session.turns.length} TURNS</span>
        </div>
        <div className="p-md">
          <TurnLog turns={session.turns} />
        </div>
      </div>
    </div>
  );
}
