import Panel, { IconChip } from '../components/Panel';
import BackendStatus from '../components/BackendStatus';
import type { BackendStatusValue } from '../components/BackendStatus';
import { IconSettings } from '../components/icons';
import type { HealthResponse } from '../types';

interface SettingsProps {
  status: BackendStatusValue;
  health: HealthResponse | null;
  errorMessage: string | null;
  lastCheckedAt: number | null;
  onRetryHealth: () => void;
  theme: 'light' | 'dark';
  onChangeTheme: (theme: 'light' | 'dark') => void;
}

export default function Settings({
  status,
  health,
  errorMessage,
  lastCheckedAt,
  onRetryHealth,
  theme,
  onChangeTheme,
}: SettingsProps) {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink">Settings</h1>
        <p className="mt-1 max-w-2xl text-sm leading-relaxed text-muted">
          Customize your workspace appearance and check service status.
        </p>
      </div>

      <Panel
        title="Appearance"
        description="Switch between Light (white) and Dark color themes."
      >
        <div className="inline-flex rounded-xl border border-line bg-paper p-1 text-sm font-medium">
          <button
            type="button"
            onClick={() => onChangeTheme('light')}
            className={`rounded-lg px-4 py-1.5 transition ${
              theme === 'light'
                ? 'bg-surface text-ink shadow-sm'
                : 'text-muted hover:text-ink'
            }`}
          >
            Light (White)
          </button>
          <button
            type="button"
            onClick={() => onChangeTheme('dark')}
            className={`rounded-lg px-4 py-1.5 transition ${
              theme === 'dark'
                ? 'bg-surface text-ink shadow-sm'
                : 'text-muted hover:text-ink'
            }`}
          >
            Dark
          </button>
        </div>
      </Panel>

      <Panel
        title="Service Status"
        description="Live connection status for AI resume tailoring and document export."
        icon={
          <IconChip className="bg-gradient-to-br from-slate-700 to-slate-900">
            <IconSettings className="h-[18px] w-[18px]" />
          </IconChip>
        }
      >
        <BackendStatus
          status={status}
          health={health}
          errorMessage={errorMessage}
          lastCheckedAt={lastCheckedAt}
          onRetry={onRetryHealth}
        />
      </Panel>
    </div>
  );
}
