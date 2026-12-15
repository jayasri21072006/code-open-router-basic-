/**
 * Shared wire types mirroring ARCHITECTURE.md §9.1 conventions:
 * snake_case keys verbatim, UUID string ids, ISO-8601 UTC timestamps,
 * paginated lists, and the single error envelope.
 */

/** GET /api/v1/health — §9.3. Booleans only; never keys or internals. */
export interface HealthResponse {
  status: string;
  version: string;
  gemini_configured: boolean;
  libreoffice_available: boolean;
}

/** §9.1 list envelope used by every paginated endpoint. */
export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

/** §9.1 error envelope: { "error": { code, message, details? } } */
export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown>;
  };
}

/** Non-fatal, user-actionable notices attached to documents/resumes (§9.4). */
export interface Warning {
  code: string;
  message: string;
}
