"""Attachment privacy, matching and public API contracts with synthetic PDFs."""
import io
import json

import fitz
import pytest
from flask import Flask

from app.chatbot import forms
from app.web.routes import chat, admin


@pytest.fixture()
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(forms.settings, "DATA_DIR", tmp_path)
    root = tmp_path / "forms"
    root.mkdir()
    with fitz.open() as pdf:
        pdf.new_page().insert_text((50, 50), "Synthetic blank application")
        pdf.save(root / "example.pdf")
    entries = [dict(id="example-project", title_ar="نموذج تجريبي", title_en="Example form",
                    file="example.pdf", pages=1, doc_id=1, kind="form", enabled=True,
                    match_all=[r"مشروع\s*1|project\s*1"], exclude=[r"مشروع\s*2|project\s*2"],
                    summary_ar="بيانات تجريبية", summary_en="Synthetic information",
                    source_url="https://example.edu/forms", verified_at="2026-01-01")]
    (root / "catalog.json").write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(forms.db, "get_document", lambda _: {"id":1,"active":1,"status":"done"})
    return root, entries


@pytest.fixture()
def client(library, monkeypatch):
    app = Flask(__name__)
    app.secret_key = "test-only"
    app.register_blueprint(chat.bp)
    monkeypatch.setattr(chat, "allow", lambda _: True)
    return app.test_client()


def test_bilingual_matching_and_unrelated_topics(library):
    assert forms.match("كيف أقدم لمشروع ١؟")[0]["id"] == "example-project"
    assert forms.match("Where do I get the project 1 form?")
    assert not forms.match("نموذج مشروع 2")
    assert not forms.match("What are the tuition fees?")


def test_disabled_deleted_and_processing_documents_never_attach(library, monkeypatch):
    _, entries = library
    for row in [None, {"active":0,"status":"done"}, {"active":1,"status":"embedding"}]:
        monkeypatch.setattr(forms.db, "get_document", lambda _, row=row: row)
        assert not forms.match("project 1")
        assert not forms.attachments(entries)


def test_missing_or_html_files_do_not_claim_an_attachment(library):
    root, entries = library
    (root / "example.pdf").write_text("Request Rejected", encoding="utf-8")
    assert not forms.attachments(entries)
    assert "Do not claim a file is attached" in forms.context(entries, "en")


@pytest.mark.parametrize("filename", ["../private.pdf", "C:/private.pdf", "catalog.json", "missing.pdf"])
def test_paths_cannot_escape_the_approved_library(library, filename):
    entry = dict(library[1][0], file=filename)
    assert forms.pdf_path(entry) is None


def test_descriptors_contain_no_local_paths(library):
    descriptor = forms.attachments(library[1])[0]
    assert descriptor["url"] == "/api/forms/example-project"
    assert descriptor["download_url"].endswith("?download=1")
    assert "file" not in descriptor and "doc_id" not in descriptor
    assert descriptor["size_bytes"] > 0


def test_pdf_inline_download_and_range(client):
    inline = client.get("/api/forms/example-project")
    assert inline.status_code == 200 and inline.mimetype == "application/pdf"
    assert inline.data.startswith(b"%PDF-")
    assert inline.headers["Content-Disposition"].startswith("inline;")
    assert inline.headers["Cache-Control"] == "private, no-store"
    download = client.get("/api/forms/example-project?download=1")
    assert download.headers["Content-Disposition"].startswith("attachment;")
    partial = client.get("/api/forms/example-project", headers={"Range":"bytes=0-4"})
    assert partial.status_code == 206 and partial.data == b"%PDF-"
    assert client.get("/api/forms/private-upload").status_code == 404


def test_preview_pages_and_invalid_ranges(client):
    preview = client.get("/api/forms/example-project/pages/1.png")
    assert preview.status_code == 200 and preview.mimetype == "image/png"
    assert preview.data.startswith(b"\x89PNG")
    for page in [0,2,151]:
        assert client.get(f"/api/forms/example-project/pages/{page}.png").status_code == 404


def test_deactivation_revokes_cached_preview_and_pdf(client, monkeypatch):
    assert client.get("/api/forms/example-project/pages/1.png").status_code == 200
    monkeypatch.setattr(forms.db,"get_document",lambda _:{"active":0,"status":"done"})
    assert client.get("/api/forms/example-project/pages/1.png").status_code == 404
    assert client.get("/api/forms/example-project").status_code == 404


def test_scholarship_scope_is_clarified():
    assert forms.scholarship_clarification("كيف أقدم على منحة الطالب؟")
    assert not forms.scholarship_clarification("منحة دكتوراه")


def test_form_upload_guards(library, monkeypatch):
    from app.core import auth
    from app.web.routes import auth as auth_routes
    app = Flask(__name__); app.secret_key = "test-only"
    app.register_blueprint(admin.bp)
    app.register_blueprint(auth_routes.bp)
    client = app.test_client()
    assert client.post("/admin/forms/example-project/upload").status_code == 400
    with client.session_transaction() as session:
        session["_csrf"] = "test"
    monkeypatch.setattr(auth,"current_admin",lambda: None)
    assert client.get("/admin/forms").status_code == 302
    monkeypatch.setattr(auth,"current_admin",lambda:{"role":"super","username":"test"})
    response = client.post("/admin/forms/example-project/upload", data={"csrf_token":"test","file":(io.BytesIO(b"<html>bad</html>"),"test.pdf")})
    assert response.status_code == 302
    assert len(list(library[0].glob("*.pdf"))) == 1


@pytest.mark.parametrize("status", ["done", "error"])
def test_replacement_switches_only_after_success(library, monkeypatch, status):
    from app.core import auth
    app = Flask(__name__); app.secret_key = "test-only"
    app.register_blueprint(admin.bp)
    monkeypatch.setattr(auth, "current_admin", lambda: {"role":"super","username":"test"})
    monkeypatch.setattr(admin, "_audit", lambda *a, **kw: None)
    monkeypatch.setattr(admin, "ingest_file", lambda *a, **kw: {"status":status,"doc_id":77})
    deactivated = []
    monkeypatch.setattr(admin.db, "set_document_active", lambda *args: deactivated.append(args))
    class InlineWorker:
        def __init__(self, target, **kwargs): self.target = target
        def start(self): self.target()
    monkeypatch.setattr(admin.threading, "Thread", InlineWorker)
    client = app.test_client()
    with client.session_transaction() as session: session["_csrf"] = "test"
    content = (library[0]/"example.pdf").read_bytes()
    response = client.post("/admin/forms/example-project/upload", data={"csrf_token":"test","file":(io.BytesIO(content),"official.pdf")})
    assert response.status_code == 302
    entry = forms.get("example-project")
    assert entry["doc_id"] == (77 if status == "done" else 1)
    assert deactivated == ([(1,False)] if status == "done" else [])
    assert forms.pdf_path(entry).read_bytes() == content
