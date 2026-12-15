import type { Warning } from '../types';

/** Backend warnings shown verbatim (code + message) — §9.4/§9.6 honesty rule. */
export default function WarningsList({ warnings }: { warnings: Warning[] }) {
  if (warnings.length === 0) return null;
  return (
    <ul className="space-y-2" aria-label="Document warnings">
      {warnings.map((warning, index) => (
        <li
          key={`${warning.code}-${index}`}
          className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900"
        >
          <span className="font-mono text-xs font-semibold">{warning.code}</span>{' '}
          <span>{warning.message}</span>
        </li>
      ))}
    </ul>
  );
}
