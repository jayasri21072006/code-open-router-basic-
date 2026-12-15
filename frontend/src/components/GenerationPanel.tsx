import { useEffect, useState } from 'react';
import { api } from '../services/api';
import { formatBytes, formatDateTime } from '../lib/format';
import { friendlyError } from '../utils/userErrors';
import type { FriendlyError } from '../utils/userErrors';
import type { GeneratedFile, GenerationOutcome } from '../types';
import ErrorBanner from './ErrorBanner';
import WarningsList from './WarningsList';

interface GenerationPanelProps {
  projectId: string;
  hasResume: boolean;
  /** True briefly after a chat generate_request intent (scroll/highlight). */
  highlighted: boolean;
  /** Fired once per successful generation outcome (drives the toast). */
  onSucceeded?: (outcome: GenerationOutcome) => void;
}

function validationLabel(status: string): string {
  if (status === 'passed') return 'One-page verified';
  if (status === 'unverified') return 'Page count unverified';
  if (status === 'failed') return 'Validation failed';
  return status;
}

function validationTone(status: string): string {
  if (status === 'passed') return 'border-emerald-200 bg-emerald-50 text-emerald-900';
  if (status === 'unverified') return 'border-amber-200 bg-amber-50 text-amber-900';
  return 'border-red-200 bg-red-50 text-red-900';
}

/**
 * Generation panel (§9.6): render + validate the one-page PDF/DOCX pair.
 * Outcomes are data, not HTTP errors — `needs_input` shows an explanation
 * card with the exact user action the backend requires. Preview is a
 * native iframe over the PDF preview URL: the SAME validated artifact
 * that the download buttons serve (tokens live ~15 minutes).
 */
export default function GenerationPanel({
  projectId,
  hasResume,
  highlighted,
  onSucceeded,
}: GenerationPanelProps) {
  const [outcome, setOutcome] = useState<GenerationOutcome | null>(null);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [, setFiles] = useState<GeneratedFile[]>([]);
  const [, setFilesLoading] = useState(true);
  const [, setFilesError] = useState<FriendlyError | null>(null);
  const [filesNonce, setFilesNonce] = useState(0);

  async function loadFiles(): Promise<void> {
    const page = await api.listGeneratedFiles(projectId, { limit: 50, offset: 0 });
    setFiles(page.items);
  }

  useEffect(() => {
    let cancelled = false;
    setFilesLoading(true);
    setFilesError(null);
    loadFiles()
      .catch((cause: unknown) => {
        if (!cancelled) setFilesError(friendlyError(cause, 'Could not list generated files.'));
      })
      .finally(() => {
        if (!cancelled) setFilesLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, filesNonce]);

  async function runGeneration(allowUnverified: boolean): Promise<void> {
    if (generating) return;
    setGenerating(true);
    setError(null);
    try {
      const result = await api.generateResume(projectId, {
        allow_unverified: allowUnverified,
      });
      setOutcome(result);
      setFilesNonce((n) => n + 1);
      if (result.status === 'succeeded') onSucceeded?.(result);
    } catch (cause) {
      setError(friendlyError(cause, 'Generation failed.'));
    } finally {
      setGenerating(false);
    }
  }

  const pdfFile = outcome?.files.find((f) => f.format === 'pdf') ?? null;
  const docxFile = outcome?.files.find((f) => f.format === 'docx') ?? null;
  const pdfPreviewUrl = pdfFile ? api.previewUrlFor(pdfFile) : null;
  const lastWasUnverifiedSuccess =
    outcome?.status === 'succeeded' && outcome.validation_status === 'unverified';

  return (
    <div
      className={`space-y-4 rounded-xl transition ${
        highlighted ? 'ring-2 ring-accent ring-offset-2 ring-offset-white' : ''
      }`}
    >
      <ErrorBanner message={error?.message ?? null} code={error?.code} />
      {!hasResume ? (
        <p className="text-sm leading-relaxed text-muted">
          Upload a resume first — generation renders the current resume version and returns 409
          RESUME_REQUIRED otherwise.
        </p>
      ) : null}

      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          disabled={!hasResume || generating}
          onClick={() => void runGeneration(lastWasUnverifiedSuccess)}
          className="inline-flex min-h-10 items-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition hover:-translate-y-px hover:shadow-lift disabled:cursor-not-allowed disabled:opacity-50"
        >
          {generating ? (
            <span
              aria-hidden="true"
              className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white"
            />
          ) : null}
          {generating
            ? 'Generating…'
            : outcome
              ? 'Regenerate final resume'
              : 'Generate final resume'}
        </button>
        <p className="text-xs text-muted">
          Renders PDF + DOCX from the same version, then validates exactly one page. Download
          links expire after ~15 minutes — regenerate to mint fresh ones.
        </p>
      </div>
      {generating ? (
        <div
          className="h-1 overflow-hidden rounded-full bg-line"
          role="progressbar"
          aria-label="Generation in progress"
        >
          <div className="shimmer h-full w-1/3 rounded-full bg-gradient-to-r from-indigo-500 to-violet-500" />
        </div>
      ) : null}

      {outcome ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`rounded-full border px-3 py-1 text-xs font-semibold ${validationTone(outcome.validation_status)}`}
            >
              {outcome.status === 'succeeded'
                ? validationLabel(outcome.validation_status)
                : 'Needs your input before download'}
            </span>
            <span className="text-xs text-muted">{formatDateTime(outcome.created_at)}</span>
          </div>

          <WarningsList warnings={outcome.warnings} />

          {outcome.status === 'needs_input' &&
          outcome.required_user_action === 'accept_unverified' ? (
            <div className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-3 text-sm leading-relaxed text-amber-900">
              <p className="font-medium">The DOCX page count could not be verified</p>
              <p className="mt-1">
                LibreOffice is not available on the server, so the DOCX one-page check cannot be
                measured (the PDF is rendered with the fallback renderer — see any warnings
                above). Nothing has been silently claimed as validated: downloads stay locked
                until you explicitly accept the unverified page count.
              </p>
              <button
                type="button"
                disabled={generating}
                onClick={() => void runGeneration(true)}
                className="mt-3 rounded-xl bg-amber-700 px-4 py-2 text-sm font-medium text-white transition hover:bg-amber-800 disabled:cursor-not-allowed disabled:opacity-50"
              >
                Generate anyway — page count unverified
              </button>
            </div>
          ) : null}

          {outcome.status === 'needs_input' &&
          outcome.required_user_action === 'shorten_content' ? (
            <div className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-3 text-sm leading-relaxed text-amber-900">
              <p className="font-medium">The resume overflows one page</p>
              {outcome.overflow ? (
                <p className="mt-1">{outcome.overflow.message}</p>
              ) : null}
              {outcome.overflow && outcome.overflow.longest_sections.length > 0 ? (
                <ul className="mt-2 list-disc space-y-0.5 pl-5">
                  {outcome.overflow.longest_sections.map((section, index) => (
                    <li key={index}>
                      {section.heading ?? section.section_type ?? 'Section'} —{' '}
                      {section.word_count} words
                    </li>
                  ))}
                </ul>
              ) : null}
              <p className="mt-2">
                Nothing was deleted or shrunk below readability. Ask the AI chat above to shorten
                a section (e.g. “Shorten my experience bullets”), apply the proposal, then
                regenerate.
              </p>
            </div>
          ) : null}

          {outcome.status === 'succeeded' ? (
            <div className="space-y-3">
              {pdfPreviewUrl ? (
                <div>
                  <p className="mb-1.5 text-xs font-medium text-muted">
                    Preview — the exact validated PDF that downloads
                  </p>
                  <iframe
                    title="Generated resume PDF preview"
                    src={pdfPreviewUrl}
                    className="h-[50vh] w-full rounded-xl border border-line bg-white lg:h-[70vh]"
                  />
                </div>
              ) : (
                <p className="text-sm text-muted">
                  No preview URL was issued (link may have expired) — regenerate to mint a fresh
                  preview and download links.
                </p>
              )}
              <div className="flex flex-wrap items-center gap-2">
                {pdfFile && api.downloadUrlFor(pdfFile) ? (
                  <a
                    href={api.downloadUrlFor(pdfFile) ?? undefined}
                    className="inline-flex min-h-10 items-center rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition hover:-translate-y-px hover:shadow-lift"
                  >
                    Download PDF
                  </a>
                ) : (
                  <button
                    type="button"
                    disabled
                    className="rounded-xl bg-accent px-4 py-2 text-sm font-medium text-white opacity-50"
                  >
                    Download PDF unavailable
                  </button>
                )}
                {docxFile && api.downloadUrlFor(docxFile) ? (
                  <a
                    href={api.downloadUrlFor(docxFile) ?? undefined}
                    className="rounded-xl border border-line bg-white px-4 py-2 text-sm font-medium text-ink transition hover:border-accent hover:text-accent"
                  >
                    Download DOCX
                  </a>
                ) : (
                  <button
                    type="button"
                    disabled
                    className="rounded-xl border border-line bg-white px-4 py-2 text-sm font-medium text-ink opacity-50"
                  >
                    Download DOCX unavailable
                  </button>
                )}
                {pdfFile?.expires_at || docxFile?.expires_at ? (
                  <span className="text-xs text-muted">
                    Links expire{' '}
                    {formatDateTime(pdfFile?.expires_at ?? docxFile?.expires_at ?? '')}.
                  </span>
                ) : null}
              </div>
              <ul className="space-y-1 text-xs text-muted">
                {outcome.files.map((file) => (
                  <li key={file.id}>
                    <span className="font-medium uppercase text-ink">{file.format}</span> ·{' '}
                    {formatBytes(file.size_bytes)} ·{' '}
                    {file.page_count !== null ? `${file.page_count} page(s)` : 'page count unverified'}{' '}
                    · {validationLabel(file.validation_status)}
                  </li>
                ))}
              </ul>
            </div>
          ) : outcome.files.length > 0 ? (
            <ul className="space-y-1 text-xs text-muted">
              {outcome.files.map((file) => (
                <li key={file.id}>
                  <span className="font-medium uppercase text-ink">{file.format}</span> ·{' '}
                  {formatBytes(file.size_bytes)} ·{' '}
                  {file.page_count !== null ? `${file.page_count} page(s)` : 'page count unverified'}{' '}
                  · {validationLabel(file.validation_status)} · downloads locked pending above
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : (
        <p className="text-sm text-muted">
          No generation attempt yet in this session. Generate to render and validate the final
          one-page PDF + DOCX.
        </p>
      )}
    </div>
  );
}
