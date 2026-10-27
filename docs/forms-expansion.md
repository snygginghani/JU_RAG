# Expanding a forms library

The library connects a student procedure, its audience, grounded bilingual
knowledge and an explicitly approved download. A question paraphrase, a second
file format or an older copy of the same form is not a new case.

## Acceptance plan

1. Inventory official university libraries. Keep the actual download URL,
   source-library modification date, retrieval date and original file hash.
2. Select distinct student procedures. Check the document itself against the
   website title; reject duplicates, completed records, inconsistent files and
   staff documents unrelated to a student procedure. State when staff or a
   guardian must fill particular sections.
3. Preserve originals. Validate PDF signatures, readable pages and encryption.
   Convert Word files only when needed, render every page, and label the result
   as a PDF copy. An electronic-system guide must remain labelled as a guide.
4. Generate bilingual Q&A using
   [the project workflow](claude_pdf_to_qa_prompt.md), retaining page attribution
   and four distinct questions per language. Prefix facts with their document
   context so common blank fields do not become interchangeable across forms.
5. Check answers against the source. Automated reviews are advisory: they can
   flag correct answers or miss mistakes. Quarantine unresolved records instead
   of automatically accepting proposed rewrites. Exclude administrative header
   metadata and illustrative screenshot records from student-procedure retrieval.
   Mark fixed historical academic years explicitly and restrict archived forms
   to archive-specific requests.
6. Test routing in Arabic and English, including colloquial student questions,
   ambiguous study levels, neighbouring procedures and unrelated topics. Require
   degree/faculty scope where applicability differs. Similarity alone does not
   authorize a PDF attachment.
7. Run batch preflight, stop the local app, back up SQLite and Chroma, then use
   the incremental importer. Keep one process accessing the persistent vector
   store. Reuse content hashes on retries and inspect every failed result.
8. Restart the app, check health and startup logs, then verify blocking and
   streaming chat responses, PDF downloads, image previews and admin filters.

## Records and privacy

Keep the detailed case plan, source inventory, original documents, Q&A,
quarantine decisions and audit results under ignored `data/forms/`. Publish the
implementation and synthetic tests separately. Never commit university knowledge,
student records, vector data, credentials or local backups.

`verified_at` is a retrieval/check date, not a deadline. A library modification
date is not necessarily the effective date of a policy. A published application
form does not establish that applications are open or that a particular student
is eligible.

The batch validator and import commands are documented in
[the catalog guide](forms.md). Administrators can search, filter and paginate the
library without loading every upload form on one page.
