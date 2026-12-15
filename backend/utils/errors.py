"""Typed application errors mapped to the locked §9.7 error envelope.

Every API error is returned as::

    { "error": { "code": "...", "message": "...", "details": {} } }

Messages are user-safe: they never contain stack traces, filesystem paths,
SQL, document text, or secrets. ``details`` carries only safe, actionable
data (e.g. the upload size limit for ``FILE_TOO_LARGE``).
"""

from __future__ import annotations


class AppError(Exception):
    """Base class for all user-facing API errors."""

    status_code: int = 500
    code: str = "INTERNAL_ERROR"
    default_message: str = "Something went wrong. Please try again."

    def __init__(
        self,
        message: str | None = None,
        *,
        details: dict | None = None,
        status_code: int | None = None,
        code: str | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.details: dict = details or {}
        if status_code is not None:
            self.status_code = status_code
        if code is not None:
            self.code = code
        super().__init__(self.message)

    def to_envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


# --- 400 ---------------------------------------------------------------------


class InvalidFileError(AppError):
    status_code = 400
    code = "INVALID_FILE"
    default_message = "The uploaded file is empty or could not be read."


# --- 404 ---------------------------------------------------------------------


class ProjectNotFoundError(AppError):
    status_code = 404
    code = "PROJECT_NOT_FOUND"
    default_message = "This project does not exist."


class DocumentNotFoundError(AppError):
    status_code = 404
    code = "DOCUMENT_NOT_FOUND"
    default_message = "This document does not exist."


class ResumeVersionNotFoundError(AppError):
    status_code = 404
    code = "RESUME_VERSION_NOT_FOUND"
    default_message = "This resume version does not exist."


class AnalysisNotFoundError(AppError):
    status_code = 404
    code = "ANALYSIS_NOT_FOUND"
    default_message = "No analysis has been run for this project yet."


class ProposalNotFoundError(AppError):
    status_code = 404
    code = "PROPOSAL_NOT_FOUND"
    default_message = "This proposed change does not exist."


class GeneratedFileNotFoundError(AppError):
    status_code = 404
    code = "GENERATED_FILE_NOT_FOUND"
    default_message = "This generated file does not exist."


class JdNotFoundError(AppError):
    """Additive code (Task 10.1, beyond locked §9.7): no active JD on project."""

    status_code = 404
    code = "JD_NOT_FOUND"
    default_message = "This project has no job description yet."


# --- 409 (state prerequisites; raised by later-phase endpoints) --------------


class ConflictError(AppError):
    status_code = 409
    code = "CONFLICT"
    default_message = "This action cannot be completed yet."


class ResumeRequiredError(ConflictError):
    code = "RESUME_REQUIRED"
    default_message = "Upload a resume first."


class JdRequiredError(ConflictError):
    code = "JD_REQUIRED"
    default_message = "Add a job description first."


class ProposalNotApplicableError(ConflictError):
    code = "PROPOSAL_NOT_APPLICABLE"
    default_message = "This proposed change can no longer be applied."


class StaleResumeVersionError(ConflictError):
    code = "STALE_RESUME_VERSION"
    default_message = (
        "Your resume has changed since this proposal was made. "
        "Please ask the assistant for fresh suggestions."
    )


class PreviewPdfOnlyError(ConflictError):
    code = "PREVIEW_PDF_ONLY"
    default_message = "Only the PDF version can be previewed. Please download it instead."


# --- 413 / 415 / 422 ----------------------------------------------------------


class FileTooLargeError(AppError):
    status_code = 413
    code = "FILE_TOO_LARGE"
    default_message = "The file is too large."


class UnsupportedMediaTypeError(AppError):
    status_code = 415
    code = "UNSUPPORTED_MEDIA_TYPE"
    default_message = "This file type is not supported."


class AppValidationError(AppError):
    status_code = 422
    code = "VALIDATION_ERROR"
    default_message = "Some input was invalid. Please check and try again."


class CorruptDocumentError(AppError):
    """Raised when a file with a valid header cannot be read as its type.

    Parsing (Task 03) is where most corrupt documents are detected; Task 02
    uses this for structurally unreadable DOCX (zip) uploads. Password-
    protected PDFs also map here (422 CORRUPT_DOCUMENT) with a specific
    message — layout_preserver's suggested integration mapping; the locked
    §9.7 set has no ENCRYPTED_PDF code.
    """

    status_code = 422
    code = "CORRUPT_DOCUMENT"
    default_message = "This document appears to be corrupted and could not be read."


class EmptyResumeError(AppError):
    status_code = 422
    code = "EMPTY_RESUME"
    default_message = "This resume appears to be empty. Please upload a resume with content."


class ScannedPdfUnsupportedError(AppError):
    status_code = 422
    code = "SCANNED_PDF_UNSUPPORTED"
    default_message = (
        "This PDF appears to be scanned images with no readable text. "
        "Please upload a text-based PDF (or a DOCX)."
    )


# --- 403 / 410 (download tokens, §9.6) ------------------------------------------


class TokenInvalidError(AppError):
    status_code = 403
    code = "TOKEN_INVALID"
    default_message = "This download link is invalid. Please generate the resume again."


class TokenExpiredError(AppError):
    status_code = 410
    code = "TOKEN_EXPIRED"
    default_message = "This download link has expired. Please generate the resume again."


# --- Gemini (chat path, §9.7) ----------------------------------------------------


class GeminiNotConfiguredError(AppError):
    status_code = 503
    code = "GEMINI_NOT_CONFIGURED"
    default_message = "AI chat is not configured on the server."


class GeminiQuotaExceededError(AppError):
    status_code = 429
    code = "GEMINI_QUOTA_EXCEEDED"
    default_message = "The AI service is busy right now. Please try again in a moment."


class GeminiUpstreamError(AppError):
    status_code = 502
    code = "GEMINI_UPSTREAM_ERROR"
    default_message = "The AI service is temporarily unavailable. Please try again in a moment."


# --- 500 ---------------------------------------------------------------------


class DocumentGenerationFailedError(AppError):
    status_code = 500
    code = "DOCUMENT_GENERATION_FAILED"
    default_message = "The final resume could not be generated. Please try again."


class DocumentRendererUnavailableError(AppError):
    status_code = 503
    code = "LIBREOFFICE_UNAVAILABLE"
    default_message = (
        "LibreOffice is required to render the PDF from the final DOCX and "
        "verify pagination. Install it or configure LIBREOFFICE_PATH."
    )


class InternalError(AppError):
    status_code = 500
    code = "INTERNAL_ERROR"
    default_message = "Something went wrong. Please try again."
