/**
 * Typed client for the locked /api/v1 contract (ARCHITECTURE.md §9).
 *
 * This module is the ONLY place that knows URLs, headers, multipart
 * encoding, and SSE framing. Components call these functions; they never
 * call `fetch` ad hoc. There is no business logic here beyond transport:
 * no scoring, no page counting, no Gemini calls, and no API keys — the
 * browser talks only to our own backend at VITE_API_BASE_URL.
 */
import type {
  AnalysisReport,
  ApiErrorBody,
  ApplyProposalRequest,
  ApplyProposalResponse,
  ChatMessage,
  ChatMessageRequest,
  ChatTurn,
  CreateProjectRequest,
  Document,
  EditProposalDetail,
  GeneratedFile,
  GenerationOutcome,
  GenerationRequest,
  HealthResponse,
  JDUploadResponse,
  JdTextRequest,
  PaginatedResponse,
  ParsedJD,
  ParsedResume,
  Project,
  RejectProposalResponse,
  ResumeUploadResponse,
  ResumeVersionSummary,
  RunAnalysisRequest,
  UpdateProjectRequest,
} from '../types';

/**
 * Backend origin from the environment (frontend/.env). Accepts either
 * `http://localhost:8000` (documented form) or the same value with a
 * trailing `/api/v1`, which is stripped so paths are never doubled.
 */
const RAW_BASE_URL: string =
  import.meta.env.VITE_API_BASE_URL?.trim() || window.location.origin;

const trimmed = RAW_BASE_URL.replace(/\/+$/, '');
const API_ORIGIN = trimmed.endsWith('/api/v1')
  ? trimmed.slice(0, -'/api/v1'.length)
  : trimmed;

export const API_BASE_URL = API_ORIGIN;
const API_PREFIX = `${API_ORIGIN}/api/v1`;

/** Resolve a server-returned (possibly relative) URL against the API origin. */
export function resolveApiUrl(pathOrUrl: string | null): string | null {
  if (!pathOrUrl) return null;
  if (/^https?:\/\//i.test(pathOrUrl)) return pathOrUrl;
  if (pathOrUrl.startsWith('/')) return `${API_ORIGIN}${pathOrUrl}`;
  return `${API_PREFIX}/${pathOrUrl}`;
}

/** User-safe error carrying the §9.1 envelope code plus the HTTP status. */
export class ApiClientError extends Error {
  readonly code: string;
  readonly status: number;
  readonly details?: Record<string, unknown>;

  constructor(code: string, message: string, status: number, details?: Record<string, unknown>) {
    super(message);
    this.name = 'ApiClientError';
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

interface PaginationOptions {
  limit?: number;
  offset?: number;
  signal?: AbortSignal;
}

function pageQuery(options?: PaginationOptions): string {
  const params = new URLSearchParams();
  if (options?.limit !== undefined) params.set('limit', String(options.limit));
  if (options?.offset !== undefined) params.set('offset', String(options.offset));
  const query = params.toString();
  return query ? `?${query}` : '';
}

async function toApiError(response: Response): Promise<ApiClientError> {
  let body: unknown = null;
  try {
    body = (await response.json()) as unknown;
  } catch {
    body = null;
  }
  const envelope = body as ApiErrorBody | null;
  if (envelope?.error?.code && envelope?.error?.message) {
    return new ApiClientError(
      envelope.error.code,
      envelope.error.message,
      response.status,
      envelope.error.details,
    );
  }
  return new ApiClientError(
    `HTTP_${response.status}`,
    `Request failed (${response.status} ${response.statusText}). Please try again.`,
    response.status,
  );
}

interface RequestOptions {
  method?: string;
  body?: unknown;
  formData?: FormData;
  signal?: AbortSignal;
  accept?: string;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = {};
  let body: BodyInit | undefined;

  if (options.formData) {
    // Multipart uploads: the browser sets the boundary Content-Type itself.
    body = options.formData;
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(options.body);
  }
  if (options.accept) headers.Accept = options.accept;

  let response: Response;
  try {
    response = await fetch(`${API_PREFIX}${path}`, {
      method: options.method ?? 'GET',
      headers,
      body,
      signal: options.signal,
    });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === 'AbortError') throw cause;
    throw new ApiClientError(
      'NETWORK_ERROR',
      `Could not reach the backend at ${API_ORIGIN}. Is the API server running?`,
      0,
    );
  }

  if (!response.ok) throw await toApiError(response);
  if (response.status === 204) return undefined as T;

  return (await response.json()) as T;
}

/* ------------------------------------------------------------------ */
/* Health (§9.2 #1, §9.3)                                              */
/* ------------------------------------------------------------------ */

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return request<HealthResponse>('/health', { signal });
}

/* ------------------------------------------------------------------ */
/* Projects (§9.2 #2–6, §9.3)                                          */
/* ------------------------------------------------------------------ */

export function createProject(
  body: CreateProjectRequest = {},
): Promise<Project> {
  return request<Project>('/projects', { method: 'POST', body });
}

export function listProjects(
  options: PaginationOptions = {},
): Promise<PaginatedResponse<Project>> {
  return request<PaginatedResponse<Project>>(`/projects${pageQuery(options)}`, {
    signal: options.signal,
  });
}

export function getProject(
  projectId: string,
  signal?: AbortSignal,
): Promise<Project> {
  return request<Project>(`/projects/${encodeURIComponent(projectId)}`, { signal });
}

export function updateProject(
  projectId: string,
  body: UpdateProjectRequest,
): Promise<Project> {
  return request<Project>(`/projects/${encodeURIComponent(projectId)}`, {
    method: 'PATCH',
    body,
  });
}

export function deleteProject(projectId: string): Promise<void> {
  return request<void>(`/projects/${encodeURIComponent(projectId)}`, {
    method: 'DELETE',
  });
}

/* ------------------------------------------------------------------ */
/* Documents, resume, JD (§9.2 #7–15, §9.4)                            */
/* ------------------------------------------------------------------ */

function uploadForm(file: File): FormData {
  const form = new FormData();
  form.append('file', file);
  return form;
}

export function uploadResume(
  projectId: string,
  file: File,
): Promise<ResumeUploadResponse> {
  return request<ResumeUploadResponse>(
    `/projects/${encodeURIComponent(projectId)}/documents/resume`,
    { method: 'POST', formData: uploadForm(file) },
  );
}

export function uploadJdFile(
  projectId: string,
  file: File,
): Promise<JDUploadResponse> {
  return request<JDUploadResponse>(
    `/projects/${encodeURIComponent(projectId)}/documents/jd`,
    { method: 'POST', formData: uploadForm(file) },
  );
}

export function submitJdText(
  projectId: string,
  body: JdTextRequest,
): Promise<JDUploadResponse> {
  return request<JDUploadResponse>(
    `/projects/${encodeURIComponent(projectId)}/jd/text`,
    { method: 'POST', body },
  );
}

/**
 * GET …/jd (Task 10.1 additive): the active JD's parsed view, so the JD
 * panel repopulates after a refresh. A project with no JD answers
 * 404 JD_NOT_FOUND — typed here as the honest `null` empty state.
 */
export async function getProjectJd(
  projectId: string,
  signal?: AbortSignal,
): Promise<ParsedJD | null> {
  try {
    return await request<ParsedJD>(`/projects/${encodeURIComponent(projectId)}/jd`, {
      signal,
    });
  } catch (cause) {
    if (cause instanceof ApiClientError && cause.code === 'JD_NOT_FOUND') return null;
    throw cause;
  }
}

export function listDocuments(
  projectId: string,
  options: PaginationOptions = {},
): Promise<PaginatedResponse<Document>> {
  return request<PaginatedResponse<Document>>(
    `/projects/${encodeURIComponent(projectId)}/documents${pageQuery(options)}`,
    { signal: options.signal },
  );
}

export function getDocument(
  projectId: string,
  documentId: string,
  signal?: AbortSignal,
): Promise<Document> {
  return request<Document>(
    `/projects/${encodeURIComponent(projectId)}/documents/${encodeURIComponent(documentId)}`,
    { signal },
  );
}

export function deleteDocument(
  projectId: string,
  documentId: string,
): Promise<void> {
  return request<void>(
    `/projects/${encodeURIComponent(projectId)}/documents/${encodeURIComponent(documentId)}`,
    { method: 'DELETE' },
  );
}

export function getCurrentResume(
  projectId: string,
  signal?: AbortSignal,
): Promise<ParsedResume> {
  return request<ParsedResume>(
    `/projects/${encodeURIComponent(projectId)}/resume`,
    { signal },
  );
}

export function listResumeVersions(
  projectId: string,
  options: PaginationOptions = {},
): Promise<PaginatedResponse<ResumeVersionSummary>> {
  return request<PaginatedResponse<ResumeVersionSummary>>(
    `/projects/${encodeURIComponent(projectId)}/resume/versions${pageQuery(options)}`,
    { signal: options.signal },
  );
}

export function getResumeVersion(
  projectId: string,
  versionId: string,
  signal?: AbortSignal,
): Promise<ParsedResume> {
  return request<ParsedResume>(
    `/projects/${encodeURIComponent(projectId)}/resume/versions/${encodeURIComponent(versionId)}`,
    { signal },
  );
}

/* ------------------------------------------------------------------ */
/* Analysis (§9.2 #16–18, §9.4)                                        */
/* ------------------------------------------------------------------ */

export function runAnalysis(
  projectId: string,
  body: RunAnalysisRequest = {},
): Promise<AnalysisReport> {
  return request<AnalysisReport>(
    `/projects/${encodeURIComponent(projectId)}/analysis`,
    { method: 'POST', body },
  );
}

export function getLatestAnalysis(
  projectId: string,
  signal?: AbortSignal,
): Promise<AnalysisReport> {
  return request<AnalysisReport>(
    `/projects/${encodeURIComponent(projectId)}/analysis/latest`,
    { signal },
  );
}

export function listAnalysis(
  projectId: string,
  options: PaginationOptions = {},
): Promise<PaginatedResponse<AnalysisReport>> {
  return request<PaginatedResponse<AnalysisReport>>(
    `/projects/${encodeURIComponent(projectId)}/analysis${pageQuery(options)}`,
    { signal: options.signal },
  );
}

/* ------------------------------------------------------------------ */
/* Chat + SSE (§9.2 #19–22, §9.5)                                      */
/* ------------------------------------------------------------------ */

export function getChatHistory(
  projectId: string,
  options: PaginationOptions = {},
): Promise<PaginatedResponse<ChatMessage>> {
  return request<PaginatedResponse<ChatMessage>>(
    `/projects/${encodeURIComponent(projectId)}/chat/messages${pageQuery(options)}`,
    { signal: options.signal },
  );
}

/** JSON-mode chat turn (default). Never applies edits or generates files. */
export function sendChatMessage(
  projectId: string,
  body: ChatMessageRequest,
): Promise<ChatTurn> {
  return request<ChatTurn>(
    `/projects/${encodeURIComponent(projectId)}/chat/messages`,
    { method: 'POST', body },
  );
}

export interface StreamChatCallbacks {
  /** Called for each SSE `token` event with its `delta` text. */
  onToken?: (delta: string) => void;
  signal?: AbortSignal;
}

/**
 * SSE-mode chat turn (§9.5): consumes `token` events incrementally, then
 * resolves with the full ChatTurnResponse from the `done` event.
 * Pre-stream failures (e.g. 503 GEMINI_NOT_CONFIGURED) arrive as the
 * normal error envelope and reject before any token is emitted.
 */
export async function streamChatMessage(
  projectId: string,
  body: ChatMessageRequest,
  callbacks: StreamChatCallbacks = {},
): Promise<ChatTurn> {
  const path = `/projects/${encodeURIComponent(projectId)}/chat/messages?stream=true`;
  let response: Response;
  try {
    response = await fetch(`${API_PREFIX}${path}`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
      },
      body: JSON.stringify(body),
      signal: callbacks.signal,
    });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === 'AbortError') throw cause;
    throw new ApiClientError(
      'NETWORK_ERROR',
      `Could not reach the backend at ${API_ORIGIN}. Is the API server running?`,
      0,
    );
  }

  if (!response.ok) throw await toApiError(response);
  if (!response.body) {
    throw new ApiClientError(
      'STREAM_UNAVAILABLE',
      'The chat stream was unavailable. Please try again.',
      response.status,
    );
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let doneTurn: ChatTurn | null = null;

  const handleBlock = (block: string): void => {
    let eventName = 'message';
    const dataLines: string[] = [];
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) eventName = line.slice(6).trim();
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
    }
    const data = dataLines.join('\n');
    if (!data || data === '[DONE]') return;

    let parsed: unknown;
    try {
      parsed = JSON.parse(data) as unknown;
    } catch {
      return; // Ignore malformed keep-alive frames; `done` remains authoritative.
    }

    if (eventName === 'token') {
      const delta = (parsed as { delta?: unknown }).delta;
      if (typeof delta === 'string') callbacks.onToken?.(delta);
    } else if (eventName === 'done') {
      doneTurn = parsed as ChatTurn;
    } else if (eventName === 'error') {
      const envelope = parsed as ApiErrorBody | null;
      if (envelope?.error?.code && envelope.error.message) {
        throw new ApiClientError(
          envelope.error.code,
          envelope.error.message,
          response.status,
          envelope.error.details,
        );
      }
      throw new ApiClientError(
        'STREAM_ERROR',
        'The assistant stream failed. Please try again.',
        response.status,
      );
    }
  };

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    // SSE framing uses CRLF or LF blank lines; JSON payloads escape their
    // own newlines, so normalising CRLF here cannot corrupt payload text.
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
    let separatorIndex = buffer.indexOf('\n\n');
    while (separatorIndex >= 0) {
      handleBlock(buffer.slice(0, separatorIndex));
      buffer = buffer.slice(separatorIndex + 2);
      separatorIndex = buffer.indexOf('\n\n');
    }
  }
  buffer += decoder.decode().replace(/\r\n/g, '\n');
  if (buffer.trim()) handleBlock(buffer);

  if (!doneTurn) {
    throw new ApiClientError(
      'STREAM_INCOMPLETE',
      'The assistant stream ended before the final reply arrived. Please try again.',
      response.status,
    );
  }
  return doneTurn;
}

/**
 * GET …/chat/edit-plans/{proposal_id} (Task 10.1 additive): full persisted
 * proposal detail for re-rendering historical cards after a refresh.
 * 404 PROPOSAL_NOT_FOUND propagates as ApiClientError for per-card notes.
 */
export function getEditProposal(
  projectId: string,
  proposalId: string,
  signal?: AbortSignal,
): Promise<EditProposalDetail> {
  return request<EditProposalDetail>(
    `/projects/${encodeURIComponent(projectId)}/chat/edit-plans/${encodeURIComponent(proposalId)}`,
    { signal },
  );
}

export function applyEditProposal(
  projectId: string,
  proposalId: string,
  body: ApplyProposalRequest = {},
): Promise<ApplyProposalResponse> {
  return request<ApplyProposalResponse>(
    `/projects/${encodeURIComponent(projectId)}/chat/edit-plans/${encodeURIComponent(proposalId)}/apply`,
    { method: 'POST', body },
  );
}

export function rejectEditProposal(
  projectId: string,
  proposalId: string,
): Promise<RejectProposalResponse> {
  return request<RejectProposalResponse>(
    `/projects/${encodeURIComponent(projectId)}/chat/edit-plans/${encodeURIComponent(proposalId)}/reject`,
    { method: 'POST', body: {} },
  );
}

/* ------------------------------------------------------------------ */
/* Generation, preview, downloads (§9.2 #23–27, §9.6)                  */
/* ------------------------------------------------------------------ */

export function generateResume(
  projectId: string,
  body: GenerationRequest = {},
): Promise<GenerationOutcome> {
  return request<GenerationOutcome>(
    `/projects/${encodeURIComponent(projectId)}/generation`,
    { method: 'POST', body },
  );
}

export function listGeneratedFiles(
  projectId: string,
  options: PaginationOptions = {},
): Promise<PaginatedResponse<GeneratedFile>> {
  return request<PaginatedResponse<GeneratedFile>>(
    `/projects/${encodeURIComponent(projectId)}/generated-files${pageQuery(options)}`,
    { signal: options.signal },
  );
}

export function getGeneratedFile(
  projectId: string,
  fileId: string,
  signal?: AbortSignal,
): Promise<GeneratedFile> {
  return request<GeneratedFile>(
    `/projects/${encodeURIComponent(projectId)}/generated-files/${encodeURIComponent(fileId)}`,
    { signal },
  );
}

/**
 * Absolute download URL for a generated file, or null when the server
 * issued none (expired token / needs_input outcome). The URL already
 * carries the short-lived per-file token (§9.6) — use it as an anchor
 * href; never fabricate one client-side.
 */
export function downloadUrlFor(file: GeneratedFile): string | null {
  return resolveApiUrl(file.download_url);
}

/** Absolute inline-preview URL (PDF only, same artifact as the download). */
export function previewUrlFor(file: GeneratedFile): string | null {
  return resolveApiUrl(file.preview_url);
}

/** Grouped client for component convenience: `api.getHealth()`, etc. */
export const api = {
  getHealth,
  createProject,
  listProjects,
  getProject,
  updateProject,
  deleteProject,
  uploadResume,
  uploadJdFile,
  submitJdText,
  getProjectJd,
  listDocuments,
  getDocument,
  deleteDocument,
  getCurrentResume,
  listResumeVersions,
  getResumeVersion,
  runAnalysis,
  getLatestAnalysis,
  listAnalysis,
  getChatHistory,
  sendChatMessage,
  streamChatMessage,
  getEditProposal,
  applyEditProposal,
  rejectEditProposal,
  generateResume,
  listGeneratedFiles,
  getGeneratedFile,
  downloadUrlFor,
  previewUrlFor,
  resolveApiUrl,
  API_BASE_URL,
} as const;
