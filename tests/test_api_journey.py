"""API journey (Task 11 Part A): health -> project -> upload (DOCX + PDF)
-> JD (text + file) -> analysis -> mocked chat (guardrail subset) ->
apply / stale -> generation (unverified gate) -> token downloads.

Chat is monkeypatched at ``ConversationAgent.handle_turn`` (the documented
patch point in backend/routes/chat.py): no live Gemini, no network.
"""

from __future__ import annotations

import io
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fitz  # PyMuPDF
import pytest

from backend.agents.conversation_agent import ConversationAgent
from backend.models.orm_models import GeneratedFile
from tests.conftest import (
    JD_TEXT,
    create_project,
    new_client_message_id,
    sha256_of,
    skill_names,
    submit_jd_text,
    upload_jd_file,
    upload_resume,
)

API = "/api/v1"


def _fake_handle_turn(self, user_message, parsed_resume, parsed_jd=None,
                      analysis=None, history=None, current_version_id=None,
                      client_message_id=None):
    """Fake agent turn: one valid skills edit + one guardrail-rejected item
    (mirrors the documented agent contract: passing subset + per-item results)."""
    sections = parsed_resume.get("sections") or []
    skills_id = next(
        (s.get("section_id") for s in sections if s.get("section_type") == "skills"),
        "skills-1",
    )
    return {
        "reply_text": (
            "I will emphasise Python, SQL, Machine Learning and Generative AI "
            "in your skills section. I could not include one change that used "
            "a fact not in your resume."
        ),
        "intent": "edit",
        "edit_plan": [
            {
                "section": skills_id,
                "section_id": skills_id,
                "section_type": "skills",
                "action": "replace",
                "new_text": "Python, SQL, Machine Learning, Generative AI, FastAPI, Docker",
                "rationale": "Emphasise Python first for this Machine Learning Engineer role.",
                "facts_used": ["Python", "SQL"],
            }
        ],
        "guardrail_results": [
            {"edit_index": 0, "ok": True, "reasons": []},
            {
                "edit_index": 1,
                "ok": False,
                "reasons": ["invented_metric: 40% improvement not in source"],
            },
        ],
    }


@pytest.fixture()
def fake_chat(monkeypatch):
    monkeypatch.setattr(ConversationAgent, "handle_turn", _fake_handle_turn)
    return _fake_handle_turn


def test_health_reports_capabilities(client):
    resp = client.get(f"{API}/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    # Dummy key in qa_settings -> configured True; LibreOffice absent -> False.
    assert body["gemini_configured"] is True
    assert body["libreoffice_available"] is False
    assert "key" not in resp.text.lower()


def test_full_journey_docx_chat_apply_generate_download(
    client, app, resume_docx: Path, jd_txt: Path, fake_chat, qa_settings
):
    pid = create_project(client)["id"]

    # --- upload DOCX: 201 wrapper, no layout/path leak ---------------------
    original_sha = sha256_of(resume_docx)
    upload = upload_resume(client, pid, resume_docx)
    assert set(upload) >= {"document", "resume", "warnings"}
    resume = upload["resume"]
    assert resume["source_format"] == "docx"
    assert resume["personal_info"]["full_name"] == "Priya Sharma"
    assert resume["personal_info"]["email"] == "priya.sharma@example.com"
    skill_items = [i for g in resume["skills"] for i in g["items"]]
    assert "Python" in skill_items
    body_text = str(upload)
    assert "stored_path" not in body_text
    assert "layout" not in body_text
    assert "paragraph_indices" not in body_text
    assert str(qa_settings.storage_dir) not in body_text
    assert upload["document"]["kind"] == "resume"

    # --- JD: text then file --------------------------------------------------
    jd_from_text = submit_jd_text(client, pid)["jd"]
    assert "Python" in jd_from_text["required_skills"]
    jd_from_file = upload_jd_file(client, pid, jd_txt)["jd"]
    assert "Python" in jd_from_file["required_skills"]
    # Parser normalises trailing whitespace; content must otherwise round-trip.
    assert jd_from_file["raw_text"].strip() == JD_TEXT.strip()

    # --- analysis ------------------------------------------------------------
    analysis_resp = client.post(f"{API}/projects/{pid}/analysis", json={})
    assert analysis_resp.status_code == 201, analysis_resp.text
    report = analysis_resp.json()
    assert report["is_official_ats_score"] is False
    breakdown_sum = sum(e["points"] for e in report["score_breakdown"])
    assert breakdown_sum == pytest.approx(report["compatibility_score"])
    assert report["score_breakdown"], "expected itemised components"
    matched = skill_names(report["matched_skills"]) + list(
        report.get("matched_required_skills") or []
    )
    assert "Python" in matched
    assert "Machine Learning" in matched
    assert report["resume_version_id"] == resume["id"]

    # --- chat (mocked): proposal + 1 guardrail-rejected item -----------------
    chat_resp = client.post(
        f"{API}/projects/{pid}/chat/messages",
        json={
            "content": "Emphasise Python in my skills section",
            "client_message_id": new_client_message_id(),
        },
    )
    assert chat_resp.status_code == 201, chat_resp.text
    turn = chat_resp.json()
    assert turn["assistant_message"]["proposal_status"] == "proposed"
    proposal = turn["proposal"]
    assert proposal is not None
    assert proposal["base_resume_version_id"] == resume["id"]
    assert proposal["guardrail"]["passed"] is False
    assert len(proposal["guardrail"]["issues"]) == 1
    assert proposal["edits"], "passing subset must be persisted"
    assert proposal["edits"][0]["new_text"].startswith("Python")

    # --- apply: 201, new version, original bytes unchanged -------------------
    apply_resp = client.post(
        f"{API}/projects/{pid}/chat/edit-plans/{proposal['proposal_id']}/apply",
        json={},
    )
    assert apply_resp.status_code == 201, apply_resp.text
    applied = apply_resp.json()
    assert applied["new_resume_version"]["version_number"] == resume["version_number"] + 1
    assert applied["new_resume_version"]["created_by"] == "edit_apply"
    assert applied["applied_edit_ids"], "expected at least one applied edit"

    stored_originals = list((qa_settings.storage_dir / "uploads").rglob("*.docx"))
    assert stored_originals, "original upload must be stored"
    assert any(sha256_of(p) == original_sha for p in stored_originals), (
        "original uploaded DOCX must be byte-identical after apply"
    )

    # --- stale proposal: new chat, then re-upload, then apply -> 409 ---------
    chat2 = client.post(
        f"{API}/projects/{pid}/chat/messages",
        json={
            "content": "Emphasise Python again",
            "client_message_id": new_client_message_id(),
        },
    )
    assert chat2.status_code == 201, chat2.text
    proposal2_id = chat2.json()["proposal"]["proposal_id"]
    upload_resume(client, pid, resume_docx)  # new current version
    stale_resp = client.post(
        f"{API}/projects/{pid}/chat/edit-plans/{proposal2_id}/apply", json={}
    )
    assert stale_resp.status_code == 409
    assert stale_resp.json()["error"]["code"] == "STALE_RESUME_VERSION"

    # --- generation gate: allow_unverified=false -> needs_input --------------
    gen_resp = client.post(
        f"{API}/projects/{pid}/generation", json={"allow_unverified": False}
    )
    assert gen_resp.status_code == 201, gen_resp.text
    gen = gen_resp.json()
    assert gen["status"] == "needs_input"
    assert gen["required_user_action"] == "accept_unverified"
    assert gen["files"], "file metadata expected even when locked"
    assert all(f["download_url"] is None for f in gen["files"])
    pdf_meta = next(f for f in gen["files"] if f["format"] == "pdf")
    assert pdf_meta["page_count"] == 1
    assert pdf_meta["validation_status"] == "passed"

    # --- generation with consent -> succeeded + token downloads --------------
    gen2_resp = client.post(
        f"{API}/projects/{pid}/generation", json={"allow_unverified": True}
    )
    assert gen2_resp.status_code == 201, gen2_resp.text
    gen2 = gen2_resp.json()
    assert gen2["status"] == "succeeded"
    assert gen2["validation_status"] == "unverified"  # DOCX unverified (no LO)
    assert any(w["code"] == "PAGE_COUNT_UNVERIFIED" for w in gen2["warnings"])
    files = {f["format"]: f for f in gen2["files"]}
    assert set(files) == {"pdf", "docx"}
    assert all(f["download_url"] for f in files.values())

    pdf_resp = client.get(files["pdf"]["download_url"])
    assert pdf_resp.status_code == 200
    assert pdf_resp.content[:4] == b"%PDF"
    assert fitz.open(stream=pdf_resp.content, filetype="pdf").page_count == 1

    docx_resp = client.get(files["docx"]["download_url"])
    assert docx_resp.status_code == 200
    assert zipfile.is_zipfile(io.BytesIO(docx_resp.content))

    # Preview serves the same PDF inline; DOCX preview is refused.
    assert client.get(files["pdf"]["preview_url"]).status_code == 200
    docx_preview = client.get(files["docx"]["download_url"].replace("/download", "/preview"))
    assert docx_preview.status_code == 409
    assert docx_preview.json()["error"]["code"] == "PREVIEW_PDF_ONLY"

    # --- bogus token 403, then DB-expired token 410 ---------------------------
    bogus = client.get(files["pdf"]["download_url"].replace("token=", "token=bogus"))
    assert bogus.status_code == 403
    assert bogus.json()["error"]["code"] == "TOKEN_INVALID"
    missing = client.get(files["pdf"]["download_url"].split("?")[0])
    assert missing.status_code == 403

    with app.state.session_factory() as session:
        row = session.get(GeneratedFile, files["pdf"]["id"])
        row.token_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        session.commit()
    expired = client.get(files["pdf"]["download_url"])
    assert expired.status_code == 410
    assert expired.json()["error"]["code"] == "TOKEN_EXPIRED"


def test_pdf_resume_upload_variant_and_generation(client, resume_pdf: Path):
    """Second project: PDF upload parses, JD+analysis work, PDF-source
    generation succeeds (accept_unverified) with a 1-page PDF download."""
    pid = create_project(client, "PDF variant")["id"]
    upload = upload_resume(client, pid, resume_pdf)
    assert upload["resume"]["source_format"] == "pdf"
    assert upload["resume"]["personal_info"]["full_name"] == "Priya Sharma"
    section_types = [s["section_type"] for s in upload["resume"]["sections"]]
    assert "skills" in section_types and "experience" in section_types

    submit_jd_text(client, pid)
    analysis = client.post(f"{API}/projects/{pid}/analysis", json={})
    assert analysis.status_code == 201, analysis.text
    assert "Python" in skill_names(analysis.json()["matched_skills"])

    gen = client.post(
        f"{API}/projects/{pid}/generation", json={"allow_unverified": True}
    )
    assert gen.status_code == 201, gen.text
    body = gen.json()
    assert body["status"] == "succeeded"
    pdf_file = next(f for f in body["files"] if f["format"] == "pdf")
    data = client.get(pdf_file["download_url"]).content
    assert data[:4] == b"%PDF"
    assert fitz.open(stream=data, filetype="pdf").page_count == 1


def test_chat_requires_resume_and_configured_gemini(client):
    pid = create_project(client, "empty")["id"]
    resp = client.post(f"{API}/projects/{pid}/chat/messages", json={"content": "hi"})
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "RESUME_REQUIRED"
