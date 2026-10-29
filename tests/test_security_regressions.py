"""Synthetic regression cases. Run only in the documented isolated test environment."""
from contextlib import contextmanager
import json
import zipfile

from flask import Flask, session
import pytest

from app.core import auth, db
from app.config import settings
from app.web import create_app, ratelimit
from app.web.routes import admin, chat
from app.chatbot import memory_cache, web_search
from app.pipeline import extract


def test_feedback_requires_the_answer_owner():
    app = Flask(__name__)
    app.secret_key = "dummy"
    app.register_blueprint(chat.bp)
    db.get_or_create_session("a")
    record = db.add_chat_log(session_token="a", question="dummy", answer="dummy")
    client = app.test_client()
    assert client.post("/api/feedback", json={"log_id": record, "value": -1}).status_code == 404
    with client.session_transaction() as state:
        state["chat_token"] = "b"
    assert client.post("/api/feedback", json={"log_id": record, "value": -1}).status_code == 404
    assert db.get_chat_log(record)["feedback"] == 0
    with client.session_transaction() as state:
        state["chat_token"] = "a"
    assert client.post("/api/feedback", json={"log_id": record, "value": 1}).status_code == 200
    assert db.get_chat_log(record)["feedback"] == 1


def test_forwarded_input_cannot_choose_the_limiter_identity():
    app = Flask(__name__)
    with app.test_request_context(headers={"X-Forwarded-For": "198.51.100.1"},
                                  environ_base={"REMOTE_ADDR": "192.0.2.1"}):
        assert ratelimit.client_ip() == "192.0.2.1"


@pytest.mark.parametrize("secret", ["", "dev-secret-change-me", "short"])
def test_unsafe_session_key_stops_startup(monkeypatch, secret):
    monkeypatch.setattr(settings, "SECRET_KEY", secret)
    with pytest.raises(ValueError, match="SECRET_KEY"):
        create_app()


def test_bootstrap_does_not_create_a_known_password(monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", "admin123")
    with pytest.raises(ValueError, match="ADMIN_PASSWORD"):
        auth.seed_admin()
    assert db.count_admins() == 0


def test_password_reset_and_logout_revoke_issued_authority():
    app = Flask(__name__)
    app.secret_key = "dummy"
    account = db.create_admin("dummy", auth.hash_password("test-password"))
    with app.test_request_context():
        assert auth.login("dummy", "test-password")
        old_cookie_state = dict(session)
        db.update_admin_password(account, auth.hash_password("different-password"))
        session.update(old_cookie_state)
        assert auth.current_admin() is None
        assert auth.login("dummy", "different-password")
        logged_in = dict(session)
        assert auth.current_admin()["id"] == account
        auth.logout()
        session.update(logged_in)
        assert auth.current_admin() is None


def test_stale_password_verification_cannot_issue_a_session():
    old_hash = auth.hash_password("old-dummy-password")
    account = db.create_admin("dummy", old_hash)
    db.update_admin_password(account, auth.hash_password("new-dummy-password"))
    assert not db.create_admin_session(account, "dummy-session-hash", old_hash)
    assert not db.use_admin_session(account, "dummy-session-hash", 1800)


def test_short_login_policy_cannot_evict_daily_chat_history(monkeypatch):
    from collections import defaultdict, deque
    monkeypatch.setattr(ratelimit, "_hits", defaultdict(deque))
    monkeypatch.setattr(ratelimit, "_bucket_windows", {})
    monkeypatch.setattr(ratelimit, "_last_gc", 0)
    clock = [100000.0]
    monkeypatch.setattr(ratelimit.time, "time", lambda: clock[0])
    assert ratelimit.allow("dummy-chat", limits=[(1, 86400)])
    clock[0] += 7200
    assert ratelimit.allow("admin-login:dummy", limits=[(5, 60), (30, 3600)])
    assert not ratelimit.allow("dummy-chat", limits=[(1, 86400)])


def test_logout_requires_post_and_csrf():
    app = create_app()
    client = app.test_client()
    assert client.get("/admin/logout").status_code == 405
    assert client.post("/admin/logout").status_code == 400
    with client.session_transaction() as state:
        state["_csrf"] = "dummy-csrf"
    assert client.post("/admin/logout", data={"csrf_token": "dummy-csrf"}).status_code == 302


def test_admin_responses_cannot_be_stored_by_caches():
    client = create_app().test_client()
    response = client.get("/admin/login")
    assert response.headers["Cache-Control"] == "private, no-store"


def test_unique_upload_paths_keep_each_request_file(monkeypatch):
    from io import BytesIO
    captured = []
    app = Flask(__name__)
    app.secret_key = "dummy"
    app.register_blueprint(admin.bp)
    monkeypatch.setattr(auth, "current_admin", lambda: {"id": 1, "department": "A"})
    monkeypatch.setattr(admin, "_kickoff_ingest", lambda stored, *a, **k: (
        captured.append((stored, stored.read_bytes())) or (True, "dummy", "success")))
    client = app.test_client()
    with client.session_transaction() as state:
        state["_csrf"] = "dummy-csrf"
    for content in [b"first", b"second"]:
        response = client.post("/admin/documents/upload", data={
            "file": (BytesIO(content), "policy.json"), "doc_date": "2026-01-01",
            "csrf_token": "dummy-csrf"})
        assert response.status_code == 302
    assert captured[0][0] != captured[1][0]
    assert [path.read_bytes() for path, _ in captured] == [b"first", b"second"]


def test_failed_vector_cleanup_preserves_an_inactive_tombstone(monkeypatch, tmp_path):
    from types import SimpleNamespace
    stored = tmp_path / "synthetic.txt"
    stored.write_text("synthetic")
    record = db.add_document(filename="synthetic.txt", stored_path=str(stored),
                             file_hash="dummy-hash", file_type="txt", doc_date="2026-01-01",
                             department="A", status="done")
    app = Flask(__name__)
    app.secret_key = "dummy"
    app.register_blueprint(admin.bp)
    monkeypatch.setattr(auth, "current_admin", lambda: {"id": 1, "department": "A"})
    monkeypatch.setattr(admin, "current_admin", lambda: {"id": 1, "department": "A"})
    monkeypatch.setattr(admin, "is_super", lambda: False)

    def fail(_):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(admin, "get_store", lambda: SimpleNamespace(delete_doc=fail))
    client = app.test_client()
    with client.session_transaction() as state:
        state["_csrf"] = "dummy-csrf"
    assert client.post(f"/admin/documents/{record}/delete",
                       data={"csrf_token": "dummy-csrf"}).status_code == 302
    assert db.get_document(record)["active"] == 0
    assert record not in db.eligible_doc_ids()
    assert stored.exists()


@pytest.mark.parametrize("path", ["/api/chat", "/api/chat/stream"])
def test_chat_rejects_invalid_shape_and_oversized_input(path):
    app = Flask(__name__)
    app.secret_key = "dummy"
    app.register_blueprint(chat.bp)
    client = app.test_client()
    assert client.post(path, json=["bad"]).status_code == 400
    assert client.post(path, json={"message": ["bad"]}).status_code == 400
    assert client.post(path, json={"message": "x" * 4001}).status_code == 413


def test_foreign_hash_cannot_start_ingestion(tmp_path, monkeypatch):
    stored = tmp_path / "new.json"
    stored.write_text('{"qa": []}')
    monkeypatch.setattr(admin.db, "get_document_by_hash", lambda _: {
        "id": 7, "department": "B", "status": "error"})
    monkeypatch.setattr(admin, "is_super", lambda: False)
    monkeypatch.setattr(admin, "current_admin", lambda: {"department": "A"})
    ok, _, _ = admin._kickoff_ingest(stored, "json", "new.json", "2026-01-01", "",
                                      action="test", department="A")
    assert not ok and not stored.exists()


def test_removed_document_cannot_be_recreated_by_queued_worker(tmp_path, monkeypatch):
    stored = tmp_path / "queued.txt"
    stored.write_text("synthetic test document")
    calls = []
    monkeypatch.setattr(admin.db, "get_document_by_hash", lambda _: None)
    monkeypatch.setattr(admin, "ingest_file", lambda *a, **k: calls.append(a))
    admin._background_ingest(str(stored), "", "", "dummy", expected_doc_id=7)
    assert not calls


def test_memory_rechecks_source_lifecycle(monkeypatch):
    row = {"id": 1, "question": "dummy", "answer": "withdrawn", "source_log_id": 1,
           "sources_json": json.dumps([{"doc_id": 7, "type": "qa"}])}
    monkeypatch.setattr(memory_cache.db, "find_memory_exact", lambda _: row)
    monkeypatch.setattr(memory_cache.db, "get_document", lambda _: {"active": 0, "status": "done"})
    assert memory_cache.lookup_exact("dummy") is None
    monkeypatch.setattr(memory_cache.db, "get_document", lambda _: None)
    assert memory_cache.lookup_exact("dummy") is None
    assert not memory_cache._sources_eligible({"source_log_id": 1, "sources_json": "[]"})
    assert memory_cache._sources_eligible({"sources_json": "[]"})


def test_new_form_memory_keeps_a_revocable_document_dependency(monkeypatch):
    from app.chatbot import forms
    sources = forms.sources([{"id": "dummy-form", "title_ar": "dummy", "doc_id": 7}])
    assert sources[0]["doc_id"] == 7
    row = {"source_log_id": 1, "sources_json": json.dumps(sources)}
    monkeypatch.setattr(memory_cache.db, "get_document", lambda _: {"active": 1, "status": "done"})
    assert memory_cache._sources_eligible(row)
    monkeypatch.setattr(memory_cache.db, "get_document", lambda _: {"active": 0, "status": "done"})
    assert not memory_cache._sources_eligible(row)


def test_docx_expansion_rejected_before_parser(tmp_path, monkeypatch):
    archive = tmp_path / "dummy.docx"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", "x" * 257)
    monkeypatch.setattr(extract, "_DOCX_MEMBER_BYTES", 256)
    calls = []
    monkeypatch.setattr(extract, "DocxDocument", lambda _: calls.append(True))
    with pytest.raises(ValueError, match="expansion"):
        extract.extract_docx(archive)
    assert not calls


def test_direct_fetch_blocks_redirects_and_caps_response(monkeypatch):
    web_search._cache.clear()
    seen = []

    class Response:
        status_code = 302
        headers = {"content-type": "text/html", "location": "https://denied.example"}
        encoding = "utf-8"

        def iter_bytes(self, **kwargs):
            yield b"x" * 257

    response = Response()

    @contextmanager
    def stream(*args, **kwargs):
        seen.append(kwargs)
        yield response

    monkeypatch.setattr(web_search.httpx, "stream", stream)
    monkeypatch.setattr(web_search, "_FETCH_BYTES", 256)
    assert web_search.fetch_text("https://ju.edu.jo/dummy", 100) == ""
    assert seen[-1]["follow_redirects"] is False
    response.status_code = 200
    assert web_search.fetch_text("https://ju.edu.jo/dummy", 100) == ""
    assert not web_search._cache
    assert web_search.fetch_text("https://denied.example/dummy", 100) == ""


def test_web_cache_has_expiry_and_capacity(monkeypatch):
    web_search._cache.clear()
    monkeypatch.setattr(web_search, "_CACHE_ENTRIES", 2)
    clock = [100.0]
    monkeypatch.setattr(web_search.time, "monotonic", lambda: clock[0])

    @contextmanager
    def stream(*args, **kwargs):
        class Response:
            status_code = 200
            headers = {"content-type": "text/html"}
            encoding = "utf-8"

            def iter_bytes(self, **kwargs):
                yield b"<p>dummy</p>"
        yield Response()

    monkeypatch.setattr(web_search.httpx, "stream", stream)
    for suffix in ["a", "b", "c"]:
        assert web_search.fetch_text("https://ju.edu.jo/" + suffix, 100) == "dummy"
    assert len(web_search._cache) == 2
    clock[0] += 1801
    web_search.fetch_text("https://ju.edu.jo/d", 100)
    assert list(web_search._cache) == ["https://ju.edu.jo/d"]
    web_search._cache.clear()
