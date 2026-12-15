import type { ReactNode } from 'react';

interface PanelProps {
  title: string;
  description?: string;
  /** Optional gradient icon chip rendered before the title (decorative). */
  icon?: ReactNode;
  /** Entrance stagger delay in ms (see .panel-enter in index.css). */
  delayMs?: number;
  children: ReactNode;
}

/** Compact workspace card: white, slate border, soft shadow, entrance animation. */
export default function Panel({ title, description, icon, delayMs = 0, children }: PanelProps) {
  return (
    <section
      className="panel-enter rounded-2xl border border-line bg-white p-4 shadow-card sm:p-5"
      style={delayMs ? { animationDelay: `${delayMs}ms` } : undefined}
    >
      <div className="flex items-start gap-3">
        {icon ? <span className="mt-0.5 shrink-0">{icon}</span> : null}
        <div className="min-w-0">
          <h2 className="text-base font-semibold tracking-tight text-ink">{title}</h2>
          {description ? (
            <p className="mt-1 text-sm leading-relaxed text-muted">{description}</p>
          ) : null}
        </div>
      </div>
      <div className="mt-4">{children}</div>
    </section>
  );
}

/** Small gradient icon chip used in panel headers (decorative). */
export function IconChip({ className = '', children }: { className?: string; children: ReactNode }) {
  return (
    <span
      aria-hidden="true"
      className={`inline-flex h-8 w-8 items-center justify-center rounded-lg text-white shadow-sm ${className}`}
    >
      {children}
    </span>
  );
}
