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
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--validate-only", action="store_true", help="Check files without opening Chroma or using APIs")
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=1,
                        help="Embedding workers in this single process (1–4)")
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
    def import_item(item):
        path = (args.manifest.parent / item["qa_file"]).resolve()
        if path.parent != args.manifest.parent.resolve() or path.suffix != ".json":
            raise SystemExit("Q&A files must be JSON files beside the manifest.")
        doc_date = item.get("effective_date") or item.get("source_modified_at") or item["verified_at"]
        result = ingest_file(path, file_type="qa", doc_date=doc_date,
                             date_unknown=item.get("date_status") == "unknown",
                             source_label=item["title_ar"], uploaded_by="forms-import")
        if result["status"] in {"done", "skipped"}:
            forms.update(item["id"], doc_id=result["doc_id"])
            previous = item.get("doc_id")
            if previous and int(previous) != int(result["doc_id"]):
                db.set_document_active(int(previous), False)
        return item["id"], result
    # Initialize lazy Chroma handles on the main thread, never in another process.
    from app.pipeline.vectorstore import get_store
    get_store().count()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(import_item, item): item["id"] for item in items}
        for future in as_completed(futures):
            try:
                form_id, result = future.result()
                if result["status"] not in {"done", "skipped"}:
                    failed.append(form_id)
                print(json.dumps({"form_id": form_id, **result}, ensure_ascii=False), flush=True)
            except Exception as exc:
                form_id = futures[future]
                failed.append(form_id)
                print(json.dumps({"form_id": form_id, "error": str(exc)}, ensure_ascii=False), flush=True)
    if failed:
        raise SystemExit("Failed: " + ", ".join(failed))


if __name__ == "__main__":
    main()
