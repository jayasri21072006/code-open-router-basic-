"""Upload security + error contract (AGENTS.md §9/§12, ARCH §9.7):
bad extension, magic mismatch, oversize, corrupt, blank/scanned and empty
uploads must fail with the locked codes and register nothing; cross-project
ids are 404; download-token tampering is 403.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from tests.conftest import (
    build_blank_scanned_pdf,
    build_corrupt_pdf,
    create_project,
    upload_resume,
)

API = "/api/v1"
DOCX_MEDIA = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _upload(client, pid: str, filename: str, data: bytes, media: str):
    return client.post(
        f"{API}/projects/{pid}/documents/resume",
        files={"file": (filename, io.BytesIO(data), media)},
    )


def _assert_nothing_registered(client, pid: str) -> None:
    docs = client.get(f"{API}/projects/{pid}/documents")
    assert docs.status_code == 200
    assert docs.json()["total"] == 0
    resume = client.get(f"{API}/projects/{pid}/resume")
    assert resume.status_code == 409
    assert resume.json()["error"]["code"] == "RESUME_REQUIRED"


def test_bad_extension_rejected(client):
    pid = create_project(client, "sec-ext")["id"]
    resp = _upload(client, pid, "resume.txt", b"hello world", "text/plain")
    assert resp.status_code == 415
    assert resp.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"
    _assert_nothing_registered(client, pid)


def test_magic_mismatch_rejected(client):
    pid = create_project(client, "sec-magic")["id"]
    resp = _upload(client, pid, "resume.pdf", b"not a pdf at all", "application/pdf")
    assert resp.status_code == 415
    assert resp.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"
    resp2 = _upload(client, pid, "resume.docx", b"plain text, not a zip", DOCX_MEDIA)
    assert resp2.status_code == 415
    assert resp2.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"
    _assert_nothing_registered(client, pid)


def test_empty_upload_rejected(client):
    pid = create_project(client, "sec-empty")["id"]
    resp = _upload(client, pid, "resume.pdf", b"", "application/pdf")
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "INVALID_FILE"
    _assert_nothing_registered(client, pid)


def test_corrupt_documents_rejected(client, tmp_path: Path):
    pid = create_project(client, "sec-corrupt")["id"]

    corrupt_pdf = build_corrupt_pdf(tmp_path / "corrupt.pdf")
    resp = _upload(client, pid, "corrupt.pdf", corrupt_pdf.read_bytes(), "application/pdf")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "CORRUPT_DOCUMENT"

    resp2 = _upload(
        client, pid, "corrupt.docx", b"PK\x03\x04garbagegarbage", DOCX_MEDIA
    )
    assert resp2.status_code == 422
    assert resp2.json()["error"]["code"] == "CORRUPT_DOCUMENT"
    _assert_nothing_registered(client, pid)


def test_blank_scanned_pdf_rejected(client, tmp_path: Path):
    pid = create_project(client, "sec-scanned")["id"]
    blank = build_blank_scanned_pdf(tmp_path / "blank.pdf")
    resp = _upload(client, pid, "blank.pdf", blank.read_bytes(), "application/pdf")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "SCANNED_PDF_UNSUPPORTED"
    _assert_nothing_registered(client, pid)


def test_oversize_upload_rejected(tmp_path: Path):
    """Separate app with a 1 MB cap: a >1 MB upload is 413 FILE_TOO_LARGE."""
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'big.db').as_posix()}",
        storage_dir=tmp_path / "big-storage",
        gemini_api_key="qa-dummy",
        max_upload_mb=1,
        libreoffice_path=None,
    )
    with TestClient(create_app(settings)) as small_client:
        pid = create_project(small_client, "sec-big")["id"]
        payload = b"%PDF-1.7\n" + b"a" * (1024 * 1024 + 10)
        resp = _upload(small_client, pid, "big.pdf", payload, "application/pdf")
        assert resp.status_code == 413
        assert resp.json()["error"]["code"] == "FILE_TOO_LARGE"
        _assert_nothing_registered(small_client, pid)


def test_cross_project_document_and_jd_are_404(client, resume_docx: Path):
    proj_a = create_project(client, "owner A")["id"]
    proj_b = create_project(client, "other B")["id"]
    doc_id = upload_resume(client, proj_a, resume_docx)["document"]["id"]

    resp = client.get(f"{API}/projects/{proj_b}/documents/{doc_id}")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"

    jd_resp = client.post(
        f"{API}/projects/{proj_b}/jd/text",
        json={"title": "Other JD", "raw_text": "Python SQL Machine Learning role."},
    )
    assert jd_resp.status_code == 201
    foreign_jd_id = jd_resp.json()["document"]["id"]

    analysis = client.post(
        f"{API}/projects/{proj_a}/analysis", json={"jd_document_id": foreign_jd_id}
    )
    assert analysis.status_code == 404
    assert analysis.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"


def test_download_token_tamper_and_missing(client, resume_docx: Path):
    pid = create_project(client, "token")["id"]
    upload_resume(client, pid, resume_docx)
    gen = client.post(
        f"{API}/projects/{pid}/generation", json={"allow_unverified": True}
    )
    assert gen.status_code == 201, gen.text
    files = {f["format"]: f for f in gen.json()["files"]}
    url = files["pdf"]["download_url"]
    assert client.get(url).status_code == 200

    tampered = client.get(url.replace("token=", "token=tampered-token-value"))
    assert tampered.status_code == 403
    assert tampered.json()["error"]["code"] == "TOKEN_INVALID"

    missing = client.get(url.split("?")[0])
    assert missing.status_code == 403
    assert missing.json()["error"]["code"] == "TOKEN_INVALID"

    # Foreign-project file id must not leak/serve under another project.
    other = create_project(client, "token-other")["id"]
    foreign = client.get(
        url.replace(pid, other)
    )
    assert foreign.status_code == 404
