"""An undated source must stay undated through ingestion and retrieval metadata."""
import json
import pytest

from app.pipeline import ingest
from app.core import db
from app.core.utils import parse_dt, recency_score


@pytest.mark.parametrize("unknown,expected", [(True, ""), (False, "2026-10-27")])
def test_effective_date_survives_json_ingestion(tmp_path, monkeypatch, unknown, expected):
    monkeypatch.setattr(ingest.settings, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(ingest.settings, "PROCESSED_DIR", tmp_path)
    db.init_db()
    path = tmp_path / "synthetic.json"
    path.write_text(json.dumps({"qa": [{"topic": "Synthetic", "page": 1,
        "questions_ar": ["سؤال أ", "سؤال ب", "سؤال ج", "سؤال د"],
        "questions_en": ["Question A", "Question B", "Question C", "Question D"],
        "answer_ar": "نموذج تجريبي", "answer_en": "Synthetic blank form"}]}), encoding="utf-8")
    class Store:
        records = []
        def add_records(self, records): self.records.extend(records)
    store = Store()
    monkeypatch.setattr(ingest, "get_store", lambda: store)
    monkeypatch.setattr(ingest, "embed_texts", lambda texts, **kwargs: [[.1] for _ in texts])
    result = ingest.ingest_file(path, file_type="qa", doc_date="2026-10-27", date_unknown=unknown)
    assert result["status"] == "done"
    assert (db.get_document(result["doc_id"])["doc_date"] or "")[:10] == expected
    assert store.records and all((r["metadata"]["doc_date"] or "")[:10] == expected for r in store.records)
    if unknown:
        assert recency_score(parse_dt(expected), 365) == .5
