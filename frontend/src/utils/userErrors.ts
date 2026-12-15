import { ApiClientError } from '../services/api';
import { errorCode, errorText } from '../lib/format';

/**
 * Friendly, plain-language mapping of backend error CODES (§9.7) for
 * primary display. The technical code is carried alongside (rendered
 * small/subtle by ErrorBanner) so QA locators and support can still
 * reference it; unmapped codes fall back to the API's own safe message.
 */
export interface FriendlyError {
  message: string;
  code: string | null;
}

const FRIENDLY_MESSAGES: Record<string, string> = {
  RESUME_REQUIRED: 'Upload your resume first, then add the job description.',
  JD_REQUIRED: 'Add a job description to run matching.',
  STALE_RESUME_VERSION:
    'Your resume changed since this suggestion was created. Review the latest version.',
  GEMINI_NOT_CONFIGURED: 'AI assistant is not configured on the server yet.',
  GEMINI_QUOTA_EXCEEDED: 'AI limit reached right now — wait a bit and try again.',
  GEMINI_UPSTREAM_ERROR: 'The AI service hiccuped — please retry.',
  TOKEN_EXPIRED: 'This download link expired — generate again to get a fresh one.',
  TOKEN_INVALID: 'This download link is no longer valid — generate again for a fresh one.',
  CORRUPT_DOCUMENT: 'That file looks damaged or empty — try another copy.',
  EMPTY_RESUME: 'That file looks empty — try a resume with readable text.',
  SCANNED_PDF_UNSUPPORTED:
    'That PDF looks like a scanned image — please upload a text-based PDF or a DOCX.',
  UNSUPPORTED_MEDIA_TYPE: "That file type isn't supported — upload a PDF or DOCX.",
  FILE_TOO_LARGE: 'That file is too large — try a smaller copy (max 10 MB).',
  VALIDATION_ERROR: 'Please check the input and try again.',
  DOCUMENT_GENERATION_FAILED: 'Generation hit a problem — please try again.',
  LIBREOFFICE_UNAVAILABLE:
    'PDF export needs LibreOffice. Install it or configure the backend path, then restart the server.',
};

export function friendlyError(cause: unknown, fallback: string): FriendlyError {
  const code = errorCode(cause);
  const mapped = code ? FRIENDLY_MESSAGES[code] : undefined;
  if (mapped && code) return { message: mapped, code };
  if (cause instanceof ApiClientError) return { message: cause.message, code: cause.code };
  if (cause instanceof Error) return { message: cause.message, code };
  return { message: errorText(cause, fallback), code };
}

export function friendlyErrorText(cause: unknown, fallback: string): string {
  return friendlyError(cause, fallback).message;
}
