"""Validated, UUID-named file storage for uploads (ARCHITECTURE.md §6.5).

Hard rules implemented here:
- Allowlist by kind (resume: pdf/docx; JD: pdf/docx/txt), validated against
  extension + declared content-type + magic bytes (PDF header, DOCX zip
  structure, UTF-8 text for .txt).
- Size cap enforced *while streaming* (chunks, never whole-file in memory);
  partial files are deleted on any failure.
- Files are written to ``storage/uploads/<project_id>/<uuid>.<ext>`` — the
  client filename is display metadata only and never becomes a path.
- Uploaded files are data: never executed, never opened by filename-based
  shell commands. DOCX validation only reads the zip namelist.
- Originals are immutable once accepted; nothing here mutates them.

Task 02 validates and stores only — text extraction/parsing is Task 03 and
does not happen here (beyond the byte-level magic/UTF-8 checks above).
"""

from __future__ import annotations

import codecs
import hashlib
import logging
import os
import re
import shutil
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from backend.utils.errors import (
    CorruptDocumentError,
    FileTooLargeError,
    InvalidFileError,
    UnsupportedMediaTypeError,
)

logger = logging.getLogger(__name__)

_CHUNK_SIZE = 64 * 1024

_PDF_MAGIC = b"%PDF-"
_DOCX_MAGIC = b"PK\x03\x04"
_OCTET_STREAM = "application/octet-stream"

# kind -> extension -> canonical media type
_ALLOWED: dict[str, dict[str, str]] = {
    "resume": {
        "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    },
    "jd": {
        "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "txt": "text/plain",
    },
}

_KIND_LABEL = {"resume": "resume", "jd": "job description"}
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


@dataclass(frozen=True)
class StoredUpload:
    """Result of a successful validated upload (internal; paths stay server-side)."""

    stored_path: str  # relative, posix: uploads/<project_id>/<uuid>.<ext>
    original_filename: str
    media_type: str  # canonical, validated type for the extension
    extension: str  # without dot
    size_bytes: int
    sha256: str


def sanitize_display_filename(filename: str | None) -> str:
    """Client filename kept as display metadata only (basename, capped)."""
    if not filename:
        return "upload"
    name = Path(filename.replace("\\", "/")).name
    name = "".join(ch for ch in name if ch >= " " and ch != "\x7f").strip()
    return (name or "upload")[:255]


def _normalized_content_type(content_type: str | None) -> str:
    if not content_type:
        return ""
    return content_type.split(";")[0].strip().lower()


class FileStorage:
    """Stores uploads under ``<storage_dir>/uploads/<project_id>/``."""

    def __init__(self, storage_dir: Path, max_upload_bytes: int) -> None:
        self.storage_dir = Path(storage_dir)
        self.uploads_dir = self.storage_dir / "uploads"
        self.generated_dir = self.storage_dir / "generated"
        self.max_upload_bytes = max_upload_bytes

    # -- paths ---------------------------------------------------------------

    def absolute_path(self, stored_path: str) -> Path:
        """Resolve a DB ``stored_path`` (relative, server-generated) to disk."""
        resolved = self._resolve_within_storage(stored_path)
        if resolved is None:
            raise ValueError("Stored path is outside the storage directory.")
        return resolved

    def project_generated_dir(self, project_id: str) -> Path:
        """``storage/generated/<project_id>/`` (created), for generation outputs."""
        if not _UUID_RE.match(project_id or ""):
            raise ValueError("Invalid project id for storage path.")
        path = self.generated_dir / project_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def project_versions_dir(self, project_id: str) -> Path:
        """``storage/generated/<project_id>/versions/`` (created), for apply working copies."""
        path = self.project_generated_dir(project_id) / "versions"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @staticmethod
    def sha256_file(path: Path) -> str:
        """Streaming SHA-256 of a stored file (same scheme as upload hashing)."""
        digest = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(_CHUNK_SIZE), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def project_upload_dir(self, project_id: str) -> Path:
        if not _UUID_RE.match(project_id or ""):
            # Project ids are server-generated UUIDs; anything else is not a
            # real project and must never become a path segment.
            raise ValueError("Invalid project id for storage path.")
        return self.uploads_dir / project_id

    def _resolve_within_storage(self, relative_path: str) -> Path | None:
        candidate = (self.storage_dir / relative_path).resolve()
        root = self.storage_dir.resolve()
        if candidate != root and root not in candidate.parents:
            logger.warning("Refusing storage path outside storage dir: %s", relative_path)
            return None
        return candidate

    # -- upload ----------------------------------------------------------------

    def save_upload(
        self,
        *,
        project_id: str,
        kind: str,
        filename: str | None,
        content_type: str | None,
        stream: BinaryIO,
    ) -> StoredUpload:
        allowed = _ALLOWED[kind]
        label = _KIND_LABEL[kind]

        if not filename:
            raise InvalidFileError("Please choose a file to upload.")
        extension = Path(filename.rsplit("/", 1)[-1].replace("\\", "/")).suffix.lower().lstrip(".")
        if extension not in allowed:
            raise UnsupportedMediaTypeError(
                f"Please upload your {label} as a PDF or DOCX file."
                if kind == "resume"
                else "Please upload a job description as a PDF, DOCX, or TXT file.",
                details={"allowed_extensions": sorted(allowed)},
            )
        canonical_type = allowed[extension]
        declared = _normalized_content_type(content_type)
        # An *informative* declared type must match the extension. Generic
        # octet-stream / missing types are uninformative (e.g. some HTTP
        # clients) — the magic-byte check below is then authoritative.
        if declared and declared != _OCTET_STREAM and declared != canonical_type:
            raise UnsupportedMediaTypeError(
                "This file's type does not match its extension. Please upload the original file again.",
                details={"allowed_extensions": sorted(allowed)},
            )

        display_name = sanitize_display_filename(filename)
        project_dir = self.project_upload_dir(project_id)
        project_dir.mkdir(parents=True, exist_ok=True)
        stored_name = f"{uuid.uuid4()}.{extension}"
        tmp_path = project_dir / f".tmp-{uuid.uuid4()}.part"
        final_path = project_dir / stored_name

        sha256 = hashlib.sha256()
        size = 0
        header = bytearray()
        txt_decoder = codecs.getincrementaldecoder("utf-8")() if extension == "txt" else None
        try:
            with open(tmp_path, "wb") as out:
                while True:
                    chunk = stream.read(_CHUNK_SIZE)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > self.max_upload_bytes:
                        raise FileTooLargeError(
                            "This file is too large to upload.",
                            details={
                                "max_upload_mb": self.max_upload_bytes // (1024 * 1024),
                                "limit_bytes": self.max_upload_bytes,
                            },
                        )
                    sha256.update(chunk)
                    if len(header) < 8:
                        header.extend(chunk[: 8 - len(header)])
                    if txt_decoder is not None:
                        if b"\x00" in chunk:
                            raise UnsupportedMediaTypeError(
                                "This text file does not look like plain UTF-8 text.",
                                details={"allowed_extensions": sorted(allowed)},
                            )
                        try:
                            txt_decoder.decode(chunk)
                        except UnicodeDecodeError:
                            raise UnsupportedMediaTypeError(
                                "This text file must be encoded in UTF-8.",
                                details={"allowed_extensions": sorted(allowed)},
                            ) from None
                    out.write(chunk)

            if size == 0:
                raise InvalidFileError(
                    "This file is empty. Please upload a file with content."
                )

            if extension == "pdf":
                if bytes(header[:5]) != _PDF_MAGIC:
                    raise UnsupportedMediaTypeError(
                        "This file does not appear to be a PDF. Please upload the original PDF file.",
                        details={"allowed_extensions": sorted(allowed)},
                    )
            elif extension == "docx":
                if bytes(header[:4]) != _DOCX_MAGIC:
                    raise UnsupportedMediaTypeError(
                        "This file does not appear to be a DOCX document. Please upload the original DOCX file.",
                        details={"allowed_extensions": sorted(allowed)},
                    )
                self._validate_docx_zip(tmp_path)
            elif extension == "txt" and txt_decoder is not None:
                try:
                    txt_decoder.decode(b"", final=True)
                except UnicodeDecodeError:
                    raise UnsupportedMediaTypeError(
                        "This text file must be encoded in UTF-8.",
                        details={"allowed_extensions": sorted(allowed)},
                    ) from None

            os.replace(tmp_path, final_path)
        except BaseException:
            # Never leave partial/quarantined files behind.
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("Failed to remove partial upload temp file.", exc_info=True)
            raise

        stored_path = f"uploads/{project_id}/{stored_name}"
        return StoredUpload(
            stored_path=stored_path,
            original_filename=display_name,
            media_type=canonical_type,
            extension=extension,
            size_bytes=size,
            sha256=sha256.hexdigest(),
        )

    @staticmethod
    def _validate_docx_zip(path: Path) -> None:
        """A .docx is a zip containing word/document.xml. Namelist only."""
        try:
            with zipfile.ZipFile(path) as zf:
                names = zf.namelist()
        except zipfile.BadZipFile:
            raise CorruptDocumentError(
                "This DOCX file appears to be corrupted and could not be read."
            ) from None
        if "word/document.xml" not in names:
            raise UnsupportedMediaTypeError(
                "This file does not appear to be a DOCX document. Please upload the original DOCX file."
            )

    # -- deletion --------------------------------------------------------------

    def remove_document_file(self, stored_path: str | None) -> None:
        if not stored_path:
            return
        target = self._resolve_within_storage(stored_path)
        if target is None:
            return
        # Windows: a parser may still hold the file open on an error path
        # (e.g. PyMuPDF not closed after a corrupt-PDF exception), which
        # makes unlink fail with PermissionError until handles are GC'd.
        # Collect + retry briefly instead of silently leaving the file.
        import gc
        import time

        for attempt in range(5):
            gc.collect()
            try:
                target.unlink(missing_ok=True)
                return
            except OSError:
                if attempt == 4:
                    logger.warning("Failed to delete stored document file.", exc_info=True)
                else:
                    time.sleep(0.05)

    def remove_project_files(self, project_id: str) -> None:
        """Remove a project's upload + generated folders (project delete)."""
        if not _UUID_RE.match(project_id or ""):
            logger.warning("Skipping project file cleanup for non-UUID id.")
            return
        for base in (self.uploads_dir, self.generated_dir):
            target = base / project_id
            try:
                shutil.rmtree(target, ignore_errors=True)
            except OSError:
                logger.warning("Failed to remove project storage folder.", exc_info=True)
