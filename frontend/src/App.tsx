import { useCallback, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import BackendStatus from './components/BackendStatus';
import type { BackendStatusValue } from './components/BackendStatus';
import { ToastProvider } from './components/Toast';
import {
  IconChevronLeft,
  IconChevronRight,
  IconHistory,
  IconSettings,
  IconSparkles,
} from './components/icons';
import Settings from './pages/Settings';
import Workspace from './pages/Workspace';
import { ApiClientError, api, API_BASE_URL } from './services/api';
import { errorText } from './lib/format';
import type { HealthResponse, Project } from './types';

function projectIdFromUrl(): string | null {
  return new URLSearchParams(window.location.search).get('project');
}

interface NavItemProps {
  icon: ReactNode;
  label: string;
  active?: boolean;
  disabled?: boolean;
  disabledReason?: string;
  collapsed?: boolean;
  compact?: boolean;
  onClick: () => void;
}

function NavItem({
  icon,
  label,
  active = false,
  disabled = false,
  disabledReason,
  collapsed = false,
  compact = false,
  onClick,
}: NavItemProps) {
  const base = compact
    ? 'inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-2 text-sm font-medium whitespace-nowrap transition'
    : `flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-sm font-medium transition ${
        collapsed ? 'justify-center px-2' : ''
      }`;
  const state = disabled
    ? 'cursor-not-allowed text-slate-500 opacity-60'
    : active
      ? compact
        ? 'bg-gradient-to-r from-indigo-600 to-violet-600 text-white shadow-sm'
        : 'bg-gradient-to-r from-indigo-600 to-violet-600 text-white shadow-sm'
      : compact
        ? 'text-slate-600 hover:bg-slate-100 hover:text-ink'
        : 'text-slate-300 hover:bg-white/10 hover:text-white';
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={disabled ? disabledReason : undefined}
      aria-label={disabled && disabledReason ? `${label} (unavailable: ${disabledReason})` : label}
      aria-current={active ? 'page' : undefined}
      className={`${base} ${state}`}
    >
      <span className="shrink-0">{icon}</span>
      <span className={collapsed ? 'sr-only' : ''}>{label}</span>
    </button>
  );
}

/**
 * App shell: dark collapsible sidebar (desktop) / horizontal nav row
 * (mobile), glassy sticky top bar with breadcrumb + live health pill,
 * `?project=<id>` URL-synced workspace routing, a read-only Settings
 * view, and silent /health re-polls every ~15s (plus on tab focus).
 */
export default function App() {
  const [backendStatus, setBackendStatus] = useState<BackendStatusValue>('loading');
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [lastCheckedAt, setLastCheckedAt] = useState<number | null>(null);
  const [retryNonce, setRetryNonce] = useState(0);
  const hasCheckedOnceRef = useRef(false);

  const [view, setView] = useState<'main' | 'settings'>('main');
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const versionsSignal = 0;
  const [theme, setTheme] = useState<'light' | 'dark'>(() => {
    const saved = window.localStorage.getItem('ara_theme');
    return saved === 'dark' ? 'dark' : 'light';
  });
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyItems, setHistoryItems] = useState<Project[]>([]);

  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark');
    window.localStorage.setItem('ara_theme', theme);
  }, [theme]);

  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(() =>
    projectIdFromUrl(),
  );
  const [selectedProject, setSelectedProject] = useState<Project | null>(null);
  const [projectLoading, setProjectLoading] = useState(false);
  const [projectError, setProjectError] = useState<string | null>(null);
  const [projectRetryNonce, setProjectRetryNonce] = useState(0);

  // ---- health: initial load shows "checking"; re-polls stay silent ----
  const fetchHealth = useCallback(async (signal?: AbortSignal) => {
    if (!hasCheckedOnceRef.current) setBackendStatus('loading');
    try {
      const response = await api.getHealth(signal);
      hasCheckedOnceRef.current = true;
      setHealth(response);
      setBackendStatus('online');
      setHealthError(null);
      setLastCheckedAt(Date.now());
    } catch (cause) {
      if (cause instanceof DOMException && cause.name === 'AbortError') return;
      hasCheckedOnceRef.current = true;
      setHealth(null);
      setBackendStatus('offline');
      setHealthError(
        cause instanceof ApiClientError
          ? cause.message
          : 'Could not reach the backend. Is the API server running?',
      );
      setLastCheckedAt(Date.now());
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void fetchHealth(controller.signal);
    return () => controller.abort();
  }, [fetchHealth, retryNonce]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      void fetchHealth();
    }, 15_000);
    const onVisible = () => {
      if (document.visibilityState === 'visible') void fetchHealth();
    };
    const onFocus = () => void fetchHealth();
    document.addEventListener('visibilitychange', onVisible);
    window.addEventListener('focus', onFocus);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisible);
      window.removeEventListener('focus', onFocus);
    };
  }, [fetchHealth]);

  const handleRetryHealth = useCallback(() => setRetryNonce((nonce) => nonce + 1), []);

  // ---- ?project=<id> routing ---------------------------------------------
  useEffect(() => {
    const onPopState = () => {
      const id = projectIdFromUrl();
      setSelectedProjectId(id);
      setView('main');
      if (!id) {
        setSelectedProject(null);
        setProjectError(null);
      }
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  useEffect(() => {
    if (!selectedProjectId) return;
    if (selectedProject?.id === selectedProjectId) return;
    const controller = new AbortController();
    setProjectLoading(true);
    setProjectError(null);
    api
      .getProject(selectedProjectId, controller.signal)
      .then((project) => setSelectedProject(project))
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === 'AbortError') return;
        setSelectedProject(null);
        setProjectError(errorText(cause, 'Could not load this project.'));
      })
      .finally(() => {
        if (!controller.signal.aborted) setProjectLoading(false);
      });
    return () => controller.abort();
    // selectedProject intentionally read for the cache check only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedProjectId, projectRetryNonce]);

  // Auto-open the latest resume tuning session (or create one) so the app
  // lands directly in the Resume Tuner without a Projects dashboard.
  // Lifecycle notes (F5 deadlock fix): `projectLoading` must NOT be an
  // effect dep (this effect sets it, which re-ran the effect, whose
  // cleanup cancelled the in-flight promise so `finally` never settled
  // the loading state). Re-entry is guarded by a ref instead, reset on
  // cleanup (StrictMode remount) and in `finally`; the loading flag is
  // settled unconditionally in `finally` so it can never stick.
  const autoOpenInFlightRef = useRef(false);
  useEffect(() => {
    if (backendStatus !== 'online' || selectedProjectId || autoOpenInFlightRef.current) return;
    autoOpenInFlightRef.current = true;
    let ignore = false;
    setProjectLoading(true);
    api
      .listProjects({ limit: 1, offset: 0 })
      .then(async (page) => {
        if (ignore) return;
        const target =
          page.items[0] ?? (await api.createProject({ title: 'Resume Tuning Session' }));
        if (ignore) return;
        setSelectedProject(target);
        setSelectedProjectId(target.id);
        window.history.replaceState({}, '', `?project=${encodeURIComponent(target.id)}`);
      })
      .catch((cause: unknown) => {
        if (!ignore) {
          setProjectError(errorText(cause, 'Could not initialize resume tuning session.'));
        }
      })
      .finally(() => {
        autoOpenInFlightRef.current = false;
        setProjectLoading(false);
      });
    return () => {
      ignore = true;
      autoOpenInFlightRef.current = false;
    };
  }, [backendStatus, selectedProjectId]);

  const goToDashboard = useCallback(() => {
    setSelectedProject(null);
    setSelectedProjectId(null);
    setProjectError(null);
    setView('main');
    window.history.pushState({}, '', window.location.pathname);
  }, []);

  const breadcrumbTail =
    view === 'settings'
      ? 'Settings'
      : selectedProject
        ? selectedProject.title
        : 'AI Resume Architect';

  const handleNewConversation = useCallback(async () => {
    if (backendStatus !== 'online') return;
    setProjectLoading(true);
    setProjectError(null);
    try {
      const created = await api.createProject({ title: 'Resume Tuning Session' });
      setSelectedProject(created);
      setSelectedProjectId(created.id);
      setView('main');
      setHistoryOpen(false);
      window.history.pushState({}, '', `?project=${encodeURIComponent(created.id)}`);
    } catch (cause) {
      setProjectError(errorText(cause, 'Could not start a new conversation.'));
    } finally {
      setProjectLoading(false);
    }
  }, [backendStatus]);

  const handleToggleHistory = useCallback(() => {
    setHistoryOpen((open) => {
      const next = !open;
      if (next && backendStatus === 'online') {
        api
          .listProjects({ limit: 50, offset: 0 })
          .then((page) => setHistoryItems(page.items))
          .catch(() => {});
      }
      return next;
    });
  }, [backendStatus]);

  const navItems = (collapsed: boolean, compact: boolean) => (
    <>
      <NavItem
        icon={<IconSparkles className="h-5 w-5" />}
        label="New Conversation"
        active={false}
        disabled={backendStatus !== 'online'}
        disabledReason="Backend offline"
        collapsed={collapsed}
        compact={compact}
        onClick={() => void handleNewConversation()}
      />
      <NavItem
        icon={<IconHistory className="h-5 w-5" />}
        label="History"
        active={historyOpen}
        collapsed={collapsed}
        compact={compact}
        onClick={handleToggleHistory}
      />
      <NavItem
        icon={<IconSettings className="h-5 w-5" />}
        label="Settings"
        active={view === 'settings'}
        collapsed={collapsed}
        compact={compact}
        onClick={() => {
          setHistoryOpen(false);
          setView('settings');
        }}
      />
    </>
  );

  return (
    <ToastProvider>
      <div className="min-h-screen bg-paper text-ink">
        <div className="flex min-h-screen">
          {/* Desktop sidebar (dark slate, collapsible to icon rail) */}
          <aside
            className={`sticky top-0 hidden h-screen shrink-0 flex-col bg-slate-900 text-slate-200 shadow-lg transition-all duration-300 lg:flex ${
              sidebarCollapsed ? 'w-[4.25rem]' : 'w-64'
            }`}
          >
            <div className="flex items-center gap-2.5 px-4 pt-5 pb-4">
              <span
                aria-hidden="true"
                className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow-md"
              >
                <IconSparkles className="h-5 w-5" />
              </span>
              {!sidebarCollapsed ? (
                <span className="min-w-0 leading-tight">
                  <span className="block truncate text-[15px] font-bold tracking-tight text-white">
                    AI Resume{' '}
                    <span className="bg-gradient-to-r from-indigo-300 to-violet-300 bg-clip-text text-transparent">
                      Architect
                    </span>
                  </span>
                  <span className="block text-[11px] text-slate-400">
                    Template-preserving resumes
                  </span>
                </span>
              ) : null}
            </div>

            <nav aria-label="Primary" className="flex flex-col gap-1 px-3">
              {navItems(sidebarCollapsed, false)}
            </nav>

            <div className="mt-auto px-4 pb-4">
              <button
                type="button"
                onClick={() => setSidebarCollapsed((collapsed) => !collapsed)}
                aria-expanded={!sidebarCollapsed}
                aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-white/10 px-2 py-2 text-sm text-slate-300 transition hover:bg-white/10 hover:text-white"
              >
                {sidebarCollapsed ? (
                  <IconChevronRight className="h-4 w-4" />
                ) : (
                  <>
                    <IconChevronLeft className="h-4 w-4" /> Collapse
                  </>
                )}
              </button>
              {!sidebarCollapsed ? (
                <p className="mt-3 truncate text-center font-mono text-[11px] text-slate-500">
                  {API_BASE_URL}
                </p>
              ) : null}
            </div>
          </aside>

          {/* Content column */}
          <div className="flex min-w-0 flex-1 flex-col">
            <header className="sticky top-0 z-40 border-b border-line bg-white/80 backdrop-blur">
              <div className="mx-auto flex w-full max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-3 sm:px-6">
                <div className="flex min-w-0 items-center gap-2 text-sm">
                  <span
                    aria-hidden="true"
                    className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-indigo-500 to-violet-600 text-white lg:hidden"
                  >
                    <IconSparkles className="h-4 w-4" />
                  </span>
                  <span className="font-medium text-slate-500">Dashboard</span>
                  <span aria-hidden="true" className="text-slate-400">
                    /
                  </span>
                  <span className="truncate font-semibold text-ink">{breadcrumbTail}</span>
                </div>
                <BackendStatus
                  status={backendStatus}
                  health={health}
                  errorMessage={healthError}
                  lastCheckedAt={lastCheckedAt}
                  onRetry={handleRetryHealth}
                />
              </div>
              {/* Mobile horizontal nav row (< lg sidebar hidden) */}
              <nav
                aria-label="Primary"
                className="flex gap-1 overflow-x-auto px-3 pb-2 lg:hidden"
              >
                {navItems(false, true)}
              </nav>
            </header>

            <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6">
              {historyOpen ? (
                <div className="mb-4 rounded-2xl border border-line bg-surface p-4 shadow-sm">
                  <div className="mb-2 flex items-center justify-between">
                    <h2 className="text-sm font-semibold text-ink">Conversation & Resume History</h2>
                    <button
                      type="button"
                      onClick={() => setHistoryOpen(false)}
                      className="text-xs font-medium text-muted hover:text-ink"
                    >
                      Close
                    </button>
                  </div>
                  {historyItems.length === 0 ? (
                    <p className="text-xs text-muted">No past conversations yet.</p>
                  ) : (
                    <ul className="divide-y divide-line">
                      {historyItems.map((item) => (
                        <li key={item.id} className="flex items-center justify-between gap-2 py-2">
                          <button
                            type="button"
                            onClick={() => {
                              setSelectedProject(item);
                              setSelectedProjectId(item.id);
                              setView('main');
                              setHistoryOpen(false);
                              window.history.pushState(
                                {},
                                '',
                                `?project=${encodeURIComponent(item.id)}`,
                              );
                            }}
                            className="text-left text-sm font-medium text-ink hover:text-accent"
                          >
                            {item.title}
                          </button>
                          <span className="text-xs text-muted">
                            {item.current_resume_version_id ? 'Resume loaded' : 'Empty'}
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ) : null}

              {view === 'settings' ? (
                <Settings
                  status={backendStatus}
                  health={health}
                  errorMessage={healthError}
                  lastCheckedAt={lastCheckedAt}
                  onRetryHealth={handleRetryHealth}
                  theme={theme}
                  onChangeTheme={setTheme}
                />
              ) : selectedProjectId ? (
                selectedProject ? (
                  <Workspace
                    key={selectedProject.id}
                    project={selectedProject}
                    health={health}
                    expandVersionsSignal={versionsSignal}
                    onBack={goToDashboard}
                  />
                ) : (
                  <div className="space-y-3">
                    {projectLoading ? (
                      <p className="animate-pulse text-sm text-muted">Loading project…</p>
                    ) : (
                      <>
                        <p role="alert" className="text-sm text-rose-700">
                          {projectError ?? 'This project could not be loaded.'}
                        </p>
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="button"
                            onClick={() => setProjectRetryNonce((n) => n + 1)}
                            className="min-h-10 rounded-xl border border-line bg-white px-3 py-2 text-sm font-medium text-ink shadow-sm transition hover:-translate-y-px hover:shadow-card"
                          >
                            Retry loading project
                          </button>
                          <button
                            type="button"
                            onClick={goToDashboard}
                            className="min-h-10 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-3 py-2 text-sm font-medium text-white shadow-sm transition hover:-translate-y-px hover:shadow-card"
                          >
                            Back to dashboard
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                )
              ) : (
                <div className="rounded-2xl border border-line bg-surface p-8 text-center text-sm text-muted">
                  Preparing Resume Tuner…
                </div>
              )}
            </main>

            <footer className="border-t border-line bg-white/70">
              <div className="mx-auto flex w-full max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-3 text-xs text-muted sm:px-6">
                <span>Local single-user workspace — no accounts in v1.</span>
                <span>
                  API: <span className="font-mono">{API_BASE_URL}</span> · /api/v1
                </span>
              </div>
            </footer>
          </div>
        </div>
      </div>
    </ToastProvider>
  );
}
