"""Approved public PDF attachments, separate from private knowledge uploads.

The local catalog is deliberately not shipped to GitHub. Only explicitly
registered PDFs can be served; a document in the vector store is never public
merely because it was retrieved.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from functools import lru_cache
from pathlib import Path

from ..config import settings
from ..core import db

log = logging.getLogger(__name__)
_lock = threading.RLock()
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}\Z")
_render_slots = threading.BoundedSemaphore(2)


def directory() -> Path:
    return settings.DATA_DIR / "forms"


def catalog() -> list[dict]:
    try:
        data = json.loads((directory() / "catalog.json").read_text(encoding="utf-8"))
        return [x for x in data if isinstance(x, dict) and _ID.fullmatch(str(x.get("id", "")))]
    except FileNotFoundError:
        return []
    except (ValueError, OSError, TypeError):
        log.exception("Cannot read the local forms catalog")
        return []


def update(form_id: str, **fields) -> None:
    with _lock:
        items = catalog()
        entry = next((x for x in items if x["id"] == form_id), None)
        if entry is None:
            raise ValueError("Unknown form")
        entry.update(fields)
        directory().mkdir(parents=True, exist_ok=True)
        temp = directory() / "catalog.json.tmp"
        temp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(directory() / "catalog.json")


def active(entry: dict) -> bool:
    doc = db.get_document(entry.get("doc_id", 0))
    return bool(entry.get("enabled", True) and doc and doc.get("active") and doc["status"] == "done")


def pdf_path(entry: dict) -> Path | None:
    name = entry.get("file", "")
    if not isinstance(name, str) or not name or Path(name).name != name:
        return None
    root = directory().resolve()
    path = (root / name).resolve()
    if path.parent != root or path.suffix.lower() != ".pdf":
        return None
    try:
        with path.open("rb") as stream:
            if stream.read(5) == b"%PDF-":
                return path
    except OSError:
        pass
    return None


def get(form_id: str) -> dict | None:
    return next((x for x in catalog() if x["id"] == form_id), None)


@lru_cache(maxsize=12)
def render_page(path: str, modified: int, page: int) -> bytes:
    """Small bounded cache; no browser PDF plugin needed for in-chat preview."""
    import fitz
    with _render_slots, fitz.open(path) as pdf:
        if not 1 <= page <= min(len(pdf), 150) or pdf.is_encrypted:
            raise ValueError("Invalid PDF page")
        sheet = pdf[page - 1]
        scale = min(2.0, 1200 / max(sheet.rect.width, sheet.rect.height, 1))
        return sheet.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).tobytes("png")


def normalize(text: str) -> str:
    text = re.sub(r"[\u064b-\u065f\u0670ـ]", "", text.lower())
    return text.translate(str.maketrans("أإآى١٢٣", "اااي123"))


def match(question: str) -> list[dict]:
    text = normalize(question)
    result = []
    for entry in catalog():
        try:
            required = entry.get("match_all") or []
            excluded = entry.get("exclude") or []
            scope = entry.get("scope_all") or []
            # Check inexpensive, reviewed lexical rules before opening SQLite.
            # Degree/faculty scope prevents a similar form being attached for
            # the wrong audience. Never infer applicability from cosine score.
            if (required and all(re.search(p, text) for p in required + scope)
                    and not any(re.search(p, text) for p in excluded) and active(entry)):
                result.append(entry)
        except re.error:
            log.warning("Invalid form matching rule for %s", entry["id"])
    result.sort(key=lambda x: x.get("match_priority", 0), reverse=True)
    return result[:5]


def descriptor(entry: dict) -> dict | None:
    path = pdf_path(entry)
    if not path or not active(entry):
        return None
    return {"id": entry["id"], "title_ar": entry["title_ar"],
            "title_en": entry["title_en"], "kind": entry.get("kind", "form"),
            "pages": entry.get("pages"), "size_bytes": path.stat().st_size,
            "verified_at": entry.get("verified_at", ""),
            "url": f"/api/forms/{entry['id']}",
            "download_url": f"/api/forms/{entry['id']}?download=1"}


def attachments(entries: list[dict]) -> list[dict]:
    return [d for x in entries if (d := descriptor(x))]


def sources(entries: list[dict]) -> list[dict]:
    return [{"type": "form", "form_id": x["id"], "label": x["title_ar"],
             "url": x.get("source_url", ""),
             "date": x.get("effective_date") or x.get("source_modified_at", "")}
            for x in entries]


def scholarship_clarification(question: str) -> str:
    text = normalize(question)
    if re.search(r"منح|scholarship", text) and not re.search(r"دكتوراه|دكتوراة|ماجستير|بكالوريوس|ph\.?d|doctoral|master|bachelor", text):
        return ("SCHOLARSHIP SCOPE: The student has not specified their study level or scholarship type. "
                "Ask which scholarship and whether they are a bachelor's, master's or PhD student before "
                "giving a scholarship application. The doctoral teaching-assistance form does not apply to all students.")
    return ""


def clarification(question: str) -> str:
    """Keep ambiguous degree/faculty-specific procedures out of attachments."""
    scholarship = scholarship_clarification(question)
    if scholarship:
        return scholarship
    text = normalize(question)
    for entry in catalog():
        required, scope = entry.get("match_all", []), entry.get("scope_all", [])
        if not entry.get("clarify_scope") or not required or not scope:
            continue
        try:
            if (all(re.search(p, text) for p in required)
                    and not any(re.search(p, text) for p in entry.get("exclude", []))
                    and not all(re.search(p, text) for p in scope) and active(entry)):
                # An explicit, different degree is not an ambiguous request.
                if entry["clarify_scope"] == "degree" and re.search(
                        r"بكالوريوس|ماجستير|دكتوراه|دكتوراة|\bطب\b|سنوي|bachelor|undergrad|master|doctoral|ph\.?d|annual|medicine|dentistry", text):
                    continue
                return ("FORM SCOPE REQUIRED: Ask the student to specify "
                        + ("their study level (bachelor's, master's or PhD)" if entry["clarify_scope"] == "degree"
                           else "their faculty or training programme")
                        + " before selecting a procedure or form. Do not apply a degree/faculty-specific document universally. No PDF is attached until scope is clear.")
        except re.error:
            log.warning("Invalid clarification rule for %s", entry["id"])
    return ""


def clarification_answer(instruction: str, lang: str) -> str:
    """A scope question must not come with unscoped procedural advice."""
    if instruction.startswith("SCHOLARSHIP SCOPE"):
        return ("أي منحة بتقصد، وشو مرحلتك الدراسية: بكالوريوس، ماجستير، ولا دكتوراه؟" if lang == "ar" else
                "Which scholarship do you mean, and are you a bachelor's, master's or PhD student?")
    if "their faculty" in instruction:
        return ("بأي كلية أو برنامج تدريب إنت؟ عشان أختار إلك النموذج المناسب." if lang == "ar" else
                "Which faculty or training programme are you in, so I can select the appropriate form?")
    return ("شو مرحلتك الدراسية: بكالوريوس، ماجستير، ولا دكتوراه؟ عشان أعطيك الإجراء والنموذج المناسب." if lang == "ar" else
            "Are you a bachelor's, master's or PhD student? That determines the appropriate procedure and form.")


def context(entries: list[dict], lang: str) -> str:
    blocks = []
    for entry in entries:
        available = bool(pdf_path(entry))
        title = entry.get("title_ar" if lang == "ar" else "title_en", entry["id"])
        blocks.append(f"APPROVED FORM: {title}\n{entry.get('summary_' + lang, entry.get('summary_en', ''))}\n"
                      f"Audience: {entry.get('audience_' + lang, '')}\n"
                      f"Completed by: {entry.get('actor_' + lang, '')}\n"
                      f"Limitations: {entry.get('warnings_' + lang, '')}\n"
                      "Verification/download dates are not application deadlines. A published blank form does not establish current eligibility or open applications. "
                      "Do not generalize a faculty-specific form to other faculties. Do not complete or sign on the student's behalf.\n"
                      f"Official source: {entry.get('source_url', '')}\n"
                      + ("A PDF card will be attached below your answer. Do not invent a download link."
                         if available else "No verified local PDF is available. Do not claim a file is attached. You may give the official source link; explain if the student asks for the file."))
    return "\n\n".join(blocks)
