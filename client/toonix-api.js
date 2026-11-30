/* Tiny browser client for the Toonix backend. Plain ES module, no dependencies.
 *
 *   import { ToonixApi } from "./toonix-api.js";
 *   const api = new ToonixApi();                       // same origin; or new ToonixApi("http://127.0.0.1:5000")
 *   const { resultBlob, stats } = await api.clean(file, { maskBlob, onProgress: p => ... });
 */
export class ToonixError extends Error {
  constructor(message, { code = "client_error", status = 0, requestId = null, details = null } = {}) {
    super(message);
    this.details = details || {};
    this.name = "ToonixError";
    this.code = code;
    this.status = status;
    this.requestId = requestId;
  }
}

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

/** The link to the local Toonix server, shared by everything that uses one client.
 *  state: "connecting" (first contact) · "online" · "reconnecting" (contact lost, probing) · "offline" (gave up:
 *  retry() starts again). Listen with connection.addEventListener("change", e => e.detail.state / e.detail.from).
 *  Only /api/health is probed, one probe at a time, with growing pauses. A request that failed is NEVER sent again
 *  from here: saving a project or starting a cleanup twice could duplicate work, so the caller decides. */
export class ServerConnection extends EventTarget {
  constructor(base, { attempts = 12, firstDelayMs = 500, maxDelayMs = 8000, fetchImpl = null, wait = sleep } = {}) {
    super();
    Object.assign(this, { base, attempts, firstDelayMs, maxDelayMs, wait });
    this.fetchImpl = fetchImpl || ((...args) => fetch(...args));
    this.state = "connecting";
    this._probe = null;
  }

  _set(state) {
    if (state === this.state) return;
    const from = this.state;
    this.state = state;
    this.dispatchEvent(new CustomEvent("change", { detail: { state, from } }));
  }

  /** A request reached the server. */
  reached() { if (this.state !== "online") this._set("online"); }

  /** A request could not reach the server: probe until it answers (no-op while a probe runs or after giving up). */
  lost() {
    if (this.state === "offline") return;
    if (this.state === "online") this._set("reconnecting");
    this.probe();
  }

  /** Wait until the server answers /api/health (true) or `attempts` probes failed (false, state "offline"). */
  probe() {
    if (this._probe) return this._probe;
    this._probe = (async () => {
      let delay = this.firstDelayMs;
      for (let i = 0; i < this.attempts; i++) {
        try {
          const res = await this.fetchImpl(this.base + "/api/health", { cache: "no-store" });
          if (res.ok) { this.reached(); return true; }
        } catch { /* not answering yet */ }
        if (i < this.attempts - 1) { await this.wait(delay); delay = Math.min(delay * 2, this.maxDelayMs); }
      }
      this._set("offline");
      return false;
    })().finally(() => { this._probe = null; });
    return this._probe;
  }

  /** The user asked to try again after "offline". */
  retry() {
    if (this.state === "offline") this._set("reconnecting");
    return this.probe();
  }
}

export class ToonixApi {
  constructor(baseUrl = "", { connection = null } = {}) {
    this.base = baseUrl.replace(/\/$/, "");
    this.connection = connection || new ServerConnection(this.base);
  }

  async _json(res) {
    let body = null;
    try { body = await res.json(); } catch { /* non-JSON error page */ }
    if (!res.ok) {
      const e = body?.error;
      throw new ToonixError(e?.message || `Server returned ${res.status}`,
        { code: e?.code || "http_error", status: res.status, details: e?.details || null,
          requestId: e?.request_id || res.headers.get("X-Request-ID") || null });
    }
    return body;
  }

  async _fetch(path, init) {
    let res;
    try {
      res = await this.connection.fetchImpl(this.base + path, init);
    } catch (err) {  // server down / blocked by CORS / offline
      if (err?.name !== "AbortError") this.connection.lost();   // a cancelled request says nothing about the server
      throw new ToonixError("Toonix is not responding right now. It reconnects by itself; your work on this page is kept.",
        { code: "network_error", details: { cause: String(err?.message || err) } });
    }
    this.connection.reached();
    return res;
  }

  health() { return this._fetch("/api/health").then(r => this._json(r)); }
  status() { return this._fetch("/api/status").then(r => this._json(r)); }
  /** Pause automatic cleaning at its next checkpoint (lease: renew before it ends). */
  pauseCleaning(leaseSeconds = 90) {
    return this._fetch(`/api/cleaning/pause?lease_seconds=${leaseSeconds}`, { method: "POST" }).then(r => this._json(r));
  }
  resumeCleaning() { return this._fetch("/api/cleaning/resume", { method: "POST" }).then(r => this._json(r)); }
  releaseModels() { return this._fetch("/api/release", { method: "POST" }).then(r => this._json(r)); }
  capabilities() { return this._fetch("/api/capabilities").then(r => this._json(r)); }
  /** Technical report for support (no API keys; the log tail is redacted on the server). */
  diagnostics() { return this._fetch("/api/diagnostics").then(r => this._json(r)); }
  /** Every background task of this run in one list (chapters, pages, AutoPilot, downloads). */
  tasks() { return this._fetch("/api/tasks").then(r => this._json(r)); }

  /** Submit one page; options: {maskBlob, autoDetect, engine, minConfidence, dilatePx, marginPx} */
  async submit(imageBlob, o = {}) {
    const fd = new FormData();
    fd.append("image", imageBlob, imageBlob.name || "page.png");
    if (o.maskBlob) fd.append("mask", o.maskBlob, "mask.png");
    if (o.autoDetect !== undefined) fd.append("auto_detect", String(o.autoDetect));
    if (o.engine) fd.append("engine", o.engine);
    if (o.minConfidence !== undefined) fd.append("min_confidence", String(o.minConfidence));
    if (o.dilatePx !== undefined) fd.append("dilate_px", String(o.dilatePx));
    if (o.marginPx !== undefined) fd.append("margin_px", String(o.marginPx));
    if (o.cleanFreeText !== undefined) fd.append("clean_free_text", String(o.cleanFreeText));
    if (o.performance) fd.append("performance", o.performance);
    if (o.replaces) fd.append("replaces", o.replaces);   // chapter of the previous cleanup of this page (M12b3e)
    const body = await this._fetch("/api/jobs", { method: "POST", body: fd }).then(r => this._json(r));
    return body.job;
  }

  /** Submit a chapter of image files for sequential local processing. */
  async submitBatch(files, o = {}) {
    const fd = new FormData();
    for (const file of files) {
      const name = file.chapterPath || file.webkitRelativePath || file.name || "page.png";
      fd.append("files", file, name);
    }
    if (o.chapterName) fd.append("chapter_name", o.chapterName);
    if (o.autoDetect !== undefined) fd.append("auto_detect", String(o.autoDetect));
    if (o.engine) fd.append("engine", o.engine);
    if (o.minConfidence !== undefined) fd.append("min_confidence", String(o.minConfidence));
    if (o.dilatePx !== undefined) fd.append("dilate_px", String(o.dilatePx));
    if (o.marginPx !== undefined) fd.append("margin_px", String(o.marginPx));
    if (o.cleanFreeText !== undefined) fd.append("clean_free_text", String(o.cleanFreeText));
    if (o.performance) fd.append("performance", o.performance);
    if (o.scanOnly) fd.append("scan_only", "true");
    if (o.joinPages !== undefined) fd.append("join_pages", String(o.joinPages));
    const body = await this._fetch("/api/batches", { method: "POST", body: fd, signal: o.signal })
      .then(r => this._json(r));
    return body.batch;
  }

  async job(id) { return (await this._fetch(`/api/jobs/${id}`).then(r => this._json(r))).job; }
  cancel(id) { return this._fetch(`/api/jobs/${id}`, { method: "DELETE" }).then(r => this._json(r)); }
  /** summary: counts only, without the per-page list (light polling of chapters with thousands of pages). */
  async batch(id, { summary = false } = {}) {
    return (await this._fetch(`/api/batches/${id}${summary ? "?summary=1" : ""}`).then(r => this._json(r))).batch;
  }
  cancelBatch(id) { return this._fetch(`/api/batches/${id}`, { method: "DELETE" }).then(r => this._json(r)); }
  async interruptedBatches() { return (await this._fetch("/api/batches/interrupted").then(r => this._json(r))).batches || []; }
  discardBatch(id) { return this._post(`/api/batches/${id}/discard`, {}); }
  chapterStorage() { return this._fetch("/api/batches/storage").then(r => this._json(r)); }
  discardBatches(ids) { return this._post("/api/batches/discard", { ids }); }
  async keptBatches() { return (await this._fetch("/api/batches/kept").then(r => this._json(r))).batches || []; }
  /** Fonts imported in the browser, kept on the server too (toonix/api/fonts.py) so AutoPilot can letter with them. */
  fontList() { return this._fetch("/api/fonts").then(r => this._json(r)); }
  uploadFont(family, data) {
    return this._fetch(`/api/fonts/${encodeURIComponent(family)}`, { method: "PUT", headers: { "Content-Type": "application/octet-stream" }, body: data })
      .then(r => this._json(r));
  }
  deleteFont(family) { return this._fetch(`/api/fonts/${encodeURIComponent(family)}`, { method: "DELETE" }).then(r => this._json(r)); }
  /** Translation Memory (toonix/core/translation_memory.py): {entries}. project: id | "none" | omitted (all). */
  translationMemory({ project, target, q } = {}) {
    const query = new URLSearchParams(Object.entries({ project, target, q }).filter(([, v]) => v !== undefined && v !== ""));
    return this._fetch(`/api/translation-memory${query.size ? `?${query}` : ""}`).then(r => this._json(r));
  }
  updateTranslationMemory(id, changes) { return this._send("PATCH", `/api/translation-memory/${encodeURIComponent(id)}`, changes); }
  deleteTranslationMemory(id) { return this._fetch(`/api/translation-memory/${encodeURIComponent(id)}`, { method: "DELETE" }).then(r => this._json(r)); }
  /** AutoPilot (toonix/api/autopilot.py): state with progress and, when finished, the Page Inspector result. */
  autopilot(id) { return this._fetch(`/api/batches/${id}/autopilot`).then(r => this._json(r)); }
  startAutopilot(id, options) { return this._post(`/api/batches/${id}/autopilot`, options); }
  cancelAutopilot(id) { return this._post(`/api/batches/${id}/autopilot/cancel`, {}); }
  reviewAutopilotPage(id, page, reviewed = true) { return this._post(`/api/batches/${id}/autopilot/review`, { page, reviewed }); }
  async resumeBatch(id) { return (await this._post(`/api/batches/${id}/resume`, {})).batch; }

  async blob(id, kind = "result") {
    const res = await this._fetch(`/api/jobs/${id}/${kind}`);
    if (!res.ok) await this._json(res);
    return res.blob();
  }

  async batchBlob(id) {
    const res = await this._fetch(`/api/batches/${id}/result`);
    if (!res.ok) await this._json(res);
    return res.blob();
  }

  async batchPage(id, pageNumber, { original = false } = {}) {
    const query = original ? "?original=true" : "";
    const res = await this._fetch(`/api/batches/${id}/pages/${pageNumber}${query}`);
    if (!res.ok) await this._json(res);
    return res.blob();
  }

  /** Continuous-page layout: {pages:[{page,w,h,offset,segment}], total_height}. */
  chapterLayout(id) { return this._fetch(`/api/batches/${id}/layout`).then(r => this._json(r)); }

  /** One stroke across pages: op restore|reconstruct|paint, body {strokes:[{size, points:[[x, y_global]]}], color?}. -> {pages, history, redo}; 422 = pages of different widths. */
  spanEdit(id, op, body) { return this._post(`/api/batches/${id}/span/${op}`, body); }

  batchPageUrl(id, pageNumber, { original = false } = {}) {
    const query = original ? "?original=true" : "";
    return `${this.base}/api/batches/${id}/pages/${pageNumber}${query}`;
  }

  /** Copy original pixels back onto a cleaned chapter page. strokes: [{size, points:[[x,y],...]}] in image pixels. */
  async restoreBatchPage(id, pageNumber, strokes) {
    const res = await this._fetch(`/api/batches/${id}/pages/${pageNumber}/restore`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ strokes }),
    });
    return (await this._json(res)).batch;
  }

  /** Local AI reconstruction of the painted area of a chapter page (saved on the server). */
  async reconstructBatchPage(id, pageNumber, strokes) {
    const res = await this._fetch(`/api/batches/${id}/pages/${pageNumber}/reconstruct`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ strokes }),
    });
    return this._json(res);
  }

  /** Undo the last saved edit (repair or reconstruction) of a chapter page. */
  async undoBatchPage(id, pageNumber) {
    const res = await this._fetch(`/api/batches/${id}/pages/${pageNumber}/undo`, { method: "POST" });
    return this._json(res);
  }

  /** Re-apply the edit removed by the last undo of a chapter page. */
  async redoBatchPage(id, pageNumber) {
    const res = await this._fetch(`/api/batches/${id}/pages/${pageNumber}/redo`, { method: "POST" });
    return this._json(res);
  }

  /** -> {undo, redo}: edits of the page that can be undone/redone (kept on the server). */
  async pageHistory(id, pageNumber) {
    return this._json(await this._fetch(`/api/batches/${id}/pages/${pageNumber}/history`));
  }

  /** Manual cleaner: fill the strokes with one flat colour ("#rrggbb"), no AI. */
  async paintBatchPage(id, pageNumber, strokes, color) {
    const res = await this._fetch(`/api/batches/${id}/pages/${pageNumber}/paint`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ strokes, color }),
    });
    return this._json(res);
  }

  /** Text read (OCR) from the ORIGINAL page, one line per detected box, in reading order. */
  /** OCR of one box (page pixels) on the ORIGINAL page: manual correction of the detected boxes. */
  ocrBox(id, pageNumber, box, source) {
    return this._fetch(`/api/batches/${id}/pages/${pageNumber}/ocr/box`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ box, source }),
    }).then(r => this._json(r));
  }

  async pageOcr(id, pageNumber, source) {
    const res = await this._fetch(`/api/batches/${id}/pages/${pageNumber}/ocr${source ? `?source=${encodeURIComponent(source)}` : ""}`);
    return (await this._json(res)).lines;
  }

  // ---- projects (.wcu) ----
  _post(path, body) {
    return this._fetch(path, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}),
    }).then(r => this._json(r));
  }
  // First run + guided tutorial (toonix/api/onboarding.py)
  async onboarding() { return (await this._fetch("/api/onboarding").then(r => this._json(r))).onboarding; }
  async saveOnboarding(body) { return (await this._post("/api/onboarding", body)).onboarding; }
  onboardingRecommendation() { return this._fetch("/api/onboarding/recommendation").then(r => this._json(r)); }
  applyRecommendedSettings(mode) { return this._post("/api/onboarding/preconfig", { mode }); }
  projects() { return this._fetch("/api/projects").then(r => this._json(r)).then(d => d.projects); }
  createProject(name) { return this._post("/api/projects", { name }).then(d => d.project); }
  renameProject(id, name) { return this._post(`/api/projects/${id}/rename`, { name }).then(d => d.project); }
  setProjectSeries(id, series) { return this._post(`/api/projects/${id}/series`, { series }).then(d => d.project); }
  duplicateProject(id) { return this._post(`/api/projects/${id}/duplicate`, {}).then(d => d.project); }
  deleteProject(id) { return this._fetch(`/api/projects/${id}`, { method: "DELETE" }).then(r => this._json(r)); }
  openProject(id) { return this._post(`/api/projects/${id}/open`, {}); }
  /** body: {batch_id?, chapter_name?, client, reason}. 409 = another save is running. */
  saveProject(id, body) { return this._post(`/api/projects/${id}/save`, body); }
  projectVersions(id) { return this._fetch(`/api/projects/${id}/versions`).then(r => this._json(r)).then(d => d.versions); }
  restoreProjectVersion(id, n) { return this._post(`/api/projects/${id}/versions/${n}/restore`, {}).then(d => d.project); }
  projectExportUrl(id) { return `${this.base}/api/projects/${id}/export`; }
  importProject(file) {
    return this._fetch("/api/projects/import", { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file })
      .then(r => this._json(r)).then(d => d.project);
  }
  projectSession() { return this._fetch("/api/projects/session").then(r => this._json(r)); }
  touchProjectSession(projectId, batchId) { return this._post("/api/projects/session", { project_id: projectId, batch_id: batchId }); }
  closeProjectSession() { return this._post("/api/projects/session/close", {}); }

  // ---- shared region scanner (cleaning + translation use the same regions) ----
  _regionsBase(batchId, page) { return `/api/batches/${batchId}/pages/${page}`; }
  _send(method, path, body) {
    return this._fetch(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) })
      .then(r => this._json(r));
  }
  /** -> {page, width, height, regions: [{id, kind, box, contour, text_box, area, text, translation, clean, translate}]} */
  regions(batchId, page) { return this._fetch(`${this._regionsBase(batchId, page)}/regions`).then(r => this._json(r)); }
  scanPage(batchId, page) { return this._post(`${this._regionsBase(batchId, page)}/scan`, {}); }
  scanChapter(batchId, { pages, force = false } = {}) { return this._post(`/api/batches/${batchId}/scan`, { pages, force }); }
  /** target: the language selected now; pages translated for another one report `outdated`. */
  regionSummary(batchId, target = null) {
    const query = target ? `?target=${encodeURIComponent(target)}` : "";
    return this._fetch(`/api/batches/${batchId}/regions/summary${query}`).then(r => this._json(r));
  }
  addRegion(batchId, page, box, kind) { return this._post(`${this._regionsBase(batchId, page)}/regions`, { box, kind }); }
  updateRegion(batchId, page, id, changes) { return this._send("PATCH", `${this._regionsBase(batchId, page)}/regions/${id}`, changes); }
  deleteRegion(batchId, page, id) { return this._send("DELETE", `${this._regionsBase(batchId, page)}/regions/${id}`); }
  // source = the source language setting: Korean / Japanese / Chinese are read with the advanced OCR
  ocrRegions(batchId, page, { ids, force = false, source } = {}) { return this._post(`${this._regionsBase(batchId, page)}/regions/ocr`, { ids, force, source }); }
  // asProposal: the result waits in region.proposal for accept/reject; onlyFailed: only regions that failed
  translateRegions(batchId, page, { ids, source = "auto", target = "pt-BR", engine = "online", context = true, keepEdited = false, model,
                                    asProposal = false, onlyFailed = false, onlyPending = false, origin, instruction } = {}) {
    return this._post(`${this._regionsBase(batchId, page)}/regions/translate`, { ids, source, target, engine, context, keep_edited: keepEdited, model,
                                                                                as_proposal: asProposal, only_failed: onlyFailed,
                                                                                only_pending: onlyPending, origin, instruction });
  }
  /** AI OCR (Settings → OCR): re-read the regions the local OCR got wrong from image crops; answers are proposals. */
  ocrAssist(batchId, page, { ids, source = "auto", estimateOnly = false } = {}) {
    return this._post(`${this._regionsBase(batchId, page)}/regions/ocr-assist`, { ids, source, estimate_only: estimateOnly });
  }
  ocrProposal(batchId, page, id, action) { return this._post(`${this._regionsBase(batchId, page)}/regions/${id}/ocr-proposal/${action}`, {}); }
  acceptProposal(batchId, page, id) { return this._post(`${this._regionsBase(batchId, page)}/regions/${id}/proposal/accept`, {}); }
  rejectProposal(batchId, page, id) { return this._post(`${this._regionsBase(batchId, page)}/regions/${id}/proposal/reject`, {}); }
  restoreHistory(batchId, page, id, index) { return this._post(`${this._regionsBase(batchId, page)}/regions/${id}/history/restore`, { index }); }
  /** {work_mode: "interactive"|"auto"|null, initial_translation_done, updated_at} kept in scan/chapter.json. */
  chapterState(batchId) { return this._fetch(`/api/batches/${batchId}/chapter-state`).then(r => this._json(r)); }
  saveChapterState(batchId, changes) { return this._send("PUT", `/api/batches/${batchId}/chapter-state`, changes); }
  /** The Translation plugin's text boxes for a chapter (scan/typeset.json): {doc: {...}|null}. */
  typesetDoc(batchId) { return this._fetch(`/api/batches/${batchId}/typeset`).then(r => this._json(r)); }
  saveTypesetDoc(batchId, doc) { return this._send("PUT", `/api/batches/${batchId}/typeset`, doc); }
  /** Size/cost of translating pages with an external provider: {lines, characters, input_tokens?, cost|null, cost_source, unread}. */
  translationEstimate(batchId, { pages, engine = "api", model, keepEdited = false } = {}) {
    return this._post(`/api/batches/${batchId}/translate/estimate`, { pages, engine, model, keep_edited: keepEdited });
  }
  /** Stop an external-API translation of this chapter between two requests (what was translated is kept). */
  cancelTranslation(batchId) { return this._post(`/api/batches/${batchId}/translate/cancel`, {}); }

  // ---- external translation providers (BYOK): keys are sent once and never come back ----
  /** Smart AI Router: {mode: auto|economy|manual, priority, providers[...]} (no keys). */
  translationRouter() { return this._fetch("/api/translate/router").then(r => this._json(r)); }
  saveTranslationRouter(changes) { return this._send("PUT", "/api/translate/router", changes); }
  translationProviders() { return this._fetch("/api/translate/providers").then(r => this._json(r)); }
  saveTranslationProvider(id, body) { return this._send("PUT", `/api/translate/providers/${encodeURIComponent(id)}`, body); }
  removeTranslationProviderKey(id) { return this._fetch(`/api/translate/providers/${encodeURIComponent(id)}/key`, { method: "DELETE" }).then(r => this._json(r)); }
  setDefaultTranslationProvider(id) {
    return id ? this._post(`/api/translate/providers/${encodeURIComponent(id)}/default`, {})
      : this._fetch("/api/translate/providers/default", { method: "DELETE" }).then(r => this._json(r));
  }
  translationProviderModels(id, body = {}) { return this._post(`/api/translate/providers/${encodeURIComponent(id)}/models`, body).then(d => d.models); }
  testTranslationProvider(id, body = {}) { return this._post(`/api/translate/providers/${encodeURIComponent(id)}/test`, body); }
  translationUsage(limit = 30) { return this._fetch(`/api/translate/usage?limit=${limit}`).then(r => this._json(r)); }
  clearTranslationUsage() { return this._fetch("/api/translate/usage", { method: "DELETE" }).then(r => this._json(r)); }
  skipPage(batchId, page, skipped = true) { return this._post(`${this._regionsBase(batchId, page)}/skip`, { skipped }); }
  deletePage(batchId, page) { return this._send("DELETE", this._regionsBase(batchId, page)).then(d => d.batch); }
  /** Automatic cleaning of one page again from its original (undoable). options: {minConfidence, dilatePx, engine, cleanFreeText, performance} */
  recleanPage(batchId, page, o = {}) {
    const body = {};
    if (o.minConfidence !== undefined) body.min_confidence = o.minConfidence;
    if (o.dilatePx !== undefined) body.dilate_px = o.dilatePx;
    if (o.engine) body.engine = o.engine;
    if (o.cleanFreeText !== undefined) body.clean_free_text = o.cleanFreeText;
    if (o.performance) body.performance = o.performance;
    return this._post(`${this._regionsBase(batchId, page)}/reclean`, body);
  }
  cleanRegions(batchId, page, { ids } = {}) { return this._post(`${this._regionsBase(batchId, page)}/regions/clean`, { ids }); }

  // ---- machine translation (OCR lines) ----
  translationLanguages() { return this._fetch("/api/translate/languages").then(r => this._json(r)); }
  /** -> {translations: [string|null], detected, detected_name, provider, failed}. 503 when offline. */
  translateTexts(texts, { source = "auto", target = "pt-BR", engine = "online", context = true } = {}) {
    return this._post("/api/translate", { texts, source, target, engine, context });
  }
  /** Engines + offline models: {engines: [{id, label, offline, ready, model?}], runtime, models_dir}. */
  translationEngines() { return this._fetch("/api/translate/engines").then(r => this._json(r)); }
  installTranslationModel(id) { return this._post(`/api/translate/models/${id}/install`, {}).then(d => d.model); }
  removeTranslationModel(id) { return this._fetch(`/api/translate/models/${id}`, { method: "DELETE" }).then(r => this._json(r)).then(d => d.model); }
  translationGlossary() { return this._fetch("/api/translate/glossary").then(r => this._json(r)).then(d => d.entries); }
  saveTranslationGlossary(entries) {
    return this._fetch("/api/translate/glossary", {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ entries }),
    }).then(r => this._json(r)).then(d => d.entries);
  }
  /** Parse+merge an uploaded glossary file (CSV/TXT/JSON). -> {entries, added, skipped}. */
  importTranslationGlossary(file, { merge = true, batchId = null } = {}) {
    const name = encodeURIComponent(file.name || "glossary");
    const root = batchId ? `/api/batches/${encodeURIComponent(batchId)}/glossary` : "/api/translate/glossary";
    return this._fetch(`${root}/import?merge=${merge}&filename=${name}`, {
      method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file,
    }).then(r => this._json(r));
  }
  glossaryExportUrl(format = "json", batchId = null) {
    const root = batchId ? `/api/batches/${encodeURIComponent(batchId)}/glossary` : "/api/translate/glossary";
    return `${this.base}${root}/export?format=${format}`;
  }
  projectGlossary(batchId) { return this._fetch(`/api/batches/${encodeURIComponent(batchId)}/glossary`).then(r => this._json(r)).then(d => d.entries); }
  saveProjectGlossary(batchId, entries) {
    return this._fetch(`/api/batches/${encodeURIComponent(batchId)}/glossary`, {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ entries }),
    }).then(r => this._json(r)).then(d => d.entries);
  }

  // ---- settings (server side) + official store ----
  settings() { return this._fetch("/api/settings").then(r => this._json(r)); }
  /** {engines: [{id, name, installed, note}], selected, loaded, install: {state, error, log}} */
  ocrEngines() { return this._fetch("/api/ocr/engines").then(r => this._json(r)); }
  installEasyOcr() { return this._fetch("/api/ocr/engines/easyocr/install", { method: "POST" }).then(r => this._json(r)); }
  setSettings(values) {
    return this._fetch("/api/settings", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(values),
    }).then(r => this._json(r));
  }
  /** updates (M12b2): {configured, supported, channel, current, platform, state, offer, received, total, error, file} */
  /** Phone access (toonix/api/mobile.py): off by default; refused when called from the phone. */
  mobileStatus() { return this._fetch("/api/mobile").then(r => this._json(r)); }
  enableMobile(hours) { return this._post("/api/mobile/enable", { hours }); }
  disableMobile() { return this._post("/api/mobile/disable", {}); }
  updateStatus() { return this._fetch("/api/update").then(r => this._json(r)); }
  checkUpdate() { return this._fetch("/api/update/check", { method: "POST" }).then(r => this._json(r)); }
  downloadUpdate() { return this._fetch("/api/update/download", { method: "POST" }).then(r => this._json(r)); }
  /** the server re-checks everything; `version` only confirms which ready update the user agreed to */
  installUpdate(version) {
    return this._fetch("/api/update/install", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version, confirm: true }),
    }).then(r => this._json(r));
  }
  store() { return this._fetch("/api/store").then(r => this._json(r)); }
  storeInstall(id) { return this._fetch(`/api/store/${encodeURIComponent(id)}/install`, { method: "POST" }).then(r => this._json(r)); }
  storeUninstall(id) { return this._fetch(`/api/store/${encodeURIComponent(id)}/uninstall`, { method: "POST" }).then(r => this._json(r)); }

  // ---- plugins ----
  plugins() { return this._fetch("/api/plugins").then(r => this._json(r)); }
  setPluginEnabled(id, enabled) {
    return this._fetch(`/api/plugins/${encodeURIComponent(id)}/enabled`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled }),
    }).then(r => this._json(r));
  }
  setPluginAccess(id, scope, granted) {
    return this._fetch(`/api/plugins/${encodeURIComponent(id)}/access`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ scope, granted }),
    }).then(r => this._json(r));
  }
  /** Start loading the AI models in the background; keeps them loaded for keepSeconds. */
  warmModels(keepSeconds = 300) {
    return this._fetch(`/api/models/warm?keep_seconds=${keepSeconds}`, { method: "POST" }).then(r => this._json(r));
  }
  removePlugin(id) { return this._fetch(`/api/plugins/${encodeURIComponent(id)}`, { method: "DELETE" }).then(r => this._json(r)); }
  installPlugin(zipFile) {
    return this._fetch("/api/plugins", { method: "POST", headers: { "Content-Type": "application/zip" }, body: zipFile })
      .then(r => this._json(r));
  }

  /** Detected balloons/captions of a chapter page where translated text can go. */
  async textAreas(id, pageNumber) {
    const res = await this._fetch(`/api/batches/${id}/pages/${pageNumber}/text-areas`);
    return (await this._json(res)).areas;
  }

  /** The page without typeset text (used while editing a translation). */
  async textBase(id, pageNumber) {
    const res = await this._fetch(`/api/batches/${id}/pages/${pageNumber}/text-base?v=${Date.now()}`);
    if (!res.ok) await this._json(res);
    return res.blob();
  }

  /** Save a transparent PNG text layer (page size) over the text-free page. */
  async typesetPage(id, pageNumber, layerBlob) {
    const res = await this._fetch(`/api/batches/${id}/pages/${pageNumber}/typeset`, {
      method: "POST", headers: { "Content-Type": "image/png" }, body: layerBlob,
    });
    return this._json(res);
  }

  async removeTypeset(id, pageNumber) {
    const res = await this._fetch(`/api/batches/${id}/pages/${pageNumber}/typeset`, { method: "DELETE" });
    return this._json(res);
  }

  /** Whole chapter joined into long vertical strips (ZIP). o: {mode, value, maxHeight, format} */
  async stitchedChapter(id, o = {}) {
    const query = new URLSearchParams({
      mode: o.mode || "pages", value: String(o.value ?? 10), max_height: String(o.maxHeight ?? 0), format: o.format || "png",
    });
    const res = await this._fetch(`/api/batches/${id}/stitched?${query}`);
    if (!res.ok) await this._json(res);
    return res.blob();
  }

  /** Submit and poll a chapter. Fetch the archive only when the user chooses to download it. */
  async cleanBatch(files, { onProgress, pollMs = 700, signal, ...opts } = {}) {
    return this.watchBatch(await this.submitBatch(files, { ...opts, signal }), { onProgress, pollMs, signal });
  }

  /** Poll a batch (new or resumed) until final. "interrupted" is not final: resume flips it back to running. */
  async watchBatch(batch, { onProgress, pollMs = 700, signal } = {}) {
    onProgress?.(batch);
    const abort = () => this.cancelBatch(batch.id).catch(() => {});
    if (signal?.aborted) {
      abort();
      throw new ToonixError("Cancelled", { code: "cancelled" });
    }
    signal?.addEventListener("abort", abort, { once: true });
    try {
      while (!["done", "failed", "cancelled"].includes(batch.status)) {
        if (signal?.aborted) throw new ToonixError("Cancelled", { code: "cancelled" });
        await new Promise(resolve => setTimeout(resolve, pollMs));
        batch = await this.batch(batch.id, { summary: true });
        onProgress?.(batch);
      }
      batch = await this.batch(batch.id);          // the full page list, once, at the end
      if (batch.status !== "done") {
        throw new ToonixError(batch.message || `Chapter ${batch.status}`, { code: batch.status });
      }
      return { batch };
    } finally {
      signal?.removeEventListener("abort", abort);
    }
  }

  /** Submit, poll until finished, return {resultBlob, maskBlob, stats, job}. Throws ToonixError on failure. */
  async clean(imageBlob, { onProgress, pollMs = 400, signal, ...opts } = {}) {
    let job = await this.submit(imageBlob, opts);
    onProgress?.(job.progress, job.message);
    const abort = () => this.cancel(job.id).catch(() => {});
    if (signal?.aborted) {
      abort();
      throw new ToonixError("Cancelled", { code: "cancelled" });
    }
    signal?.addEventListener("abort", abort, { once: true });
    try {
      while (!["done", "failed", "cancelled"].includes(job.status)) {
        if (signal?.aborted) throw new ToonixError("Cancelled", { code: "cancelled" });
        await new Promise(r => setTimeout(r, pollMs));
        job = await this.job(job.id);
        onProgress?.(job.progress, job.message);
      }
      if (job.status !== "done") {
        throw new ToonixError(job.error?.message || `Job ${job.status}`, { code: job.error?.code || job.status });
      }
      const [resultBlob, maskBlob] = await Promise.all([this.blob(job.id, "result"), this.blob(job.id, "mask")]);
      return { resultBlob, maskBlob, stats: job.stats, job };
    } finally {
      signal?.removeEventListener("abort", abort);
    }
  }
}
