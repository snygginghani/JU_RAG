# Approved PDF forms

Forms are an intentional public subset of the knowledge base. Place the local
catalog, approved PDFs, and reviewed Q&A under `data/forms/`; the entire directory
is ignored by Git. Use only blank documents intended for students, not completed
applications or private records.

Each catalog entry has this shape (synthetic example):

```json
[
  {
    "id": "example-application",
    "title_ar": "نموذج تجريبي",
    "title_en": "Example application",
    "kind": "form",
    "file": "example.pdf",
    "pages": 1,
    "qa_file": "example_qa.json",
    "source_url": "https://example.edu/forms/example.pdf",
    "verified_at": "2026-01-01",
    "enabled": true,
    "match_all": ["example|تجريبي", "application|نموذج"],
    "exclude": [],
    "summary_ar": "شرح الإجراء المستند إلى الملف الرسمي.",
    "summary_en": "A procedure summary grounded in the official source."
  }
]
```

- IDs use lowercase ASCII letters, digits, and hyphens, up to 64 characters.
- `kind` is `form`, `guide`, or `handbook`; describe the actual attachment.
- `file` and `qa_file` are basenames inside the forms directory.
- `qa_file` uses the workflow format in
  [the PDF-to-Q&A prompt](claude_pdf_to_qa_prompt.md). Review grounding and retain
  at least four Arabic and four English question variants per unit.
- `match_all` contains regular expressions, all of which must match. Each may
  contain alternatives. `exclude` prevents inappropriate matches. Matching
  normalizes Arabic diacritics, alef variants, alef maqsura and digits ١–٣.
  Use normalized Arabic spelling in expressions.
- `verified_at` records when the copy was checked. It does not establish that
  old regulations are still current; note publication dates and limitations in
  the summary and Q&A. The initial importer uses this date for ingestion.
- The importer fills `doc_id`. The source must be active and successfully
  ingested before attachments are returned. The linked Q&A and PDF must describe
  the same procedure and audience.

Stop the app and its supervisor before importing:

```powershell
.\.venv\Scripts\python.exe scripts/import_forms.py data/forms/catalog.json
```

Restart the app after the command exits. Repeating the import skips identical
Q&A files by content hash. Replacing a PDF through **Admin → Student forms**
uses the existing ingestion lock in the running app, validates the PDF (20 MB
maximum, readable and unencrypted), and keeps the previous version available
until processing succeeds. Ingestion failures are visible in **Documents**.

`GET /api/forms/<id>` returns the approved original PDF; append `?download=1`
for an attachment response. `GET /api/forms/<id>/pages/<page>.png` serves a
bounded-resolution preview, with up to 150 preview pages. Full PDFs remain
downloadable. Both endpoints check source status on every request and send
`private, no-store`; they never accept a filesystem path from the client.
