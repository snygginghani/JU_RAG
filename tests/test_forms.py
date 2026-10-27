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


def test_staff_and_historical_vectors_are_excluded_without_matching_context(library):
    root, entries = library
    entries[0].update(audience_type="staff", doc_id=42)
    entries.append(dict(entries[0], id="archived", doc_id=43, audience_type="student", fixed_academic_year="2017/2018"))
    (root / "catalog.json").write_text(json.dumps(entries), encoding="utf-8")
    assert forms.excluded_doc_ids("project 1") == {42, 43}
    assert forms.excluded_doc_ids("I am an employee; project 1") == {43}
    assert forms.excluded_doc_ids("archived project 1, 2017/2018") == {42}
    assert forms.excluded_doc_ids("كيف تقديم مشروع 1؟") == {42, 43}
    assert not forms.match("project 1")


def test_unknown_audience_templates_need_an_explicit_form_name(library):
    root, entries = library
    entries[0].update(routing="title", audience_type="unknown", aliases_en=["specific external request"], aliases_ar=["طلب خارجي محدد"])
    (root / "catalog.json").write_text(json.dumps(entries), encoding="utf-8")
    assert forms.excluded_doc_ids("What services are available?") == {1}
    assert forms.excluded_doc_ids("specific external request") == set()


def test_literal_form_aliases_and_ambiguity(library):
    root, entries = library
    entries[0].update(routing="title", aliases_en=["special request (A+)"], aliases_ar=["طلب تجريبي خاص"])
    (root / "catalog.json").write_text(json.dumps(entries), encoding="utf-8")
    assert forms.match("Please give me special request (A+)")
    assert not forms.match("special request AAA")
    entries.append(dict(entries[0], id="second", library_label="Another school"))
    (root / "catalog.json").write_text(json.dumps(entries), encoding="utf-8")
    assert not forms.match("special request (A+)")
    instruction = forms.clarification("special request (A+)")
    assert instruction.startswith("FORM CHOICES:")
    assert "Another school" in forms.clarification_answer(instruction, "en")


def test_staff_form_requests_require_role_confirmation(library):
    root, entries = library
    entries[0].update(routing="title", audience_type="staff", aliases_en=["staff travel approval"], aliases_ar=["طلب موافقة سفر"])
    (root / "catalog.json").write_text(json.dumps(entries), encoding="utf-8")
    assert forms.clarification("طلب موافقة سفر").startswith("STAFF ROLE")
    assert not forms.match("طلب موافقة سفر")
    assert forms.match("أنا موظف، طلب موافقة سفر")


def test_degree_scope_is_required_and_nonmatches_do_not_open_database(library, monkeypatch):
    root, entries = library
    entries[0]["scope_all"] = [r"ماجستير|master"]
    (root / "catalog.json").write_text(json.dumps(entries), encoding="utf-8")
    calls = []
    monkeypatch.setattr(forms.db, "get_document", lambda doc_id: calls.append(doc_id) or {"active":1,"status":"done"})
    assert not forms.match("project 1")
    assert not calls
    assert forms.match("master project 1")
    assert calls == [1]


def test_specific_forms_sort_before_generic_matches(library):
    root, entries = library
    entries.append(dict(entries[0], id="specific", match_priority=10))
    (root / "catalog.json").write_text(json.dumps(entries), encoding="utf-8")
    assert [x["id"] for x in forms.match("project 1")] == ["specific", "example-project"]


def test_missing_scope_asks_before_selecting_a_degree_form(library):
    root, entries = library
    entries[0].update(scope_all=["ماجستير|master"], clarify_scope="degree")
    (root / "catalog.json").write_text(json.dumps(entries), encoding="utf-8")
    assert forms.clarification("project 1")
    assert not forms.clarification("master project 1")
    assert not forms.clarification("PhD project 1")
    assert not forms.match("PhD project 1")


def test_verification_date_is_not_an_effective_date(library):
    entry = library[1][0]
    assert forms.sources([entry])[0]["date"] == ""
    entry["source_modified_at"] = "2024-02-01"
    assert forms.sources([entry])[0]["date"] == "2024-02-01"
    assert "not application deadlines" in forms.context([entry], "en")


def test_large_admin_library_filters_and_paginates(library, monkeypatch):
    from app.core import auth
    root, entries = library
    entries = [dict(entries[0], id=f"example-{i}", title_ar=f"نموذج {i}", category="housing" if i < 17 else "registration") for i in range(105)]
    (root / "catalog.json").write_text(json.dumps(entries), encoding="utf-8")
    app = Flask(__name__)
    app.secret_key = "test-only"
    app.register_blueprint(admin.bp)
    monkeypatch.setattr(auth, "current_admin", lambda: {"role":"super","username":"test"})
    monkeypatch.setattr(admin, "render_template", lambda template, **values: values)
    client = app.test_client()
    values = client.get("/admin/forms?category=housing&page=2").json
    assert len(values["items"]) == 5 and values["total"] == 17 and values["library_total"] == 105
    assert values["page"] == 2 and values["pages"] == 2
    assert client.get("/admin/forms?q=nonexistent").json["items"] == []
    assert client.get("/admin/forms?page=invalid").json["page"] == 1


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


@pytest.mark.parametrize("streaming", [False, True])
def test_scope_response_never_generates_unscoped_policy(monkeypatch, streaming):
    from app.chatbot import rag
    answer = forms.clarification_answer("FORM SCOPE REQUIRED: their study level", "ar")
    monkeypatch.setattr(rag, "_prepare", lambda *a: {"type":"clarification","lang":"ar","answer":answer})
    monkeypatch.setattr(rag.db, "bump_session", lambda *a: None)
    monkeypatch.setattr(rag, "_log", lambda *a: 42)
    monkeypatch.setattr(rag, "get_client", lambda: pytest.fail("Scope questions must not call the chat model"))
    if streaming:
        events = list(rag.stream_answer("أأجل الفصل؟", "synthetic"))
        assert events[0]["served_from"] == "rag"
        assert events[1]["text"] == answer
        assert events[-1]["attachments"] == [] and events[-1]["log_id"] == 42
    else:
        result = rag.generate_answer("أأجل الفصل؟", "synthetic")
        assert result["answer"] == answer and result["attachments"] == []
        assert result["served_from"] == "rag" and result["log_id"] == 42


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
