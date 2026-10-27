"""Validate a reviewed local form catalog without opening Chroma or calling APIs."""
from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

import fitz


def local_file(root: Path, name: str, suffix: str) -> Path:
    if not isinstance(name, str) or not name or Path(name).name != name:
        raise ValueError("Expected a local filename")
    path = (root / name).resolve()
    if path.parent != root.resolve() or path.suffix.lower() != suffix or not path.is_file():
        raise ValueError(f"Missing or invalid local {suffix} file: {name}")
    return path


def validate_catalog(manifest: Path) -> tuple[list[dict], dict]:
    root = manifest.resolve().parent
    items = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(items, list) or not items:
        raise ValueError("Catalog must be a nonempty list")
    ids, hashes = set(), set()
    total_units = total_pages = 0
    for item in items:
        form_id = item.get("id", "")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", form_id) or form_id in ids:
            raise ValueError(f"Invalid or duplicate form ID: {form_id}")
        ids.add(form_id)
        for key in ("title_ar", "title_en", "summary_ar", "summary_en", "verified_at"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ValueError(f"{form_id}: missing {key}")
        for key in ("verified_at", "effective_date", "source_modified_at"):
            if item.get(key):
                date.fromisoformat(item[key])
        url = urlsplit(item.get("source_url", ""))
        host = (url.hostname or "").lower()
        if url.scheme != "https" or not (host == "ju.edu.jo" or host.endswith(".ju.edu.jo")) or url.username or url.password:
            raise ValueError(f"{form_id}: expected an official HTTPS university source")
        if item.get("routing") == "title":
            for lang in ("ar", "en"):
                aliases = item.get("aliases_" + lang)
                if not isinstance(aliases, list) or not aliases or any(
                        not isinstance(a, str) or len(a.split()) < 2 for a in aliases):
                    raise ValueError(f"{form_id}: expected literal multiword aliases")
            if item.get("audience_type") not in {"student", "staff", "researcher", "visitor", "mixed", "unknown"}:
                raise ValueError(f"{form_id}: missing audience classification")
        elif not item.get("match_all"):
            raise ValueError(f"{form_id}: missing reviewed matching rules")
        for key in ("match_all", "scope_all", "exclude"):
            rules = item.get(key, [])
            if not isinstance(rules, list) or any(not isinstance(p, str) or not p for p in rules):
                raise ValueError(f"{form_id}: invalid {key}")
            for pattern in rules:
                re.compile(pattern)
        pdf = local_file(root, item["file"], ".pdf")
        content = pdf.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if not content.startswith(b"%PDF-") or digest in hashes:
            raise ValueError(f"{form_id}: invalid or duplicate PDF")
        hashes.add(digest)
        with fitz.open(pdf) as doc:
            if doc.is_encrypted or not 1 <= len(doc) <= 150 or item.get("pages") != len(doc):
                raise ValueError(f"{form_id}: unreadable PDF or incorrect page count")
            total_pages += len(doc)
        source = local_file(root, item.get("source_pdf", item["file"]), ".pdf")
        with fitz.open(source) as doc:
            if doc.is_encrypted or not len(doc):
                raise ValueError(f"{form_id}: unreadable knowledge source")
            source_pages = len(doc)
        qa_path = local_file(root, item["qa_file"], ".json")
        data = json.loads(qa_path.read_text(encoding="utf-8"))
        expected_hash = data.get("metadata", {}).get("source_sha256")
        if expected_hash and hashlib.sha256(source.read_bytes()).hexdigest() != expected_hash:
            raise ValueError(f"{form_id}: Q&A belongs to a different source PDF")
        units = data.get("qa")
        if not isinstance(units, list) or not units:
            raise ValueError(f"{form_id}: empty Q&A")
        for unit in units:
            if type(unit.get("page")) is not int or not 1 <= unit["page"] <= source_pages:
                raise ValueError(f"{form_id}: invalid source page")
            for lang in ("ar", "en"):
                questions = unit.get("questions_" + lang)
                if (not isinstance(questions, list) or not all(isinstance(q, str) and q.strip() for q in questions)
                        or len({q.strip().casefold() for q in questions}) < 4
                        or not isinstance(unit.get("answer_" + lang), str) or not unit["answer_" + lang].strip()):
                    raise ValueError(f"{form_id}: incomplete or repeated bilingual Q&A")
        total_units += len(units)
    return items, {"cases": len(items), "pages": total_pages, "qa_units": total_units}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    _, report = validate_catalog(args.manifest)
    print(json.dumps(report))
