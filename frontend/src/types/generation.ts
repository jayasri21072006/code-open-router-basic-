import type { Warning } from './api';

/**
 * GenerationResponse — ARCHITECTURE.md §9.6.
 * A 201 outcome is data, not an HTTP error: `needs_input` means the
 * frontend must surface the required user action (accept an unverified
 * DOCX page count, or shorten content via chat) instead of downloading.
 */

export type GeneratedFileFormat = 'pdf' | 'docx';
export type FileValidationStatus = 'passed' | 'unverified';
export type GenerationStatus = 'succeeded' | 'needs_input';
export type GenerationValidationStatus = 'passed' | 'unverified' | 'failed';
export type RequiredUserAction = 'accept_unverified' | 'shorten_content';

/**
 * One entry of `files[]` (§9.6). URLs are null once expired/absent.
 * Backend note: list/get (#24/#25) ALWAYS return null URLs — raw tokens
 * exist only in the POST /generation issuance response.
 */
export interface GeneratedFile {
  id: string;
  format: GeneratedFileFormat;
  media_type: string;
  size_bytes: number;
  page_count: number | null;
  validation_status: FileValidationStatus;
  download_url: string | null;
  /** PDF only; null for DOCX and once the token has expired. */
  preview_url: string | null;
  expires_at: string | null;
}

export interface OverflowSection {
  section_type: string | null;
  heading: string | null;
  word_count: number;
}

export interface GenerationOverflow {
  message: string;
  longest_sections: OverflowSection[];
}

export interface GenerationOutcome {
  id: string;
  project_id: string;
  resume_version_id: string;
  status: GenerationStatus;
  validation_status: GenerationValidationStatus;
  required_user_action: RequiredUserAction | null;
  files: GeneratedFile[];
  overflow: GenerationOverflow | null;
  warnings: Warning[];
  created_at: string;
}

/** POST …/generation request (§9.6). Readability floors are server-side only. */
export interface GenerationRequest {
  resume_version_id?: string;
  allow_unverified?: boolean;
}
