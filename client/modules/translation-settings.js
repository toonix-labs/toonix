/* Settings → offline translation models + glossary.
 *
 * Models: one row per offline model with its size, state and actions (Download after a confirm that
 * shows the size · Remove · Test). Download progress is polled only while a download runs.
 * Glossary: names, expressions and manga terms forced in every translation (all engines). */
import { chooseDialog, confirmDialog } from "./dialog.js";

const CSS = `
.mt-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 12px 16px; align-items: center; padding: 12px 14px; border-bottom: 1px solid var(--line); }
.mt-row:last-child { border-bottom: 0; }
.mt-row b { display: block; font-size: 12px; }
.mt-row small { display: block; margin-top: 3px; color: var(--muted); font-size: var(--font-size-meta); line-height: 1.45; }
.mt-state { display: inline-block; margin-left: 6px; padding: 1px 6px; font: 700 var(--font-size-meta)/15px var(--font-mono); vertical-align: 1px;
  border: 1px solid var(--line); border-radius: 2px; color: var(--muted); }
.mt-state.ok { border-color: var(--color-success); color: var(--color-success-text); }
.mt-state.busy { border-color: var(--color-warning); color: var(--color-warning); }
.mt-state.err { border-color: var(--color-danger); color: var(--color-danger); }
.mt-acts { display: flex; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }
.mt-bar { grid-column: 1 / -1; height: 4px; background: var(--line); }
.mt-bar > i { display: block; height: 100%; background: var(--color-accent-line); }
.mt-test { grid-column: 1 / -1; padding: 8px 10px; border-left: 3px solid var(--color-info); background: var(--paper); font-size: 11px; line-height: 1.5; }
.mt-test code { font: 600 var(--font-size-meta) var(--font-mono); color: var(--muted); }
.mt-gl { padding: 12px 14px; font-size: 11px; }
.mt-gl table { width: 100%; border-collapse: collapse; margin: 8px 0; }
.mt-gl td { padding: 3px 4px 3px 0; }
.mt-gl td:last-child { width: 30px; }
.mt-gl input { width: 100%; box-sizing: border-box; min-height: 28px; padding: 0 8px; border: 1px solid var(--line); border-radius: 4px;
  background: var(--panel); color: var(--ink); font: inherit; font-size: 12px; }
.mt-gl input:focus { border-color: var(--color-accent-line); }   /* the focus ring stays visible (D7) */
.mt-gl .mt-gl-acts { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
.mt-gl .mt-gl-acts .ap-note { margin-left: auto; }
@media (max-width: 700px) { .mt-row { grid-template-columns: minmax(0, 1fr); } .mt-acts { justify-content: flex-start; } }   /* phone: control below the text (D7) */
`;

const SAMPLE = ["WHERE ARE YOU GOING?", "Where is my sword?", "It's broken.", "Hurry up! We're running out of time!"];
const mb = bytes => `${Math.round(bytes / 2 ** 20)} MB`;

export function createTranslationSettings({ host, api, settings, toast, onError, getBatchId = () => null }) {
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);
  host.innerHTML = `
    <section class="ap-section"><h3>Translation · offline models</h3>
      <div data-mt-runtime></div>
      <div data-mt-models><div class="mt-row"><span class="ap-note">Loading…</span></div></div>
    </section>
    <section class="ap-section"><h3>Text reading (OCR) · Korean, Japanese, Chinese</h3>
      <div class="mt-row"><small style="margin:0">Used only when the “Source language” is Korean, Japanese or Chinese.
        Every other language (and Automatic) keeps the standard OCR. Changing the source language reads the regions again
        with the right OCR on the next Translate / Retranslate (text you typed by hand is kept).</small></div>
      <div data-ocr-models><div class="mt-row"><span class="ap-note">Loading…</span></div></div>
    </section>
    <section class="ap-section"><h3>Translation · glossary</h3>
      <div class="mt-gl">
        <span class="ap-note">Names, expressions and manga terms that must always be translated the same way (all engines).
          Leave “Translation” equal to the original to keep a name unchanged. Matching ignores upper/lower case.</span>
        <div class="mt-gl-acts"><label class="ap-note">Glossary
          <select data-gl-scope><option value="global">Global (all projects)</option>
            <option value="project">This project only (wins over global)</option></select></label></div>
        <table><tbody data-gl></tbody></table>
        <div class="mt-gl-acts">
          <button type="button" class="ap-btn" data-gl-add>+ Term</button>
          <button type="button" class="ap-btn" data-gl-import>Import glossary</button>
          <input type="file" accept=".csv,.txt,.json,.xlsx" data-gl-file hidden>
          <button type="button" class="ap-btn" data-gl-export="csv">Export CSV</button>
          <button type="button" class="ap-btn" data-gl-export="json">Export JSON</button>
          <button type="button" class="ap-btn primary" data-gl-save>Save glossary</button>
          <span class="ap-note" data-gl-count></span>
        </div>
      </div>
    </section>`;
  const $ = sel => host.querySelector(sel);
  const escapeHtml = text => String(text ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  let open = false;
  let poll = 0;
  let info = null;
  const tests = {};          // engine id -> html of the last test

  // ---- models ----------------------------------------------------------------------------------------
  function modelRow(engine) {
    const m = engine.model;
    const dl = m.download;
    const busy = dl && ["downloading", "verifying", "installing"].includes(dl.state);
    const selected = settings.get("translateEngine") === engine.id;
    const state = busy ? `<span class="mt-state busy">${dl.state === "downloading" ? `DOWNLOADING ${Math.floor(dl.done / Math.max(1, dl.total) * 100)}%` : dl.state.toUpperCase()}</span>`
      : m.installed ? `<span class="mt-state ok">INSTALLED · ${mb(m.disk_bytes)}</span>`
      : dl?.state === "error" ? '<span class="mt-state err">FAILED</span>'
      : '<span class="mt-state">NOT INSTALLED</span>';
    return `<div class="mt-row" data-engine="${engine.id}" data-model="${m.id}">
      <div><b>${escapeHtml(m.label)} ${state}${selected ? ' <span class="mt-state ok">IN USE</span>' : ""}</b>
        <small>${escapeHtml(m.description)} Download ${mb(m.download_bytes)} · on disk ~${m.disk_mb} MB · RAM ~${m.id.includes("big") ? 250 : 100} MB
          while translating${m.context ? " · context between balloons" : ""}.<br>${escapeHtml(m.license)}</small>
        ${dl?.state === "error" ? `<small style="color:#e0674f">${escapeHtml(dl.error)}</small>` : ""}</div>
      <div class="mt-acts">
        ${m.installed ? `<button type="button" class="ap-btn" data-act="test">Test</button>
          ${selected ? "" : '<button type="button" class="ap-btn" data-act="use">Use</button>'}
          <button type="button" class="ap-btn" data-act="remove">Remove</button>`
        : `<button type="button" class="ap-btn primary" data-act="install" ${busy || !info.runtime.available ? "disabled" : ""}>Download ${mb(m.download_bytes)}</button>`}
      </div>
      ${busy ? `<div class="mt-bar"><i style="width:${Math.floor(dl.done / Math.max(1, dl.total) * 100)}%"></i></div>` : ""}
      ${tests[engine.id] ? `<div class="mt-test">${tests[engine.id]}</div>` : ""}
    </div>`;
  }

  function render() {
    if (!info) return;
    $("[data-mt-runtime]").innerHTML = info.runtime.available
      ? `<div class="mt-row"><small style="margin:0">Models are stored in <span class="ap-mono">${escapeHtml(info.models_dir)}</span> and work
          offline. CPU only (int8): no NVIDIA/CUDA needed. Nothing is downloaded without your confirmation.</small></div>`
      : `<div class="mt-row"><small style="margin:0;color:#e0674f">Offline translation runtime missing: ${escapeHtml(info.runtime.message)}</small></div>`;
    $("[data-mt-models]").innerHTML = info.engines.filter(e => e.model).map(modelRow).join("");
    $("[data-ocr-models]").innerHTML = (info.ocr_models || []).map(ocrRow).join("")
      || '<div class="mt-row"><span class="ap-note">Not available on this server.</span></div>';
  }

  function ocrRow(m) {
    const dl = m.download;
    const busy = dl && ["downloading", "verifying", "installing"].includes(dl.state);
    const state = busy ? `<span class="mt-state busy">${dl.state === "downloading" ? `DOWNLOADING ${Math.floor(dl.done / Math.max(1, dl.total) * 100)}%` : dl.state.toUpperCase()}</span>`
      : m.installed ? `<span class="mt-state ok">INSTALLED · ${mb(m.disk_bytes)}</span>`
      : dl?.state === "error" ? '<span class="mt-state err">FAILED</span>' : '<span class="mt-state">NOT INSTALLED</span>';
    return `<div class="mt-row" data-ocr="${m.id}">
      <div><b>${escapeHtml(m.label)} ${state}</b>
        <small>${escapeHtml(m.description)} Download ${mb(m.download_bytes)} · on disk ~${m.disk_mb} MB · CPU.<br>${escapeHtml(m.license)}</small>
        ${dl?.state === "error" ? `<small style="color:#e0674f">${escapeHtml(dl.error)}</small>` : ""}</div>
      <div class="mt-acts">${m.installed ? '<button type="button" class="ap-btn" data-act="remove">Remove</button>'
        : `<button type="button" class="ap-btn primary" data-act="install" ${busy ? "disabled" : ""}>Download ${mb(m.download_bytes)}</button>`}</div>
      ${busy ? `<div class="mt-bar"><i style="width:${Math.floor(dl.done / Math.max(1, dl.total) * 100)}%"></i></div>` : ""}
    </div>`;
  }

  async function refresh() {
    try { info = await api.translationEngines(); } catch (error) { onError(error, "Translation engines could not be read"); return; }
    render();
    const downloading = [...info.engines.map(e => e.model), ...(info.ocr_models || [])]
      .some(m => m?.download && ["downloading", "verifying", "installing"].includes(m.download.state));
    clearTimeout(poll);
    if (open && downloading) poll = setTimeout(refresh, 700);
  }

  $("[data-mt-models]").addEventListener("click", async event => {
    const button = event.target.closest("[data-act]");
    if (!button) return;
    const row = button.closest("[data-model]");
    const engine = info.engines.find(e => e.id === row.dataset.engine);
    const m = engine.model;
    try {
      if (button.dataset.act === "install") {
        if (!await confirmDialog(`Download “${m.label}”?\n\nDownload: ${mb(m.download_bytes)} · on disk about ${m.disk_mb} MB.\nIt is saved on this computer and works offline afterwards.`, { ok: "Download" })) return;
        await api.installTranslationModel(m.id);
        await refresh();
      } else if (button.dataset.act === "remove") {
        if (!await confirmDialog(`Remove “${m.label}” (${mb(m.disk_bytes)}) from this computer? You can download it again later.`, { ok: "Remove", danger: true })) return;
        await api.removeTranslationModel(m.id);
        delete tests[engine.id];
        toast("Model removed.");
        await refresh();
      } else if (button.dataset.act === "use") {
        settings.set("translateEngine", engine.id);
        host.closest(".app-page")?.querySelectorAll('[data-client="translateEngine"]').forEach(s => { s.value = engine.id; });
        render();
      } else if (button.dataset.act === "test") {
        button.disabled = true;
        const started = performance.now();
        const result = await api.translateTexts(SAMPLE, { engine: engine.id, context: settings.get("translateContext") !== false });
        const ms = Math.round(performance.now() - started);
        tests[engine.id] = SAMPLE.map((s, i) => `<code>${escapeHtml(s)}</code> → ${escapeHtml(result.translations[i])}`).join("<br>")
          + `<br><code>${SAMPLE.length} lines in ${ms} ms (first use includes loading the model)</code>`;
        render();
      }
    } catch (error) { onError(error, "Translation model"); button.disabled = false; }
  });

  $("[data-ocr-models]").addEventListener("click", async event => {
    const button = event.target.closest("[data-act]");
    if (!button) return;
    const m = (info.ocr_models || []).find(o => o.id === button.closest("[data-ocr]").dataset.ocr);
    try {
      if (button.dataset.act === "install") {
        if (!await confirmDialog(`Download “${m.label}”?\n\nDownload: ${mb(m.download_bytes)} · on disk about ${m.disk_mb} MB.\nIt is saved on this computer and works offline afterwards.`, { ok: "Download" })) return;
        await api.installTranslationModel(m.id);
      } else if (button.dataset.act === "remove") {
        if (!await confirmDialog(`Remove “${m.label}” (${mb(m.disk_bytes)}) from this computer? You can download it again later.`, { ok: "Remove", danger: true })) return;
        await api.removeTranslationModel(m.id);
        toast("OCR model removed.");
      }
      await refresh();
    } catch (error) { onError(error, "OCR model"); }
  });

  // ---- glossary ------------------------------------------------------------------------------------------
  function glRow(entry = { source: "", target: "", note: "" }) {
    return `<tr><td><input data-gl-src placeholder="Original (e.g. Shadow Monarch)" value="${escapeHtml(entry.source)}"></td>
      <td><input data-gl-tgt placeholder="Translation (e.g. Monarca das Sombras)" value="${escapeHtml(entry.target)}"></td>
      <td><input data-gl-note placeholder="Note (optional)" value="${escapeHtml(entry.note || "")}"></td>
      <td><button type="button" class="ap-btn" data-gl-del title="Remove" aria-label="Remove"><svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></button></td></tr>`;
  }
  function glEntries() {
    return [...host.querySelectorAll("[data-gl] tr")].map(tr => ({
      source: tr.querySelector("[data-gl-src]").value.trim(), target: tr.querySelector("[data-gl-tgt]").value.trim(),
      note: tr.querySelector("[data-gl-note]").value.trim(),
    })).filter(e => e.source);
  }
  const scopeBatch = () => ($("[data-gl-scope]").value === "project" ? getBatchId() : null);
  async function loadGlossary() {
    const opt = $("[data-gl-scope] option[value=project]");
    opt.disabled = !getBatchId();
    opt.textContent = getBatchId() ? "This project only (wins over global)" : "This project only (open a project first)";
    if (opt.disabled) $("[data-gl-scope]").value = "global";
    try {
      const batch = scopeBatch();
      const entries = batch ? await api.projectGlossary(batch) : await api.translationGlossary();
      $("[data-gl]").innerHTML = (entries.length ? entries : [{ source: "", target: "", note: "" }]).map(glRow).join("");
      $("[data-gl-count]").textContent = `${entries.length} term${entries.length === 1 ? "" : "s"}`;
    } catch (error) { onError(error, "Glossary could not be read"); }
  }
  $("[data-gl-add]").addEventListener("click", () => {
    $("[data-gl]").insertAdjacentHTML("beforeend", glRow());
    $("[data-gl] tr:last-child [data-gl-src]").focus();
  });
  $("[data-gl]").addEventListener("click", event => {
    if (event.target.closest("[data-gl-del]")) event.target.closest("tr").remove();
  });
  $("[data-gl-save]").addEventListener("click", async () => {
    try {
      const batch = scopeBatch();
      const saved = batch ? await api.saveProjectGlossary(batch, glEntries()) : await api.saveTranslationGlossary(glEntries());
      $("[data-gl-count]").textContent = `${saved.length} term${saved.length === 1 ? "" : "s"} · saved`;
      toast("Glossary saved. It applies to the next translations (use ↻ or Translate again on a page).");
    } catch (error) { onError(error, "Glossary not saved"); }
  });
  $("[data-gl-import]").addEventListener("click", () => $("[data-gl-file]").click());
  $("[data-gl-file]").addEventListener("change", async event => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    // Three distinct answers: Cancel (or Esc) imports nothing; before, Cancel meant "replace everything".
    const how = await chooseDialog("Import this glossary file?\n\nMerge = add the new terms (keeps yours, skips duplicates).\nReplace = replace the whole glossary with the file.",
      [{ value: null, label: "Cancel" }, { value: "replace", label: "Replace", danger: true }, { value: "merge", label: "Merge", primary: true }]);
    if (!how) return;
    const merge = how === "merge";
    try {
      const result = await api.importTranslationGlossary(file, { merge, batchId: scopeBatch() });
      $("[data-gl]").innerHTML = (result.entries.length ? result.entries : [{ source: "", target: "" }]).map(glRow).join("");
      $("[data-gl-count]").textContent = `${result.entries.length} terms · ${result.added} added, ${result.skipped} duplicate(s) skipped`;
      toast(`Glossary imported: ${result.added} term(s) added${result.skipped ? `, ${result.skipped} duplicate(s) skipped` : ""}.`);
    } catch (error) { onError(error, "Glossary not imported"); }
  });
  host.querySelectorAll("[data-gl-export]").forEach(button => button.addEventListener("click", () => {
    const format = button.dataset.glExport;
    const link = document.createElement("a");
    link.href = api.glossaryExportUrl(format, scopeBatch());
    link.download = `toonix-${scopeBatch() ? "project-" : ""}glossary.${format}`;
    link.click();
  }));
  $("[data-gl-scope]").addEventListener("change", loadGlossary);

  settings.onChange?.(key => { if (key === "translateEngine" && open) render(); });

  return {
    open() { open = true; refresh(); loadGlossary(); },
    close() { open = false; clearTimeout(poll); },
  };
}
