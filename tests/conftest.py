"""Make the project importable and keep tests fully offline (no API/key)."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# A dummy key so config/clients import without a real secret; no calls are made.
os.environ["OPENROUTER_API_KEY"] = "sk-or-test-dummy"
os.environ["SECRET_KEY"] = "test-only-signing-key-000000000000000000000000"
os.environ["ADMIN_PASSWORD"] = "test-only-bootstrap-password"
os.environ["SERPER_API_KEY"] = ""
os.environ["TAVILY_API_KEY"] = ""
os.environ["ANONYMIZED_TELEMETRY"] = "false"
# Redirect paths before configuration import, which creates directories.
_test_storage = tempfile.TemporaryDirectory(prefix="ju-rag-tests-")
os.environ["DATA_DIR"] = _test_storage.name


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    from app.config import settings
    from app.core import db
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    monkeypatch.setattr(settings, "DB_PATH", tmp_path / "app.db")
    for name, folder in (("UPLOAD_DIR", "uploads"), ("QA_DIR", "qa"),
                         ("PROCESSED_DIR", "processed"), ("CHROMA_DIR", "chroma")):
        monkeypatch.setattr(settings, name, tmp_path / folder)
    settings.ensure_dirs()
    db.init_db()
