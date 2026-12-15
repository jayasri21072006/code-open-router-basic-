import { useEffect, useState } from 'react';
import { formatDateTime } from '../lib/format';
import type { FriendlyError } from '../utils/userErrors';
import type { AnalysisReport } from '../types';
import ErrorBanner from './ErrorBanner';

interface AnalysisPanelProps {
  report: AnalysisReport | null;
  loading: boolean;
  loadError: FriendlyError | null;
  running: boolean;
  runError: FriendlyError | null;
  /** Shown when the backend says a prerequisite is missing (guidance). */
  runGuidance: FriendlyError | null;
  onRun: () => void;
  onRetryLoad: () => void;
}

const COMPONENT_LABELS: Record<string, string> = {
  required_skills: 'Required skills',
  preferred_skills: 'Preferred skills',
  keywords: 'Keywords',
  experience_signal: 'Experience signal',
};

function Chip({ label, title, tone }: { label: string; title?: string; tone: string }) {
  return (
    <li title={title} className={`rounded-full border px-2.5 py-1 text-xs font-medium ${tone}`}>
      {label}
    </li>
  );
}

/** Value-banded gradient for the headline compatibility score bar. */
function scoreGradient(score: number): string {
  if (score < 40) return 'from-rose-500 to-amber-400';
  if (score < 70) return 'from-amber-500 to-amber-400';
  return 'from-emerald-500 to-emerald-400';
}

function scoreTextTone(score: number): string {
  if (score < 40) return 'text-rose-600';
  if (score < 70) return 'text-amber-600';
  return 'text-emerald-600';
}

/**
 * Analysis panel. The compatibility score is the backend's transparent
 * heuristic — always labelled an ESTIMATE, never an official ATS score,
 * and never recomputed here (count-up/bar animation are presentation
 * only; the values come straight from the API report).
 */
export default function AnalysisPanel({
  report,
  loading,
  loadError,
  running,
  runError,
  runGuidance,
  onRun,
  onRetryLoad,
}: AnalysisPanelProps) {
  const matchedRequired = report?.matched_skills.filter((m) => m.requirement === 'required') ?? [];
  const matchedPreferred =
    report?.matched_skills.filter((m) => m.requirement === 'preferred') ?? [];
  const missingRequired = report?.missing_skills.filter((m) => m.requirement === 'required') ?? [];
  const missingPreferred =
    report?.missing_skills.filter((m) => m.requirement === 'preferred') ?? [];

  // Count-up animation for the headline score (presentation only).
  const [displayScore, setDisplayScore] = useState(0);
  const [barsOn, setBarsOn] = useState(false);
  const reportId = report?.id ?? null;
  const targetScore = report?.compatibility_score ?? 0;
  useEffect(() => {
    if (!report) {
      setDisplayScore(0);
      setBarsOn(false);
      return;
    }
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      setDisplayScore(targetScore);
      setBarsOn(true);
      return;
    }
    let raf = 0;
    const startedAt = performance.now();
    const durationMs = 800;
    const tick = (now: number) => {
      const progress = Math.min(1, (now - startedAt) / durationMs);
      const eased = 1 - Math.pow(1 - progress, 3);
      setDisplayScore(targetScore * eased);
      if (progress < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    const barTimer = window.setTimeout(() => setBarsOn(true), 60);
    return () => {
      cancelAnimationFrame(raf);
      window.clearTimeout(barTimer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reportId]);

  const scorePercent = report ? Math.min(100, Math.max(0, report.compatibility_score)) : 0;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={onRun}
          disabled={running}
          className="min-h-10 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition hover:-translate-y-px hover:shadow-lift disabled:cursor-not-allowed disabled:opacity-50"
        >
          {running ? 'Running matching…' : 'Run matching'}
        </button>
        <p className="text-xs text-muted">
          Uses the current resume version and the active job description.
        </p>
      </div>

      <ErrorBanner
        message={loadError?.message ?? null}
        code={loadError?.code}
        onRetry={onRetryLoad}
        retryLabel="Retry loading report"
      />
      <ErrorBanner message={runError?.message ?? null} code={runError?.code} />
      {runGuidance ? (
        <p
          role="status"
          className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900"
        >
          {runGuidance.message}
          {runGuidance.code ? (
            <span className="ml-1.5 font-mono text-[11px] opacity-70">({runGuidance.code})</span>
          ) : null}
        </p>
      ) : null}

      {loading ? (
        <div className="space-y-3" aria-label="Loading compatibility report">
          <div className="h-9 w-40 animate-pulse rounded-lg bg-slate-200" aria-hidden="true" />
          <div className="h-2.5 w-full animate-pulse rounded-full bg-slate-200" aria-hidden="true" />
          <div className="h-4 w-2/3 animate-pulse rounded bg-slate-200" aria-hidden="true" />
          <div className="h-4 w-1/2 animate-pulse rounded bg-slate-200" aria-hidden="true" />
          <p className="text-sm text-muted">Loading the latest compatibility report…</p>
        </div>
      ) : !report ? (
        <div className="rounded-2xl border border-dashed border-line bg-paper px-4 py-5 text-center">
          <p className="text-sm font-semibold text-ink">No compatibility report yet</p>
          <p className="mx-auto mt-1 max-w-sm text-sm leading-relaxed text-muted">
            Add a resume and a job description, then run matching — the latest report will also
            load automatically when you open this workspace.
          </p>
          <button
            type="button"
            onClick={onRun}
            disabled={running}
            className="mt-3 inline-flex min-h-10 items-center rounded-xl border border-line bg-white px-3.5 py-2 text-sm font-medium text-ink shadow-sm transition hover:-translate-y-px hover:border-accent hover:text-accent hover:shadow-card disabled:opacity-50"
          >
            Analyse my resume
          </button>
        </div>
      ) : (
        <div className="space-y-4">
          <div>
            <div className="flex flex-wrap items-end gap-3">
              <p
                className={`text-4xl font-bold tracking-tight tabular-nums ${scoreTextTone(report.compatibility_score)}`}
              >
                {Math.round(displayScore)}
                <span className="text-base font-normal text-muted"> / 100</span>
              </p>
              <p className="pb-1 text-sm text-muted">
                compatibility <span className="font-semibold text-ink">estimate</span> (our heuristic
                breakdown below — not an official ATS score)
              </p>
            </div>
            <div
              className="mt-2 h-2.5 overflow-hidden rounded-full bg-slate-200"
              role="img"
              aria-label={`Compatibility estimate: ${Math.round(report.compatibility_score)} out of 100`}
            >
              <div
                className={`h-full rounded-full bg-gradient-to-r transition-[width] duration-700 ease-out ${scoreGradient(report.compatibility_score)}`}
                style={{ width: barsOn ? `${scorePercent}%` : '0%' }}
              />
            </div>
            <p className="mt-1.5 text-xs text-muted">
              Report from {formatDateTime(report.created_at)}
            </p>
          </div>

          {report.score_breakdown.length > 0 ? (
            <div className="space-y-2.5">
              <p className="text-xs font-medium text-muted">Score breakdown</p>
              {report.score_breakdown.map((entry) => {
                const pct =
                  entry.max_points > 0
                    ? Math.min(100, Math.max(0, (entry.points / entry.max_points) * 100))
                    : 0;
                return (
                  <div key={entry.component}>
                    <div className="flex items-baseline justify-between gap-3 text-sm">
                      <span className="font-medium text-ink">
                        {COMPONENT_LABELS[entry.component] ?? entry.component}
                      </span>
                      <span className="text-xs text-muted tabular-nums">
                        {entry.points} / {entry.max_points} pts
                      </span>
                    </div>
                    <div
                      className="mt-1 h-2 overflow-hidden rounded-full bg-slate-200"
                      role="img"
                      aria-label={`${COMPONENT_LABELS[entry.component] ?? entry.component}: ${entry.points} of ${entry.max_points} points`}
                    >
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-indigo-500 to-violet-500 transition-[width] duration-700 ease-out"
                        style={{ width: barsOn ? `${pct}%` : '0%' }}
                      />
                    </div>
                    {entry.explanation ? (
                      <p className="mt-0.5 text-xs text-muted">{entry.explanation}</p>
                    ) : null}
                  </div>
                );
              })}
            </div>
          ) : null}

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <p className="mb-1.5 text-xs font-medium text-muted">
                Matched — required ({matchedRequired.length})
              </p>
              {matchedRequired.length > 0 ? (
                <ul className="flex flex-wrap gap-1.5">
                  {matchedRequired.map((m) => (
                    <Chip
                      key={m.skill}
                      label={`${m.skill} · ${m.evidence.length} evidence`}
                      title={m.evidence.length > 0 ? m.evidence.join(' | ') : m.skill}
                      tone="border-emerald-200 bg-emerald-50 text-emerald-900"
                    />
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-muted">None matched yet.</p>
              )}
            </div>
            <div>
              <p className="mb-1.5 text-xs font-medium text-muted">
                Matched — preferred ({matchedPreferred.length})
              </p>
              {matchedPreferred.length > 0 ? (
                <ul className="flex flex-wrap gap-1.5">
                  {matchedPreferred.map((m) => (
                    <Chip
                      key={m.skill}
                      label={`${m.skill} · ${m.evidence.length} evidence`}
                      title={m.evidence.length > 0 ? m.evidence.join(' | ') : m.skill}
                      tone="border-sky-200 bg-sky-50 text-sky-900"
                    />
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-muted">None matched yet.</p>
              )}
            </div>
            <div>
              <p className="mb-1.5 text-xs font-medium text-muted">
                Missing — required ({missingRequired.length})
              </p>
              {missingRequired.length > 0 ? (
                <ul className="flex flex-wrap gap-1.5">
                  {missingRequired.map((m) => (
                    <Chip
                      key={m.skill}
                      label={m.skill}
                      title="In the job description but not evidenced in your resume — a discussion point only; it will not be invented into your resume."
                      tone="border-rose-200 bg-rose-50 text-rose-900"
                    />
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-muted">No required gaps detected.</p>
              )}
            </div>
            <div>
              <p className="mb-1.5 text-xs font-medium text-muted">
                Missing — preferred ({missingPreferred.length})
              </p>
              {missingPreferred.length > 0 ? (
                <ul className="flex flex-wrap gap-1.5">
                  {missingPreferred.map((m) => (
                    <Chip
                      key={m.skill}
                      label={m.skill}
                      title="In the job description but not evidenced in your resume — a discussion point only; it will not be invented into your resume."
                      tone="border-amber-200 bg-amber-50 text-amber-900"
                    />
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-muted">No preferred gaps detected.</p>
              )}
            </div>
          </div>

          {report.relevant_projects.length > 0 ? (
            <div>
              <p className="mb-1 text-xs font-medium text-muted">Relevant projects</p>
              <ul className="list-disc space-y-0.5 pl-5 text-sm text-muted">
                {report.relevant_projects.map((project, index) => (
                  <li key={index}>{project}</li>
                ))}
              </ul>
            </div>
          ) : null}

          {report.relevant_experience.length > 0 ? (
            <div>
              <p className="mb-1 text-xs font-medium text-muted">Relevant experience</p>
              <ul className="list-disc space-y-0.5 pl-5 text-sm text-muted">
                {report.relevant_experience.map((item, index) => (
                  <li key={index}>{item}</li>
                ))}
              </ul>
            </div>
          ) : null}

          {report.suggestions.length > 0 ? (
            <div>
              <p className="mb-1 text-xs font-medium text-muted">Suggestions</p>
              <ul className="space-y-2">
                {report.suggestions.map((suggestion, index) => (
                  <li key={index} className="rounded-xl bg-paper px-3 py-2 text-sm text-muted">
                    <span className="font-medium text-ink">{suggestion.category}: </span>
                    {suggestion.message}
                    {suggestion.related_skills.length > 0 ? (
                      <span className="text-xs"> ({suggestion.related_skills.join(', ')})</span>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}
