interface ErrorBannerProps {
  message: string | null;
  /** Technical error code, rendered small/subtle next to the friendly message. */
  code?: string | null;
  onRetry?: () => void;
  retryLabel?: string;
}

/** In-panel error surface: friendly message (+ subtle code), optional real retry. */
export default function ErrorBanner({
  message,
  code = null,
  onRetry,
  retryLabel = 'Retry',
}: ErrorBannerProps) {
  if (!message) return null;
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800"
    >
      <p className="min-w-0">
        {message}
        {code ? <span className="ml-1.5 font-mono text-[11px] opacity-70">({code})</span> : null}
      </p>
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          className="shrink-0 rounded-lg border border-rose-200 bg-white px-3 py-1.5 text-sm font-medium text-rose-800 transition hover:border-rose-400"
        >
          {retryLabel}
        </button>
      ) : null}
    </div>
  );
}
