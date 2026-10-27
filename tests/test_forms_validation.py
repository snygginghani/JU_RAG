"""Batch preflight must reject bad records before embedding or activation."""
import hashlib
import json

import fitz
import pytest

from scripts.validate_forms import validate_catalog


@pytest.fixture()
def manifest(tmp_path):
    with fitz.open() as pdf:
        pdf.new_page().insert_text((50, 50), "Synthetic blank form")
        pdf.save(tmp_path / "form.pdf")
    qa = {"metadata": {"source_sha256": hashlib.sha256((tmp_path / "form.pdf").read_bytes()).hexdigest()},
          "qa": [{"topic":"Synthetic", "page":1, "questions_ar":["أ", "ب", "ج", "د"],
                  "questions_en":["a", "b", "c", "d"], "answer_ar":"تجريبي", "answer_en":"Synthetic"}]}
    (tmp_path / "qa.json").write_text(json.dumps(qa), encoding="utf-8")
    items = [{"id":"synthetic", "title_ar":"تجريبي", "title_en":"Synthetic", "summary_ar":"تجريبي", "summary_en":"Synthetic",
              "verified_at":"2026-10-27", "source_url":"https://registration.ju.edu.jo/forms", "file":"form.pdf",
              "qa_file":"qa.json", "pages":1, "match_all":["synthetic"]}]
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(items), encoding="utf-8")
    return path, items, qa


def test_valid_batch_reports_cases_pages_and_units(manifest):
    items, report = validate_catalog(manifest[0])
    assert report == {"cases":1, "pages":1, "qa_units":1}
    assert items[0]["id"] == "synthetic"


@pytest.mark.parametrize("field,value", [
    ("source_url", "https://ju.edu.jo.attacker.example/forms"),
    ("source_url", "https://user:secret@ju.edu.jo/forms"),
    ("file", "../private.pdf"), ("pages", 2), ("match_all", ["["]),
    ("verified_at", "2026-99-99"),
])
def test_bad_record_is_rejected_before_import(manifest, field, value):
    path, items, _ = manifest
    items[0][field] = value
    path.write_text(json.dumps(items), encoding="utf-8")
    with pytest.raises((ValueError, __import__('re').error)):
        validate_catalog(path)


@pytest.mark.parametrize("fault", ["page", "duplicates", "wrong-source"])
def test_qa_page_variants_and_source_identity_are_checked(manifest, fault):
    path, _, qa = manifest
    if fault == "page": qa["qa"][0]["page"] = 2
    if fault == "duplicates": qa["qa"][0]["questions_en"] = ["same"] * 4
    if fault == "wrong-source": qa["metadata"]["source_sha256"] = "0" * 64
    (path.parent / "qa.json").write_text(json.dumps(qa), encoding="utf-8")
    with pytest.raises(ValueError): validate_catalog(path)


def test_duplicate_documents_do_not_inflate_case_count(manifest):
    path, items, _ = manifest
    items.append(dict(items[0], id="another-case"))
    path.write_text(json.dumps(items), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate PDF"): validate_catalog(path)
