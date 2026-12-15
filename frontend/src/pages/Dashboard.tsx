import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import Panel from '../components/Panel';
import ErrorBanner from '../components/ErrorBanner';
import { useToast } from '../components/Toast';
import { IconFolder } from '../components/icons';
import type { BackendStatusValue } from '../components/BackendStatus';
import { api } from '../services/api';
import { errorText, formatDateTime } from '../lib/format';
import type { HealthResponse, Project } from '../types';

interface DashboardProps {
  backendStatus: BackendStatusValue;
  health: HealthResponse | null;
  /** Opens the workspace for a real project (App syncs ?project=<id>). */
  onOpenProject: (project: Project) => void;
}

/**
 * Dashboard (AGENTS.md §8): gradient hero with real stats, create form,
 * project rows with rename/delete — all against /api/v1/projects.
 * Controls stay disabled with reasons until health reports online.
 */
export default function Dashboard({ backendStatus, health, onOpenProject }: DashboardProps) {
  const online = backendStatus === 'online';
  const { notify } = useToast();
  const titleInputRef = useRef<HTMLInputElement | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [loadingProjects, setLoadingProjects] = useState(false);
  const [projectsError, setProjectsError] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [title, setTitle] = useState('');
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [savingRenameId, setSavingRenameId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [rowError, setRowError] = useState<string | null>(null);

  // Quick Tune state: upload resume + JD -> create project -> open workspace.
  const [quickFile, setQuickFile] = useState<File | null>(null);
  const [quickJd, setQuickJd] = useState('');
  const [quickBusy, setQuickBusy] = useState(false);
  const [quickError, setQuickError] = useState<string | null>(null);

  useEffect(() => {
    if (!online) {
      setLoadingProjects(false);
      return;
    }
    const controller = new AbortController();
    setLoadingProjects(true);
    setProjectsError(null);
    api
      .listProjects({ limit: 50, offset: 0, signal: controller.signal })
      .then((page) => setProjects(page.items))
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === 'AbortError') return;
        setProjectsError(errorText(cause, 'Could not load projects from the backend.'));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingProjects(false);
      });
    return () => controller.abort();
  }, [online, reloadNonce]);

  async function handleCreate(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (!online || creating) return;
    setCreating(true);
    setCreateError(null);
    try {
      const trimmedTitle = title.trim();
      const project = await api.createProject(trimmedTitle ? { title: trimmedTitle } : {});
      setProjects((current) => [project, ...current]);
      setTitle('');
      notify(`Project created — “${project.title}” is ready in the list.`);
    } catch (cause) {
      setCreateError(errorText(cause, 'Could not create the project.'));
    } finally {
      setCreating(false);
    }
  }

  async function handleQuickTune(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (!online || quickBusy || !quickFile || !quickJd.trim()) return;
    setQuickBusy(true);
    setQuickError(null);
    try {
      const baseName = quickFile.name.replace(/\.[^.]+$/, '');
      const project = await api.createProject({ title: `Tailor: ${baseName}` });
      await api.uploadResume(project.id, quickFile);
      await api.submitJdText(project.id, { raw_text: quickJd.trim() });
      notify('Resume and JD loaded — opening workspace.');
      onOpenProject(project);
    } catch (cause) {
      setQuickError(errorText(cause, 'Could not start resume tuning.'));
    } finally {
      setQuickBusy(false);
    }
  }

  function startRename(project: Project): void {
    setRowError(null);
    setEditingId(project.id);
    setEditTitle(project.title);
  }

  async function handleSaveRename(projectId: string): Promise<void> {
    const nextTitle = editTitle.trim();
    if (!nextTitle || savingRenameId) return;
    setSavingRenameId(projectId);
    setRowError(null);
    try {
      const updated = await api.updateProject(projectId, { title: nextTitle });
      setProjects((current) => current.map((p) => (p.id === updated.id ? updated : p)));
      setEditingId(null);
      notify('Project renamed.');
    } catch (cause) {
      setRowError(errorText(cause, 'Could not rename the project.'));
    } finally {
      setSavingRenameId(null);
    }
  }

  async function handleDelete(project: Project): Promise<void> {
    if (deletingId) return;
    const confirmed = window.confirm(
      `Delete "${project.title}" and all of its documents, versions, chat history and generated files? This cannot be undone.`,
    );
    if (!confirmed) return;
    setDeletingId(project.id);
    setRowError(null);
    try {
      await api.deleteProject(project.id);
      setProjects((current) => current.filter((p) => p.id !== project.id));
      if (editingId === project.id) setEditingId(null);
      notify(`Project deleted — “${project.title}” was removed.`);
    } catch (cause) {
      setRowError(errorText(cause, 'Could not delete the project.'));
    } finally {
      setDeletingId(null);
    }
  }

  const createDisabledReason = online
    ? null
    : backendStatus === 'loading'
      ? 'Waiting for the backend health check before project creation is enabled.'
      : 'Start the backend API, then retry the connection — project creation calls POST /api/v1/projects.';

  const projectsLoaded = online && !loadingProjects && !projectsError;
  const heroStats = [
    { label: 'Projects', value: projectsLoaded ? String(projects.length) : '—' },
    {
      label: 'Backend',
      value:
        backendStatus === 'online' ? 'Online' : backendStatus === 'loading' ? 'Checking…' : 'Offline',
    },
    {
      label: 'AI assistant',
      value: health === null ? '—' : health.gemini_configured ? 'Configured' : 'Not configured',
    },
  ];

  return (
    <div className="space-y-4">
      <div className="panel-enter overflow-hidden rounded-2xl bg-gradient-to-br from-indigo-600 via-indigo-600 to-violet-600 px-5 py-5 text-white shadow-card sm:px-6">
        <h1 className="text-[28px] leading-tight font-bold tracking-tight">Dashboard</h1>
        <p className="mt-1 max-w-2xl text-sm leading-relaxed text-indigo-100">
          Upload a resume, add a job description, chat with the AI to tailor it, then generate a
          validated one-page PDF + DOCX. Open a project to enter its workspace.
        </p>
        <dl className="mt-4 grid max-w-lg grid-cols-3 gap-3">
          {heroStats.map((stat) => (
            <div
              key={stat.label}
              className="rounded-xl bg-white/10 px-3 py-2 ring-1 ring-white/20 backdrop-blur-sm"
            >
              <dt className="text-[11px] font-medium tracking-wide text-indigo-200 uppercase">
                {stat.label}
              </dt>
              <dd className="mt-0.5 truncate text-sm font-semibold tabular-nums">{stat.value}</dd>
            </div>
          ))}
        </dl>
      </div>

      <Panel
        title="Quick Tune Existing Resume"
        description="Upload your 1-page resume (PDF or DOCX) and paste the target Job Description to jump straight into tailoring, preserving your exact template and fonts."
        delayMs={30}
      >
        <form onSubmit={handleQuickTune} className="grid gap-3 md:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="quick-resume-file" className="block text-sm font-medium text-ink">
              1. Existing Resume (PDF / DOCX)
            </label>
            <input
              id="quick-resume-file"
              type="file"
              accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
              disabled={!online || quickBusy}
              onChange={(event) => setQuickFile(event.target.files?.[0] ?? null)}
              className="block w-full rounded-xl border border-line bg-paper px-3 py-2 text-sm text-ink file:mr-3 file:rounded-lg file:border-0 file:bg-accent/10 file:px-3 file:py-1 file:text-xs file:font-semibold file:text-accent"
            />
          </div>
          <div className="space-y-1.5">
            <label htmlFor="quick-jd-text" className="block text-sm font-medium text-ink">
              2. Target Job Description
            </label>
            <textarea
              id="quick-jd-text"
              rows={3}
              value={quickJd}
              onChange={(event) => setQuickJd(event.target.value)}
              disabled={!online || quickBusy}
              placeholder="Paste the job description here…"
              className="w-full rounded-xl border border-line bg-paper px-3 py-2 text-sm text-ink placeholder:text-muted disabled:opacity-60"
            />
          </div>
          <div className="flex flex-wrap items-center gap-3 md:col-span-2">
            <button
              type="submit"
              disabled={!online || quickBusy || !quickFile || !quickJd.trim()}
              className="inline-flex min-h-10 items-center rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-5 py-2 text-sm font-medium text-white shadow-sm transition hover:-translate-y-px hover:shadow-lift disabled:cursor-not-allowed disabled:opacity-50"
            >
              {quickBusy ? 'Preparing workspace…' : 'Tune Resume & Open Workspace'}
            </button>
            <ErrorBanner message={quickError} />
          </div>
        </form>
      </Panel>

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Panel
          title="New Resume Project"
          description="Creates a project (session aggregate) on the backend, then lists it on the right. Open it to start uploading."
          delayMs={60}
        >
          <form onSubmit={handleCreate} className="space-y-3">
            <label htmlFor="project-title" className="block text-sm font-medium text-ink">
              Project title <span className="font-normal text-muted">(optional)</span>
            </label>
            <input
              id="project-title"
              ref={titleInputRef}
              type="text"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              disabled={!online || creating}
              maxLength={255}
              placeholder="e.g. Machine Learning Engineer — tailor my resume"
              aria-describedby={createDisabledReason ? 'create-project-reason' : undefined}
              className="min-h-10 w-full rounded-xl border border-line bg-paper px-3 py-2 text-sm text-ink placeholder:text-muted disabled:cursor-not-allowed disabled:opacity-60"
            />
            <button
              type="submit"
              disabled={!online || creating}
              className="inline-flex min-h-10 items-center rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition hover:-translate-y-px hover:shadow-lift disabled:cursor-not-allowed disabled:opacity-50"
            >
              {creating ? 'Creating…' : 'Create project'}
            </button>
            {createDisabledReason ? (
              <p id="create-project-reason" className="text-sm text-muted">
                {createDisabledReason}
              </p>
            ) : null}
            <ErrorBanner message={createError} />
          </form>
        </Panel>

        <div id="projects-panel" className="scroll-mt-24">
          <Panel
            title="Recent Resume Projects"
            description="Loaded from GET /api/v1/projects, most recently updated first."
            delayMs={120}
          >
            <div className="space-y-3">
              <ErrorBanner message={rowError} />
              {!online ? (
                <p className="text-sm leading-relaxed text-muted">
                  {backendStatus === 'loading'
                    ? 'Checking the backend connection…'
                    : 'Projects cannot be loaded while the backend is offline. Start the API server and use “Retry connection” above.'}
                </p>
              ) : loadingProjects ? (
                <div className="space-y-2" aria-label="Loading projects">
                  {[0, 1, 2].map((index) => (
                    <div
                      key={index}
                      className="h-14 animate-pulse rounded-xl bg-slate-100"
                      aria-hidden="true"
                    />
                  ))}
                  <p className="text-sm text-muted">Loading projects…</p>
                </div>
              ) : projectsError ? (
                <div className="space-y-3">
                  <ErrorBanner message={projectsError} />
                  <button
                    type="button"
                    onClick={() => setReloadNonce((nonce) => nonce + 1)}
                    className="min-h-10 rounded-xl border border-line bg-paper px-3 py-2 text-sm font-medium text-ink transition hover:border-accent hover:text-accent"
                  >
                    Retry loading projects
                  </button>
                </div>
              ) : projects.length === 0 ? (
                <div className="rounded-2xl border border-dashed border-line bg-paper px-4 py-6 text-center">
                  <span
                    aria-hidden="true"
                    className="mx-auto inline-flex h-11 w-11 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500 to-violet-500 text-white shadow-sm"
                  >
                    <IconFolder className="h-5 w-5" />
                  </span>
                  <p className="mt-3 text-sm font-semibold text-ink">
                    No projects yet — create your first project
                  </p>
                  <p className="mx-auto mt-1 max-w-sm text-sm leading-relaxed text-muted">
                    Its workspace holds the resume, job description, analysis, AI chat and
                    downloads.
                  </p>
                  <button
                    type="button"
                    onClick={() => titleInputRef.current?.focus()}
                    className="mt-4 inline-flex min-h-10 items-center rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition hover:-translate-y-px hover:shadow-lift"
                  >
                    Create your first project
                  </button>
                </div>
              ) : (
                <ul className="space-y-2">
                  {projects.map((project, index) => {
                    const isEditing = editingId === project.id;
                    const busy = deletingId === project.id || savingRenameId === project.id;
                    return (
                      <li
                        key={project.id}
                        className="panel-enter rounded-xl border border-line bg-white px-3 py-3 transition duration-200 hover:-translate-y-0.5 hover:border-indigo-200 hover:shadow-card"
                        style={{ animationDelay: `${index * 50}ms` }}
                      >
                        {isEditing ? (
                          <form
                            className="flex flex-wrap items-center gap-2"
                            onSubmit={(event) => {
                              event.preventDefault();
                              void handleSaveRename(project.id);
                            }}
                          >
                            <label htmlFor={`rename-${project.id}`} className="sr-only">
                              New title for {project.title}
                            </label>
                            <input
                              id={`rename-${project.id}`}
                              type="text"
                              value={editTitle}
                              onChange={(event) => setEditTitle(event.target.value)}
                              disabled={busy}
                              maxLength={255}
                              className="min-h-10 min-w-0 flex-1 rounded-xl border border-line bg-paper px-3 py-2 text-sm text-ink disabled:opacity-60"
                            />
                            <button
                              type="submit"
                              disabled={busy || editTitle.trim().length === 0}
                              className="min-h-10 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-3 py-2 text-sm font-medium text-white shadow-sm transition hover:-translate-y-px disabled:cursor-not-allowed disabled:opacity-50"
                            >
                              {savingRenameId === project.id ? 'Saving…' : 'Save title'}
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => setEditingId(null)}
                              className="min-h-10 rounded-xl border border-line bg-paper px-3 py-2 text-sm font-medium text-ink transition hover:border-accent hover:text-accent disabled:opacity-50"
                            >
                              Cancel
                            </button>
                          </form>
                        ) : (
                          <div className="flex flex-wrap items-center justify-between gap-3">
                            <div className="min-w-0">
                              <p className="truncate text-sm font-semibold text-ink">
                                {project.title}
                              </p>
                              <p className="text-xs text-muted tabular-nums">
                                Updated {formatDateTime(project.updated_at)}
                                {project.current_resume_version_id
                                  ? ' · resume loaded'
                                  : ' · no resume yet'}
                              </p>
                            </div>
                            <div className="flex shrink-0 flex-wrap gap-2">
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => onOpenProject(project)}
                                className="min-h-10 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-3 py-2 text-sm font-medium text-white shadow-sm transition hover:-translate-y-px hover:shadow-lift disabled:opacity-50"
                              >
                                Open workspace
                              </button>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => startRename(project)}
                                aria-label={`Rename ${project.title}`}
                                className="min-h-10 rounded-xl border border-line bg-paper px-3 py-2 text-sm font-medium text-ink transition hover:border-accent hover:text-accent disabled:opacity-50"
                              >
                                Rename
                              </button>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => void handleDelete(project)}
                                aria-label={`Delete ${project.title}`}
                                className="min-h-10 rounded-xl border border-line bg-paper px-3 py-2 text-sm font-medium text-ink transition hover:border-rose-300 hover:text-rose-700 disabled:opacity-50"
                              >
                                {deletingId === project.id ? 'Deleting…' : 'Delete'}
                              </button>
                            </div>
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </Panel>
        </div>
      </div>
    </div>
  );
}
