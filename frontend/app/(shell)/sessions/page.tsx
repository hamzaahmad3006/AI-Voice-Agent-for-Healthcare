'use client';

import Link from 'next/link';
import { useMemo, useState } from 'react';

import StateBadge from '@/components/StateBadge';
import { useSessions } from '@/hooks/useSessions';

const OUTCOME_COLOR: Record<string, string> = {
  booked:      'text-secondary',
  no_booking:  'text-on-surface-variant',
  transferred: 'text-tertiary',
  error:       'text-error',
};

type FilterValue = 'all' | 'active' | 'booked' | 'transferred' | 'no_booking' | 'error';

const FILTERS: Array<{ value: FilterValue; label: string }> = [
  { value: 'all',         label: 'ALL'         },
  { value: 'active',      label: 'ACTIVE'      },
  { value: 'booked',      label: 'BOOKED'      },
  { value: 'transferred', label: 'TRANSFERRED' },
  { value: 'no_booking',  label: 'NO BOOKING'  },
  { value: 'error',       label: 'ERROR'       },
];

export default function SessionsPage(): JSX.Element {
  const { sessions, loading, error, refresh } = useSessions();
  const [filter, setFilter] = useState<FilterValue>('all');
  const [query, setQuery] = useState('');

  const filteredSessions = useMemo(() => {
    const q = query.trim().toLowerCase();
    return sessions.filter((s) => {
      if (filter === 'active' && s.outcome !== null) return false;
      if (filter !== 'all' && filter !== 'active' && s.outcome !== filter) return false;
      if (!q) return true;
      return (
        s.sessionId.toLowerCase().includes(q) ||
        (s.patientId?.toLowerCase().includes(q) ?? false) ||
        s.finalState.toLowerCase().includes(q)
      );
    });
  }, [sessions, filter, query]);

  return (
    <div>
      <div className="mb-md flex flex-wrap items-center justify-between gap-sm">
        <div>
          <h2 className="font-headline-md text-headline-md text-on-surface">Sessions</h2>
          <p className="font-body-md text-body-md text-on-surface-variant mt-xs">
            Live Redis sessions and persisted audit history.
          </p>
        </div>
        <button
          type="button"
          onClick={refresh}
          className="flex items-center gap-xs rounded-lg border border-outline-variant bg-surface-container-lowest px-sm py-xs font-label-caps text-label-caps text-on-surface-variant shadow-sm hover:bg-surface-container-low transition-colors"
        >
          <span className="material-symbols-outlined text-[16px]">refresh</span>
          REFRESH
        </button>
      </div>

      {/* Search & outcome filter bar */}
      <div className="mb-md flex flex-col md:flex-row gap-sm md:items-center justify-between">
        <div className="flex flex-wrap gap-xs">
          {FILTERS.map((f) => (
            <button
              key={f.value}
              type="button"
              onClick={() => setFilter(f.value)}
              className={`rounded-full px-sm py-xs font-label-caps text-label-caps transition-colors ${
                filter === f.value
                  ? 'bg-primary text-on-primary'
                  : 'border border-outline-variant bg-surface-container-lowest text-on-surface-variant hover:bg-surface-container-low'
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>

        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search session ID, patient ID, or state…"
          className="w-full md:w-72 rounded-lg border border-outline-variant bg-surface-container-lowest px-sm py-xs font-body-md text-on-surface placeholder:text-outline focus:border-primary focus:outline-none"
        />
      </div>

      {error !== null && (
        <div className="mb-md rounded-lg bg-error-container px-md py-sm">
          <p className="font-caption text-caption text-on-error-container">{error}</p>
        </div>
      )}

      {loading && (
        <div className="flex justify-center py-xl">
          <p className="font-body-md text-body-md text-on-surface-variant">Loading…</p>
        </div>
      )}

      {!loading && filteredSessions.length === 0 && error === null && (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-outline-variant bg-surface-container-lowest py-xl text-center">
          <span className="material-symbols-outlined text-[48px] text-outline mb-sm">inbox</span>
          <p className="font-body-md text-body-md text-on-surface-variant">
            {sessions.length === 0 ? 'No sessions recorded yet' : 'No matching sessions'}
          </p>
        </div>
      )}

      {filteredSessions.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-outline-variant bg-surface-container-lowest shadow-sm">
          <table className="min-w-full">
            <thead>
              <tr className="border-b border-outline-variant bg-surface-container-low">
                <th className="px-md py-sm text-left font-label-caps text-label-caps text-on-surface-variant">SESSION</th>
                <th className="px-md py-sm text-left font-label-caps text-label-caps text-on-surface-variant">STATE</th>
                <th className="px-md py-sm text-left font-label-caps text-label-caps text-on-surface-variant">OUTCOME</th>
                <th className="px-md py-sm text-left font-label-caps text-label-caps text-on-surface-variant">STARTED</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-outline-variant">
              {filteredSessions.map((s) => (
                <tr key={s.sessionId} className="hover:bg-surface-container-low transition-colors">
                  <td className="px-md py-sm">
                    <Link
                      href={`/sessions/${s.sessionId}`}
                      className="font-label-caps text-label-caps text-primary hover:underline"
                    >
                      {s.sessionId.slice(0, 8).toUpperCase()}
                    </Link>
                  </td>
                  <td className="px-md py-sm">
                    <StateBadge state={s.finalState} />
                  </td>
                  <td className="px-md py-sm">
                    <span
                      className={`font-caption text-caption ${
                        s.outcome !== null
                          ? (OUTCOME_COLOR[s.outcome] ?? 'text-on-surface-variant')
                          : 'text-outline'
                      }`}
                    >
                      {s.outcome ?? 'in progress'}
                    </span>
                  </td>
                  <td className="px-md py-sm font-caption text-caption text-on-surface-variant">
                    {new Date(s.startedAt).toLocaleTimeString()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
