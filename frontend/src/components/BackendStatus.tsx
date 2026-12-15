import { useEffect, useState } from 'react';
import type { HealthResponse } from '../types';

export type BackendStatusValue = 'loading' | 'online' | 'offline';

interface BackendStatusProps {
  status: BackendStatusValue;
  health: HealthResponse | null;
  errorMessage: string | null;
  /** Epoch ms of the last completed health poll (real data; null before first). */
  lastCheckedAt?: number | null;
  /** Real action: re-runs GET /api/v1/health in App. */
  onRetry: () => void;
}

function relativeChecked(lastCheckedAt: number, now: number): string {
  const seconds = Math.max(0, Math.floor((now - lastCheckedAt) / 1000));
  if (seconds < 5) return 'checked just now';
  if (seconds < 60) return `checked ${seconds}s ago`;
  return `checked ${Math.floor(seconds / 60)}m ago`;
}

/**
 * Live backend health indicator (§9.3). Renders honest loading / online /
 * offline states plus the capability flags the UI needs later (Gemini for
 * chat, LibreOffice for DOCX page-count verification) — never faked.
 */
export default function BackendStatus({
  status,
  health,
  errorMessage,
  lastCheckedAt = null,
  onRetry,
}: BackendStatusProps) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (lastCheckedAt === null) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [lastCheckedAt]);
  const checkedText =
    lastCheckedAt !== null ? ` · ${relativeChecked(lastCheckedAt, now)}` : '';
  if (status === 'loading') {
    return (
      <span className="inline-flex items-center gap-2 rounded-full border border-line bg-white px-3 py-1 text-sm text-muted">
        <span className="h-2 w-2 animate-pulse rounded-full bg-muted" aria-hidden="true" />
        Checking backend…
      </span>
    );
  }

  if (status === 'offline' || !health) {
    return (
      <span className="inline-flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-2 rounded-full border border-red-200 bg-red-50 px-3 py-1 text-sm text-red-800">
          <span className="h-2 w-2 rounded-full bg-red-500" aria-hidden="true" />
          Backend offline
        </span>
        <button
          type="button"
          onClick={onRetry}
          className="rounded-full border border-line bg-white px-3 py-1 text-sm font-medium text-ink transition hover:border-accent hover:text-accent"
        >
          Retry connection
        </button>
        {errorMessage ? (
          <span className="w-full text-left text-xs text-red-700 sm:w-auto">
            {errorMessage}
            {checkedText}
          </span>
        ) : null}
      </span>
    );
  }

  return (
    <span className="inline-flex flex-col items-start gap-1 text-left sm:items-end sm:text-right">
      <span className="inline-flex items-center gap-2 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-sm text-emerald-900">
        <span className="relative flex h-2.5 w-2.5" aria-hidden="true">
          <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />
          <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-ok" />
        </span>
        Backend online · v{health.version}
      </span>
      <span className="text-xs text-muted">
        Gemini {health.gemini_configured ? 'configured' : 'not configured'} · LibreOffice{' '}
        {health.libreoffice_available ? 'available' : 'not available'}
        {checkedText}
      </span>
    </span>
  );
}
