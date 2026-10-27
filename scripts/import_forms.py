"""Import a local, reviewed Q&A + PDF manifest while the app is stopped.

Usage: python scripts/import_forms.py data/forms/catalog.json
Institutional manifests and PDFs stay in ignored data/forms/.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import socket
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--validate-only", action="store_true", help="Check files without opening Chroma or using APIs")
    args = parser.parse_args()
    from scripts.validate_forms import validate_catalog
    # Reject an incomplete batch before any database/vector mutations.
    items, report = validate_catalog(args.manifest)
    print(json.dumps({"validated": report}), flush=True)
    if args.validate_only:
        return
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", 5000)) == 0:
            raise SystemExit("Stop the app and its supervisor before importing (Chroma is single-process).")
    from app.chatbot import forms
    from app.core import db
    from app.config import settings
    from app.pipeline.ingest import ingest_file

    settings.ensure_dirs()
    db.init_db()
    if args.manifest.resolve() != (forms.directory() / "catalog.json").resolve():
        raise SystemExit("Manifest must be data/forms/catalog.json.")
    failed = []
    for item in items:
        path = (args.manifest.parent / item["qa_file"]).resolve()
        if path.parent != args.manifest.parent.resolve() or path.suffix != ".json":
            raise SystemExit("Q&A files must be JSON files beside the manifest.")
        doc_date = item.get("effective_date") or item.get("source_modified_at") or item["verified_at"]
        result = ingest_file(path, file_type="qa", doc_date=doc_date,
                             source_label=item["title_ar"], uploaded_by="forms-import")
        if result["status"] in {"done", "skipped"}:
            forms.update(item["id"], doc_id=result["doc_id"])
        else:
            failed.append(item["id"])
        print(json.dumps(result, ensure_ascii=False), flush=True)
    if failed:
        raise SystemExit("Failed: " + ", ".join(failed))


if __name__ == "__main__":
    main()
