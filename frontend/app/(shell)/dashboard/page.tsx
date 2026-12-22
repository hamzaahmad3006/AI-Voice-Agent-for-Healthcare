'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';

import StateBadge from '@/components/StateBadge';
import { useLiveCall } from '@/hooks/useLiveCall';
import { useSessions } from '@/hooks/useSessions';
import { fetchAnalyticsSummary } from '@/services/analyticsService';
import type { AnalyticsSummary } from '@/types/analytics';

function MetricCard({
  icon,
  label,
  value,
  sub,
  accent = false,
}: {
  icon: string;
  label: string;
  value: number | string;
  sub?: string;
  accent?: boolean;
}): JSX.Element {
  return (
    <div className="rounded-xl border border-outline-variant bg-surface-container-lowest p-md shadow-sm">
      <div className="flex items-center gap-sm mb-xs">
        <span
          className={`material-symbols-outlined text-[20px] ${
            accent ? 'text-primary' : 'text-secondary'
          }`}
        >
          {icon}
        </span>
        <p className="font-label-caps text-label-caps text-on-surface-variant">{label}</p>
      </div>
      <p
        className={`font-headline-md text-headline-md ${
          accent ? 'text-primary' : 'text-on-surface'
        }`}
      >
        {value}
      </p>
      {sub !== undefined && (
        <p className="font-caption text-caption text-outline mt-xs">{sub}</p>
      )}
    </div>
  );
}

export default function DashboardPage(): JSX.Element {
  const { activeCalls, totalToday, bookedToday, handoffsToday, loading, error } = useLiveCall();
  const { sessions } = useSessions();
  const [analytics, setAnalytics] = useState<AnalyticsSummary | null>(null);

  useEffect(() => {
    let active = true;
    const load = (): void => {
      fetchAnalyticsSummary()
        .then((data) => {
          if (active) setAnalytics(data);
        })
        .catch(() => {
          // Non-blocking — live session cards still render
        });
    };
    load();
    const id = setInterval(load, 10_000);
    return (): void => {
      active = false;
      clearInterval(id);
    };
  }, []);

  const stateEntries = analytics
    ? Object.entries(analytics.stateDistribution).sort((a, b) => b[1] - a[1])
    : [];
  const maxStateCount = stateEntries.reduce((max, [, count]) => Math.max(max, count), 1);

  return (
    <div className="space-y-md">
      {/* Page header */}
      <div className="flex flex-wrap items-center justify-between gap-sm">
        <div>
          <h2 className="font-headline-md text-headline-md text-on-surface">Overview</h2>
          <p className="font-body-md text-body-md text-on-surface-variant mt-xs">
            Real-time call activity, booking funnel conversion, and turn latency SLA.
          </p>
        </div>
        <Link
          href="/call"
          className="inline-flex items-center gap-xs rounded-lg bg-primary px-md py-xs font-label-caps text-label-caps text-on-primary shadow-sm hover:opacity-90 transition-opacity"
        >
          <span className="material-symbols-outlined text-[18px]">mic</span>
          NEW CALL
        </Link>
      </div>

      {/* Primary KPI Metrics */}
      <div className="grid grid-cols-2 gap-md lg:grid-cols-4">
        <MetricCard
          icon="phone_in_talk"
          label="ACTIVE CALLS"
          value={loading ? '—' : activeCalls.length}
          accent
        />
        <MetricCard
          icon="list_alt"
          label="TOTAL SESSIONS"
          value={loading ? '—' : totalToday}
          sub={
            analytics
              ? `${analytics.consentGrantRate}% consent grant rate`
              : undefined
          }
        />
        <MetricCard
          icon="event_available"
          label="BOOKINGS"
          value={loading ? '—' : bookedToday}
          sub={
            analytics
              ? `${analytics.bookingConversionRate}% conversion rate`
              : undefined
          }
        />
        <MetricCard
          icon="speed"
          label="MEDIAN LATENCY"
          value={analytics ? `${analytics.p50TurnLatencyMs} ms` : '—'}
          sub={
            analytics
              ? `P95: ${analytics.p95TurnLatencyMs} ms · Handoffs: ${handoffsToday}`
              : `Handoffs: ${handoffsToday}`
          }
        />
      </div>

      {/* Funnel & Tool Performance */}
      <div className="grid grid-cols-1 gap-md lg:grid-cols-2">
        {/* State distribution funnel */}
        <div className="rounded-xl border border-outline-variant bg-surface-container-lowest shadow-sm overflow-hidden">
          <div className="flex items-center justify-between px-md py-sm border-b border-outline-variant">
            <span className="font-label-caps text-label-caps text-on-surface-variant">
              FSM STATE DISTRIBUTION
            </span>
            <span className="font-caption text-caption text-outline">
              {analytics?.totalSessions ?? 0} total
            </span>
          </div>
          <div className="p-md space-y-sm">
            {stateEntries.length === 0 ? (
              <p className="font-body-md text-body-md text-on-surface-variant text-center py-md">
                No session funnel data yet. Start a call to populate metrics.
              </p>
            ) : (
              stateEntries.map(([stateName, count]) => {
                const widthPct = Math.max(8, Math.round((count / maxStateCount) * 100));
                return (
                  <div key={stateName} className="space-y-xs">
                    <div className="flex justify-between font-caption text-caption">
                      <span className="text-on-surface font-medium">{stateName}</span>
                      <span className="text-on-surface-variant">{count}</span>
                    </div>
                    <div className="h-2 w-full rounded-full bg-surface-container-high overflow-hidden">
                      <div
                        className="h-full rounded-full bg-primary transition-all duration-300"
                        style={{ width: `${widthPct}%` }}
                      />
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Tool Performance */}
        <div className="rounded-xl border border-outline-variant bg-surface-container-lowest shadow-sm overflow-hidden">
          <div className="flex items-center justify-between px-md py-sm border-b border-outline-variant">
            <span className="font-label-caps text-label-caps text-on-surface-variant">
              DOMAIN TOOL PERFORMANCE
            </span>
            <span className="font-caption text-caption text-secondary">SLA &lt; 2000 ms</span>
          </div>
          {!analytics || analytics.toolMetrics.length === 0 ? (
            <div className="p-md text-center py-lg">
              <p className="font-body-md text-body-md text-on-surface-variant">
                No tool executions recorded yet.
              </p>
            </div>
          ) : (
            <table className="min-w-full">
              <thead>
                <tr className="bg-surface-container-low border-b border-outline-variant">
                  <th className="px-md py-xs text-left font-label-caps text-label-caps text-on-surface-variant">
                    TOOL
                  </th>
                  <th className="px-md py-xs text-left font-label-caps text-label-caps text-on-surface-variant">
                    CALLS
                  </th>
                  <th className="px-md py-xs text-left font-label-caps text-label-caps text-on-surface-variant">
                    SUCCESS
                  </th>
                  <th className="px-md py-xs text-left font-label-caps text-label-caps text-on-surface-variant">
                    AVG MS
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-outline-variant">
                {analytics.toolMetrics.map((tm) => (
                  <tr key={tm.tool}>
                    <td className="px-md py-xs font-caption text-caption text-on-surface font-medium">
                      {tm.tool}
                    </td>
                    <td className="px-md py-xs font-caption text-caption text-on-surface-variant">
                      {tm.totalCalls}
                    </td>
                    <td className="px-md py-xs">
                      <span
                        className={`font-label-caps text-label-caps ${
                          tm.successRate >= 95 ? 'text-secondary' : 'text-tertiary'
                        }`}
                      >
                        {tm.successRate}%
                      </span>
                    </td>
                    <td className="px-md py-xs font-caption text-caption text-on-surface-variant">
                      {tm.avgLatencyMs} ms
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {/* Active calls */}
      <div className="rounded-xl border border-outline-variant bg-surface-container-lowest shadow-sm overflow-hidden">
        <div className="flex items-center justify-between px-md py-sm border-b border-outline-variant">
          <span className="font-label-caps text-label-caps text-on-surface-variant">
            ACTIVE CALLS
          </span>
          {activeCalls.length > 0 && (
            <span className="rounded-full bg-primary px-sm py-xs font-label-caps text-label-caps text-on-primary">
              {activeCalls.length} live
            </span>
          )}
        </div>

        {error !== null && (
          <div className="m-md rounded-lg bg-error-container p-sm">
            <p className="font-caption text-caption text-on-error-container">{error}</p>
          </div>
        )}

        {!loading && error === null && activeCalls.length === 0 && (
          <div className="flex flex-col items-center justify-center py-lg text-center">
            <span className="material-symbols-outlined text-[40px] text-outline mb-xs">
              phone_disabled
            </span>
            <p className="font-body-md text-body-md text-on-surface-variant">No active calls</p>
            <p className="font-caption text-caption text-outline">
              Live calls appear here automatically as callers connect.
            </p>
          </div>
        )}

        {activeCalls.length > 0 && (
          <div className="divide-y divide-outline-variant">
            {activeCalls.map((s) => (
              <Link
                key={s.sessionId}
                href={`/sessions/${s.sessionId}`}
                className="flex items-center justify-between px-md py-sm hover:bg-surface-container-low transition-colors"
              >
                <div className="flex items-center gap-sm">
                  <span className="relative flex h-2 w-2">
                    <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-secondary opacity-75" />
                    <span className="relative inline-flex h-2 w-2 rounded-full bg-secondary" />
                  </span>
                  <p className="font-label-caps text-label-caps text-on-surface">
                    {s.sessionId.slice(0, 8).toUpperCase()}
                  </p>
                </div>
                <StateBadge state={s.finalState} />
              </Link>
            ))}
          </div>
        )}
      </div>

      {/* Recent sessions */}
      {sessions.length > 0 && (
        <div className="rounded-xl border border-outline-variant bg-surface-container-lowest shadow-sm overflow-hidden">
          <div className="flex items-center justify-between px-md py-sm border-b border-outline-variant">
            <span className="font-label-caps text-label-caps text-on-surface-variant">
              RECENT CALLS
            </span>
            <Link
              href="/sessions"
              className="font-label-caps text-label-caps text-primary hover:underline"
            >
              VIEW ALL →
            </Link>
          </div>
          <div className="divide-y divide-outline-variant">
            {sessions.slice(0, 5).map((s) => (
              <Link
                key={s.sessionId}
                href={`/sessions/${s.sessionId}`}
                className="flex items-center justify-between px-md py-sm hover:bg-surface-container-low transition-colors"
              >
                <div className="flex items-center gap-sm">
                  <span className="font-label-caps text-label-caps text-primary">
                    {s.sessionId.slice(0, 8).toUpperCase()}
                  </span>
                  <span className="font-caption text-caption text-outline">
                    {new Date(s.startedAt).toLocaleTimeString()}
                  </span>
                </div>
                <div className="flex items-center gap-sm">
                  {s.outcome !== null && (
                    <span className="font-caption text-caption text-on-surface-variant">
                      {s.outcome}
                    </span>
                  )}
                  <StateBadge state={s.finalState} />
                </div>
              </Link>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
