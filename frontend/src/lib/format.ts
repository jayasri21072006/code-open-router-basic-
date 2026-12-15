import { ApiClientError } from '../services/api';

/** Display-only formatting helpers (no business logic — AGENTS.md §11 shell rule). */

export function errorText(cause: unknown, fallback: string): string {
  if (cause instanceof ApiClientError) return `${cause.message} (${cause.code})`;
  if (cause instanceof Error) return cause.message;
  return fallback;
}

export function errorCode(cause: unknown): string | null {
  return cause instanceof ApiClientError ? cause.code : null;
}

export function formatDateTime(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString();
}

export function formatBytes(bytes: number | null): string {
  if (bytes === null) return 'unknown size';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Humanise wire enum values for display only; the wire value stays authoritative. */
export function humaniseAction(action: string): string {
  switch (action) {
    case 'replace':
      return 'Replace';
    case 'append':
      return 'Append';
    case 'reorder_emphasis':
      return 'Emphasise';
    default:
      return action;
  }
}

export function humaniseIntent(intent: string | null): string | null {
  if (!intent) return null;
  const labels: Record<string, string> = {
    answer: 'Answer',
    edit_proposal: 'Edit proposal',
    clarification: 'Clarification',
    generate_request: 'Generate request',
  };
  return labels[intent] ?? intent;
}

export function humaniseCreatedBy(createdBy: string): string {
  if (createdBy === 'edit_apply') return 'AI edit applied';
  if (createdBy === 'upload') return 'Upload';
  return createdBy;
}
