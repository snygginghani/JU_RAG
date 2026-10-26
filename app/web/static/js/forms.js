/* Approved PDF cards. All titles are text nodes; URLs stay on our PDF endpoint. */
(function () {
  "use strict";
  const copy = {
    ar: {heading: "الملفات المرفقة", form: "نموذج", guide: "دليل الإجراء", handbook: "دليل ونماذج", preview: "عرض الملف", download: "تحميل", close: "إغلاق المعاينة", open: "فتح PDF", hint: "حمّل الملف الأصلي لتعبئته أو طباعته.", pages: "صفحات", page: "صفحة", previous: "الصفحة السابقة", next: "الصفحة التالية", loading: "جارٍ تحميل الصفحة…", failed: "تعذّرت المعاينة. يمكنك فتح ملف PDF أو تحميله."},
    en: {heading: "Attached documents", form: "Form", guide: "Procedure guide", handbook: "Handbook & forms", preview: "Preview", download: "Download", close: "Close preview", open: "Open PDF", hint: "Download the original file to fill it in or print it.", pages: "pages", page: "page", previous: "Previous page", next: "Next page", loading: "Loading page…", failed: "Preview unavailable. Open the PDF or download it."}
  };
  const language = () => document.documentElement.lang === "ar" ? "ar" : "en";
  const icon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h5"/></svg>';
  const cards = new Map();
  let dialog, frame, title, download, open, hint, close, previous, next, counter, status, viewport;
  let currentFile, currentPage = 1, totalPages = 1;
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  };
  function valid(file) {
    return file && /^[a-z0-9][a-z0-9-]{0,63}$/.test(file.id) &&
      file.url === "/api/forms/" + file.id && file.download_url === file.url + "?download=1";
  }
  function ensureDialog() {
    if (dialog) return;
    dialog = el("dialog", "pdf-preview");
    dialog.setAttribute("aria-labelledby", "pdfPreviewTitle");
    const header = el("header", "pdf-preview-head");
    title = el("h2"); title.id = "pdfPreviewTitle";
    close = el("button", "pdf-close", "×"); close.type = "button";
    close.addEventListener("click", () => dialog.close());
    header.append(title, close);
    viewport = el("div", "pdf-preview-viewport");
    frame = el("img", "pdf-preview-page");
    status = el("p", "pdf-preview-status"); status.setAttribute("role", "status");
    viewport.append(status, frame);
    const pager = el("nav", "pdf-pager");
    previous = el("button", "pdf-action"); previous.type = "button";
    next = el("button", "pdf-action"); next.type = "button";
    counter = el("span"); counter.setAttribute("aria-live", "polite");
    previous.addEventListener("click", () => showPage(currentPage - 1));
    next.addEventListener("click", () => showPage(currentPage + 1));
    pager.append(previous, counter, next);
    frame.addEventListener("load", () => { status.textContent = ""; frame.hidden = false; });
    frame.addEventListener("error", () => { status.textContent = copy[language()].failed; frame.hidden = true; });
    const footer = el("footer", "pdf-preview-foot");
    hint = el("p");
    const actions = el("div", "pdf-preview-actions");
    open = el("a", "pdf-action"); open.target = "_blank"; open.rel = "noopener noreferrer";
    download = el("a", "pdf-action pdf-action-primary"); download.download = "";
    actions.append(open, download); footer.append(hint, actions);
    dialog.append(header, viewport, pager, footer); document.body.append(dialog);
    dialog.addEventListener("close", () => frame.removeAttribute("src"));
    dialog.addEventListener("click", e => { if (e.target === dialog) {
      const r = dialog.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) dialog.close();
    }});
  }
  function showPage(page) {
    if (!currentFile || page < 1 || page > totalPages) return;
    currentPage = page;
    const t = copy[language()];
    previous.disabled = page === 1; next.disabled = page === totalPages;
    counter.textContent = t.page + " " + page + " / " + totalPages;
    frame.alt = title.textContent + " — " + counter.textContent;
    frame.hidden = true; status.textContent = t.loading;
    frame.src = currentFile.url + "/pages/" + page + ".png";
    viewport.scrollTop = 0;
  }
  function preview(file) {
    if (!valid(file)) return;
    ensureDialog();
    const lang = language(), t = copy[lang];
    dialog.dir = lang === "ar" ? "rtl" : "ltr";
    title.textContent = file["title_" + lang];
    currentFile = file;
    totalPages = Number.isInteger(file.pages) ? Math.max(1, Math.min(file.pages,150)) : 1;
    previous.textContent = t.previous; next.textContent = t.next;
    close.setAttribute("aria-label", t.close);
    hint.textContent = t.hint; open.textContent = t.open; download.textContent = t.download;
    open.href = file.url; download.href = file.download_url;
    showPage(1);
    if (typeof dialog.showModal === "function") dialog.showModal();
    else window.open(file.url, "_blank", "noopener");
  }
  function render(bubble, files) {
    if (!bubble || !Array.isArray(files)) return;
    bubble.querySelector(".pdf-attachments")?.remove();
    files = files.filter(valid).filter((f, i, all) => all.findIndex(v => v.id === f.id) === i).slice(0, 5);
    if (!files.length) return;
    const lang = language(), t = copy[lang];
    const section = el("section", "pdf-attachments");
    section.dir = lang === "ar" ? "rtl" : "ltr";
    section.setAttribute("aria-label", t.heading);
    section.append(el("p", "pdf-section-title", t.heading));
    for (const file of files) {
      const card = el("article", "pdf-card");
      const mark = el("span", "pdf-file-icon"); mark.innerHTML = icon;
      mark.append(el("span", "pdf-file-type", "PDF")); mark.setAttribute("aria-hidden", "true");
      const info = el("div", "pdf-file-info");
      info.append(el("span", "pdf-kind", t[file.kind] || t.form));
      const name = file["title_" + lang] || file.title_ar || file.title_en;
      info.append(el("h3", "pdf-file-name", name));
      const details = ["PDF"];
      if (Number.isInteger(file.pages) && file.pages > 0) {
        const plural = lang === "ar" ? file.pages >= 3 && file.pages <= 10 : file.pages !== 1;
        details.push(file.pages + " " + (plural ? t.pages : t.page));
      }
      if (file.size_bytes > 0) {
        const megabytes = file.size_bytes >= 1024 * 1024;
        details.push(new Intl.NumberFormat(lang, {maximumFractionDigits: 1}).format(file.size_bytes / (megabytes ? 1024 * 1024 : 1024)) + (megabytes ? " MB" : " KB"));
      }
      info.append(el("p", "pdf-file-meta", details.join(" · ")));
      const actions = el("div", "pdf-file-actions");
      const view = el("button", "pdf-action pdf-action-primary", t.preview); view.type = "button";
      view.setAttribute("aria-label", t.preview + ": " + name);
      view.addEventListener("click", () => preview(file));
      const save = el("a", "pdf-action", t.download); save.href = file.download_url; save.download = "";
      save.setAttribute("aria-label", t.download + ": " + name);
      actions.append(view, save); card.append(mark, info, actions); section.append(card);
    }
    bubble.append(section); cards.set(bubble, files);
  }
  window.JUForms = {
    render,
    refresh() { for (const [bubble, files] of cards) { if (bubble.isConnected) render(bubble, files); else cards.delete(bubble); } },
    clear() { cards.clear(); if (dialog?.open) dialog.close(); }
  };
})();
