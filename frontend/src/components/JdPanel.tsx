import { useState } from 'react';
import type { FormEvent } from 'react';
import { api } from '../services/api';
import { friendlyError } from '../utils/userErrors';
import type { FriendlyError } from '../utils/userErrors';
import type { ParsedJD } from '../types';
import ErrorBanner from './ErrorBanner';
import UploadDropzone from './UploadDropzone';
import WarningsList from './WarningsList';

interface JdPanelProps {
  projectId: string;
  jd: ParsedJD | null;
  /** True while GET …/jd (workspace load) is in flight. */
  loading: boolean;
  /** Non-404 load failure (404 JD_NOT_FOUND is the null empty state). */
  loadError: FriendlyError | null;
  onRetryLoad: () => void;
  onSaved: (jd: ParsedJD) => void;
}

function ChipGroup({ title, items, tone }: { title: string; items: string[]; tone: string }) {
  if (items.length === 0) return null;
  return (
    <div>
      <p className="mb-1 text-[11px] font-medium tracking-wide text-muted">{title}</p>
      <ul className="flex flex-wrap gap-1.5">
        {items.map((item) => (
          <li
            key={item}
            className={`rounded-full border px-2.5 py-1 text-xs font-medium ${tone}`}
          >
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** JD panel: paste text or upload a file; shows the backend-parsed JD. */
export default function JdPanel({
  projectId,
  jd,
  loading,
  loadError,
  onRetryLoad,
  onSaved,
}: JdPanelProps) {
  const [text, setText] = useState('');
  const [savingText, setSavingText] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<FriendlyError | null>(null);

  async function handleSaveText(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    const rawText = text.trim();
    if (!rawText || savingText) return;
    setSavingText(true);
    setError(null);
    try {
      const response = await api.submitJdText(projectId, { raw_text: rawText });
      onSaved(response.jd);
      setText('');
    } catch (cause) {
      setError(friendlyError(cause, 'Could not save the job description.'));
    } finally {
      setSavingText(false);
    }
  }

  async function handleFile(file: File): Promise<void> {
    if (uploading) return;
    setUploading(true);
    setError(null);
    try {
      const response = await api.uploadJdFile(projectId, file);
      onSaved(response.jd);
    } catch (cause) {
      setError(friendlyError(cause, 'Could not upload the job description.'));
    } finally {
      setUploading(false);
    }
  }

  return (
    <div className="space-y-4">
      <ErrorBanner message={error?.message ?? null} code={error?.code} />
      <ErrorBanner
        message={loadError?.message ?? null}
        code={loadError?.code}
        onRetry={onRetryLoad}
        retryLabel="Retry loading saved JD"
      />

      <form onSubmit={handleSaveText} className="space-y-2">
        <label htmlFor="jd-text" className="block text-sm font-medium text-ink">
          Paste a job description
        </label>
        <textarea
          id="jd-text"
          rows={6}
          value={text}
          onChange={(event) => setText(event.target.value)}
          disabled={savingText}
          placeholder="Paste the full job description text here…"
          className="w-full rounded-xl border border-line bg-paper px-3 py-2 text-sm text-ink placeholder:text-muted disabled:cursor-not-allowed disabled:opacity-60"
        />
        <button
          type="submit"
          disabled={savingText || text.trim().length === 0}
          className="min-h-10 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition hover:-translate-y-px hover:shadow-lift disabled:cursor-not-allowed disabled:opacity-50"
        >
          {savingText ? 'Saving…' : 'Save job description'}
        </button>
      </form>

      <UploadDropzone
        label="…or upload a job description file (TXT, PDF, DOCX)"
        accept=".txt,.pdf,.docx"
        busy={uploading}
        onFile={handleFile}
      />

      {loading ? (
        <div className="space-y-2" aria-label="Loading saved job description">
          <div className="h-4 w-1/2 animate-pulse rounded bg-slate-200" aria-hidden="true" />
          <div className="h-4 w-2/3 animate-pulse rounded bg-slate-200" aria-hidden="true" />
          <div className="h-4 w-1/3 animate-pulse rounded bg-slate-200" aria-hidden="true" />
          <p className="text-sm text-muted">Loading the saved job description…</p>
        </div>
      ) : jd ? (
        <div className="space-y-3 rounded-xl border border-line bg-paper px-3 py-3">
          <p className="text-sm font-semibold text-ink">
            Current job description{jd.title ? `: ${jd.title}` : ''}{' '}
            <span className="ml-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-xs font-semibold text-emerald-900">
              Saved
            </span>
          </p>
          <WarningsList warnings={jd.warnings} />
          <ChipGroup
            title="Required skills"
            items={jd.required_skills}
            tone="border-emerald-200 bg-emerald-50 text-emerald-900"
          />
          <ChipGroup
            title="Preferred skills"
            items={jd.preferred_skills}
            tone="border-sky-200 bg-sky-50 text-sky-900"
          />
          {jd.experience_requirements ? (
            <p className="text-sm text-muted">
              <span className="font-medium text-ink">Experience: </span>
              {jd.experience_requirements}
            </p>
          ) : null}
          {jd.qualifications.length > 0 ? (
            <div>
              <p className="mb-1 text-[11px] font-medium tracking-wide text-muted">Qualifications</p>
              <ul className="list-disc space-y-0.5 pl-5 text-sm text-muted">
                {jd.qualifications.map((item, index) => (
                  <li key={index}>{item}</li>
                ))}
              </ul>
            </div>
          ) : null}
          {jd.responsibilities.length > 0 ? (
            <div>
              <p className="mb-1 text-[11px] font-medium tracking-wide text-muted">
                Responsibilities
              </p>
              <ul className="list-disc space-y-0.5 pl-5 text-sm text-muted">
                {jd.responsibilities.map((item, index) => (
                  <li key={index}>{item}</li>
                ))}
              </ul>
            </div>
          ) : null}
          <ChipGroup
            title="Keywords"
            items={jd.keywords}
            tone="border-line bg-white text-ink"
          />
          <details>
            <summary className="cursor-pointer text-xs font-medium text-accent">
              Raw job description text
            </summary>
            <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-muted">
              {jd.raw_text}
            </p>
          </details>
        </div>
      ) : (
        <div className="rounded-2xl border border-dashed border-line bg-paper px-4 py-5 text-center">
          <p className="text-sm font-semibold text-ink">No job description yet</p>
          <p className="mx-auto mt-1 max-w-sm text-sm leading-relaxed text-muted">
            Paste or upload one above — matching and the AI assistant tailor your resume to it.
          </p>
          <button
            type="button"
            onClick={() => document.getElementById('jd-text')?.focus()}
            className="mt-3 inline-flex min-h-10 items-center rounded-xl border border-line bg-white px-3.5 py-2 text-sm font-medium text-ink shadow-sm transition hover:-translate-y-px hover:border-accent hover:text-accent hover:shadow-card"
          >
            Add a job description
          </button>
        </div>
      )}
    </div>
  );
}
