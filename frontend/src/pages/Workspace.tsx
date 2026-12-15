import { useCallback, useEffect, useRef, useState } from 'react';
import AnalysisPanel from '../components/AnalysisPanel';
import ErrorBanner from '../components/ErrorBanner';
import GenerationPanel from '../components/GenerationPanel';
import JdPanel from '../components/JdPanel';
import Panel, { IconChip } from '../components/Panel';
import ResumeView from '../components/ResumeView';
import VersionCompare from '../components/VersionCompare';
import { useToast } from '../components/Toast';
import UploadDropzone from '../components/UploadDropzone';
import {
  IconBriefcase,
  IconChart,
  IconDocument,
  IconDownload,
  IconSparkles,
  IconUpload,
} from '../components/icons';
import { api } from '../services/api';
import { errorCode, errorText } from '../lib/format';
import { friendlyError } from '../utils/userErrors';
import type { FriendlyError } from '../utils/userErrors';
import type {
  AnalysisReport,
  HealthResponse,
  ParsedJD,
  ParsedResume,
  Project,
  ResumeVersionSummary,
} from '../types';

interface WorkspaceProps {
  /** Initial project (from dashboard selection or GET by ?project= id). */
  project: Project;
  health: HealthResponse | null;
  /** Incremented by the sidebar "Version History" nav: expands + scrolls
   *  to the collapsible versions panel. */
  expandVersionsSignal: number;
  /** Real navigation back to the dashboard (clears ?project= in App). */
  onBack: () => void;
}

/**
 * Resume workspace: two-column grid on desktop — LEFT: resume, versions
 * (collapsible), JD, analysis; RIGHT: sticky AI chat. BELOW full-width:
 * Preview & Export (generation). Single-column stack on mobile in the
 * order Resume → JD → Analysis → Chat → Preview. The container owns
 * server state and refetches after mutations; toasts are App-level.
 */
export default function Workspace({
  project: initialProject,
  health: _health,
  expandVersionsSignal: _expandVersionsSignal,
  onBack,
}: WorkspaceProps) {
  const projectId = initialProject.id;
  const { notify: notifyToast } = useToast();
  const [project, setProject] = useState<Project>(initialProject);
  const [resume, setResume] = useState<ParsedResume | null>(null);
  const [resumeLoading, setResumeLoading] = useState(true);
  const [resumeError, setResumeError] = useState<string | null>(null);
  const [versions, setVersions] = useState<ResumeVersionSummary[]>([]);
  const [, setVersionsError] = useState<string | null>(null);
  const [resumeViewMode, setResumeViewMode] = useState<'current' | 'compare'>('current');
  const [originalResume, setOriginalResume] = useState<ParsedResume | null>(null);
  const [compareLoading, setCompareLoading] = useState(false);
  const [jd, setJd] = useState<ParsedJD | null>(null);
  const [jdLoading, setJdLoading] = useState(true);
  const [jdLoadError, setJdLoadError] = useState<FriendlyError | null>(null);
  const [jdReloadNonce, setJdReloadNonce] = useState(0);
  const [uploadBusy, setUploadBusy] = useState(false);
  const [uploadError, setUploadError] = useState<FriendlyError | null>(null);
  const [analysis, setAnalysis] = useState<AnalysisReport | null>(null);
  const [analysisLoading, setAnalysisLoading] = useState(true);
  const [analysisLoadError, setAnalysisLoadError] = useState<FriendlyError | null>(null);
  const [analysisReloadNonce, setAnalysisReloadNonce] = useState(0);
  const [analysisRunning, setAnalysisRunning] = useState(false);
  const [analysisRunError, setAnalysisRunError] = useState<FriendlyError | null>(null);
  const [analysisGuidance, setAnalysisGuidance] = useState<FriendlyError | null>(null);
  const [generationHighlighted, setGenerationHighlighted] = useState(false);
  const generationPanelRef = useRef<HTMLDivElement | null>(null);

  // ---- loaders ---------------------------------------------------------
  const loadResumeAndVersions = useCallback(async (): Promise<void> => {
    setResumeLoading(true);
    setResumeError(null);
    try {
      const [currentProject, currentResume, versionPage] = await Promise.all([
        api.getProject(projectId),
        api.getCurrentResume(projectId).catch((cause: unknown) => {
          if (errorCode(cause) === 'RESUME_REQUIRED') return null;
          throw cause;
        }),
        api.listResumeVersions(projectId, { limit: 50, offset: 0 }),
      ]);
      setProject(currentProject);
      setResume(currentResume);
      setVersions(versionPage.items);
      setVersionsError(null);
    } catch (cause) {
      setResumeError(errorText(cause, 'Could not load the resume for this project.'));
    } finally {
      setResumeLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void loadResumeAndVersions();
  }, [loadResumeAndVersions]);

  // Reload the active parsed JD on open (Task 10.1 GET …/jd; 404 → null).
  useEffect(() => {
    const controller = new AbortController();
    setJdLoading(true);
    setJdLoadError(null);
    api
      .getProjectJd(projectId, controller.signal)
      .then((savedJd) => setJd(savedJd))
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === 'AbortError') return;
        setJdLoadError(friendlyError(cause, 'Could not load the saved job description.'));
      })
      .finally(() => {
        if (!controller.signal.aborted) setJdLoading(false);
      });
    return () => controller.abort();
  }, [projectId, jdReloadNonce]);

  useEffect(() => {
    const controller = new AbortController();
    setAnalysisLoading(true);
    setAnalysisLoadError(null);
    api
      .getLatestAnalysis(projectId, controller.signal)
      .then((report) => setAnalysis(report))
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === 'AbortError') return;
        if (errorCode(cause) === 'ANALYSIS_NOT_FOUND') {
          setAnalysis(null);
          return;
        }
        setAnalysisLoadError(friendlyError(cause, 'Could not load the latest compatibility report.'));
      })
      .finally(() => {
        if (!controller.signal.aborted) setAnalysisLoading(false);
      });
    return () => controller.abort();
  }, [projectId, analysisReloadNonce]);

  // ---- resume upload ---------------------------------------------------------
  async function handleResumeFile(file: File): Promise<void> {
    if (uploadBusy) return;
    setUploadBusy(true);
    setUploadError(null);
    try {
      const response = await api.uploadResume(projectId, file);
      setResume(response.resume);
      await loadResumeAndVersions();
      notifyToast('Resume uploaded and parsed.');
    } catch (cause) {
      const fe = friendlyError(cause, 'Could not upload or parse that resume.');
      setUploadError(
        fe.code === 'UNSUPPORTED_MEDIA_TYPE'
          ? { code: fe.code, message: 'Please upload your resume as a PDF or DOCX file.' }
          : fe,
      );
    } finally {
      setUploadBusy(false);
    }
  }

  // ---- JD save ---------------------------------------------------------------
  function handleJdSaved(saved: ParsedJD): void {
    setJd(saved);
    setAnalysisGuidance(null);
    void api
      .getProject(projectId)
      .then((fresh) => setProject(fresh))
      .catch(() => undefined);
    notifyToast('Job description saved — it is now this project’s active JD.');
  }

  // ---- analysis run ----------------------------------------------------------
  async function handleRunAnalysis(): Promise<void> {
    if (analysisRunning) return;
    setAnalysisRunning(true);
    setAnalysisRunError(null);
    setAnalysisGuidance(null);
    try {
      const report = await api.runAnalysis(projectId, {});
      setAnalysis(report);
      notifyToast('Compatibility matching complete — see the estimate below.');
    } catch (cause) {
      const fe = friendlyError(cause, 'Matching could not be run.');
      if (fe.code === 'RESUME_REQUIRED' || fe.code === 'JD_REQUIRED') {
        setAnalysisGuidance(fe);
      } else {
        setAnalysisRunError(fe);
      }
    } finally {
      setAnalysisRunning(false);
    }
  }

  async function handleToggleResumeMode(mode: 'current' | 'compare'): Promise<void> {
    setResumeViewMode(mode);
    if (mode !== 'compare' || !resume || versions.length < 2) return;
    const oldest = versions[versions.length - 1];
    if (!oldest) return;
    if (originalResume?.id === oldest.id) return;
    setCompareLoading(true);
    try {
      const loaded = await api.getResumeVersion(projectId, oldest.id);
      setOriginalResume(loaded);
    } catch {
      // Fallback: stay on current view if loading fails.
      setResumeViewMode('current');
    } finally {
      setCompareLoading(false);
    }
  }

  const [tailorInstructions, setTailorInstructions] = useState('');
  const [tailorBusy, setTailorBusy] = useState(false);
  const [tailorError, setTailorError] = useState<string | null>(null);

  async function handleTailorResume(): Promise<void> {
    if (!resume || tailorBusy) return;
    setTailorBusy(true);
    setTailorError(null);
    try {
      const prompt =
        tailorInstructions.trim() ||
        'Tailor my resume for this job description. Emphasize relevant skills and project descriptions while keeping it strictly one page and preserving the original template.';
      const turn = await api.sendChatMessage(projectId, { content: prompt });
      if (turn.proposal?.proposal_id) {
        await api.applyEditProposal(projectId, turn.proposal.proposal_id);
        await loadResumeAndVersions();
        notifyToast('Resume tailored — click Generate final resume below for PDF + DOCX.');
      } else {
        notifyToast('Instructions processed.');
      }
      setGenerationHighlighted(true);
      generationPanelRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      window.setTimeout(() => setGenerationHighlighted(false), 5000);
    } catch (cause) {
      setTailorError(errorText(cause, 'Could not tailor the resume.'));
    } finally {
      setTailorBusy(false);
    }
  }

  // ---- versions ----------------------------------------------------------------

  return (
    <div className="space-y-4">
      <div className="panel-enter min-w-0">
        <button
          type="button"
          onClick={onBack}
          className="inline-flex min-h-10 items-center text-sm font-medium text-accent transition hover:text-accenthover"
        >
          ← Back to dashboard
        </button>
        <h1 className="mt-1 truncate text-2xl font-bold tracking-tight text-ink">
          {project.title}
        </h1>
        <p className="text-xs text-muted">
          Project {project.id}
          {project.active_resume_document_id ? ' · resume document set' : ' · no resume yet'}
          {project.active_jd_document_id ? ' · JD set' : ' · no JD yet'}
          {project.current_resume_version_id ? ' · resume version current' : ''}
        </p>
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-2">
        {/* LEFT column: resume, versions, JD, analysis */}
        <div className="min-w-0 space-y-4">
          <div id="resume-panel" className="scroll-mt-24">
            <Panel
              title="Resume"
              description="Upload a PDF or DOCX resume — it is parsed and preserved as a new version. Re-uploading creates a new version and makes it current."
              delayMs={0}
              icon={
                <IconChip className="bg-gradient-to-br from-indigo-500 to-indigo-600">
                  <IconDocument className="h-[18px] w-[18px]" />
                </IconChip>
              }
            >
              <div className="space-y-4">
                <ErrorBanner message={uploadError?.message ?? null} code={uploadError?.code} />
                <UploadDropzone
                  label="Upload resume (PDF or DOCX)"
                  accept=".pdf,.docx"
                  busy={uploadBusy}
                  inputId="resume-file-input"
                  hint="PDF or DOCX, up to the server limit (10 MB default). Or drag and drop here."
                  onFile={(file) => void handleResumeFile(file)}
                />
                <ErrorBanner
                  message={resumeError}
                  onRetry={() => void loadResumeAndVersions()}
                  retryLabel="Retry loading resume"
                />
                {resumeLoading ? (
                  <div className="space-y-2" aria-label="Loading current resume">
                    <div className="h-5 w-1/3 animate-pulse rounded bg-slate-200" aria-hidden="true" />
                    <div className="h-4 w-2/3 animate-pulse rounded bg-slate-200" aria-hidden="true" />
                    <div className="mt-3 flex flex-wrap gap-1.5" aria-hidden="true">
                      {[0, 1, 2, 3].map((index) => (
                        <div
                          key={index}
                          className="h-6 w-20 animate-pulse rounded-full bg-slate-200"
                        />
                      ))}
                    </div>
                    <div className="h-4 w-full animate-pulse rounded bg-slate-200" aria-hidden="true" />
                    <div className="h-4 w-5/6 animate-pulse rounded bg-slate-200" aria-hidden="true" />
                    <p className="animate-pulse text-sm text-muted">Loading the current resume…</p>
                  </div>
                ) : resume ? (
                  <div className="space-y-3">
                    {versions.length > 1 ? (
                      <div className="inline-flex rounded-xl border border-line bg-paper p-1 text-xs font-medium">
                        <button
                          type="button"
                          onClick={() => void handleToggleResumeMode('current')}
                          className={`rounded-lg px-3 py-1.5 transition ${
                            resumeViewMode === 'current'
                              ? 'bg-surface text-ink shadow-sm'
                              : 'text-muted hover:text-ink'
                          }`}
                        >
                          Current (v{resume.version_number})
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleToggleResumeMode('compare')}
                          className={`rounded-lg px-3 py-1.5 transition ${
                            resumeViewMode === 'compare'
                              ? 'bg-surface text-ink shadow-sm'
                              : 'text-muted hover:text-ink'
                          }`}
                        >
                          Original vs Refined
                        </button>
                      </div>
                    ) : null}

                    {resumeViewMode === 'compare' && versions.length > 1 ? (
                      compareLoading ? (
                        <p className="animate-pulse text-sm text-muted">
                          Loading original version for comparison…
                        </p>
                      ) : originalResume ? (
                        <VersionCompare base={originalResume} target={resume} />
                      ) : (
                        <ResumeView resume={resume} />
                      )
                    ) : (
                      <ResumeView resume={resume} />
                    )}
                  </div>
                ) : (
                  <div className="rounded-2xl border border-dashed border-line bg-paper px-4 py-5 text-center">
                    <span
                      aria-hidden="true"
                      className="mx-auto inline-flex h-11 w-11 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500 to-violet-500 text-white shadow-sm"
                    >
                      <IconUpload className="h-5 w-5" />
                    </span>
                    <p className="mx-auto mt-3 max-w-md text-sm leading-relaxed text-muted">
                      No resume uploaded yet for this project. Upload a PDF or DOCX above — its
                      parsed sections will appear here.
                    </p>
                    <button
                      type="button"
                      onClick={() => document.getElementById('resume-file-input')?.click()}
                      className="mt-3 inline-flex min-h-10 items-center rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition hover:-translate-y-px hover:shadow-lift"
                    >
                      Upload your resume
                    </button>
                  </div>
                )}
              </div>
            </Panel>
          </div>


          <Panel
            title="Job description"
            description="Paste a job description or upload it as TXT, PDF or DOCX. It is parsed for required/preferred skills, responsibilities and keywords, and becomes this project's active JD."
            delayMs={80}
            icon={
              <IconChip className="bg-gradient-to-br from-violet-500 to-purple-600">
                <IconBriefcase className="h-[18px] w-[18px]" />
              </IconChip>
            }
          >
            <JdPanel
              projectId={projectId}
              jd={jd}
              loading={jdLoading}
              loadError={jdLoadError}
              onRetryLoad={() => setJdReloadNonce((n) => n + 1)}
              onSaved={handleJdSaved}
            />
          </Panel>

          <Panel
            title="Resume analysis"
            description="Compatibility estimate between the current resume and the active JD, with an itemised score breakdown."
            delayMs={120}
            icon={
              <IconChip className="bg-gradient-to-br from-teal-500 to-emerald-600">
                <IconChart className="h-[18px] w-[18px]" />
              </IconChip>
            }
          >
            <AnalysisPanel
              report={analysis}
              loading={analysisLoading}
              loadError={analysisLoadError}
              running={analysisRunning}
              runError={analysisRunError}
              runGuidance={analysisGuidance}
              onRun={() => void handleRunAnalysis()}
              onRetryLoad={() => setAnalysisReloadNonce((n) => n + 1)}
            />
          </Panel>
        </div>

        {/* RIGHT column: direct Tailoring Instructions */}
        <div className="min-w-0 lg:sticky lg:top-24">
          <Panel
            title="Tailoring Instructions"
            description="Type any skills to emphasize, items to add, or specific changes you want. Leave blank to auto-tailor to the job description."
            delayMs={60}
            icon={
              <IconChip className="bg-gradient-to-br from-slate-800 to-indigo-600">
                <IconSparkles className="h-[18px] w-[18px]" />
              </IconChip>
            }
          >
            <div className="space-y-3">
              <textarea
                rows={6}
                value={tailorInstructions}
                onChange={(event) => setTailorInstructions(event.target.value)}
                disabled={!resume || tailorBusy}
                placeholder="e.g. Give more importance to Python, SQL, Machine Learning and Generative AI. Add Docker to skills."
                className="w-full rounded-xl border border-line bg-paper px-3 py-2 text-sm text-ink placeholder:text-muted disabled:opacity-60"
              />
              <button
                type="button"
                disabled={!resume || tailorBusy}
                onClick={() => void handleTailorResume()}
                className="inline-flex min-h-10 w-full items-center justify-center rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition hover:-translate-y-px hover:shadow-lift disabled:cursor-not-allowed disabled:opacity-50"
              >
                {tailorBusy ? 'Tailoring resume…' : 'Tailor Resume'}
              </button>
              {!resume ? (
                <p className="text-xs text-muted">Upload a resume on the left to enable tailoring.</p>
              ) : null}
              <ErrorBanner message={tailorError} />
            </div>
          </Panel>
        </div>
      </div>

      {/* BELOW the grid, full-width: preview & export (generation chrome only;
          the previewed PDF artifact and validation messaging are unchanged) */}
      <div ref={generationPanelRef} id="generation-panel" className="scroll-mt-24">
        <Panel
          title="Preview & Export"
          description="Renders the final one-page resume as PDF + DOCX from the current version. The preview below is the exact validated PDF file — downloads are tokenised and expire after ~15 minutes."
          delayMs={160}
          icon={
            <IconChip className="bg-gradient-to-br from-amber-500 to-orange-500">
              <IconDownload className="h-[18px] w-[18px]" />
            </IconChip>
          }
        >
          <GenerationPanel
            projectId={projectId}
            hasResume={resume !== null}
            highlighted={generationHighlighted}
            onSucceeded={(outcome) =>
              notifyToast(
                outcome.validation_status === 'unverified'
                  ? 'Generation succeeded — page count unverified (see the warnings below).'
                  : 'Generation succeeded — your one-page PDF and DOCX are ready below.',
              )
            }
          />
        </Panel>
      </div>
    </div>
  );
}
