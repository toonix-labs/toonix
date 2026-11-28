/* Translation & typesetting service for chapter pages (shown in the Translation workspace).
 *
 * Workflow: load a translation script (.txt) or type directly; "Auto-place" puts each line into the
 * detected balloons in reading order; adjust text boxes on the page; "Apply" saves the text into the
 * pages (server keeps a text-free copy, so applying again replaces the old text, never stacks it).
 *
 * Independent module. The editor only calls
 *   createTypesetter({ api, view, readerTools, getBatchId, getPages, toast, onError, exportBlob, replaceUrl })
 * and reader-tools provides the "Text / translate" (T) tool that turns this module on and off. */
import { buildTemplate, matchScript, parseScript } from "./script.js";
import { DEFAULT_STYLE, drawTextBoxes, ensureFont, layoutText, loadBundledFonts } from "./text-render.js";
import { catalog, importFontFile, isUserFont, removeUserFont, useFontServer } from "./font-library.js";
import { ask } from "./dialogs.js";

// lazy-images swaps far pages for a 1px placeholder: not a real size.
const isLoaded = img => Boolean(img && !img.dataset.lazySrc && img.naturalWidth > 1);
const PAGE = "[data-rt-content] figure[data-page]";
const KEY_PREFIX = "toonix-text-";
const MAX_AGE_MS = 14 * 24 * 3600 * 1000;

const CSS = `
.ts-layer { position: absolute; z-index: 3; pointer-events: none; }
.ts-layer[hidden] { display: none; }
.ts-layer canvas { position: absolute; inset: 0; width: 100%; height: 100%; }
.rt-text .ts-layer { pointer-events: auto; cursor: text; }
.ts-box { position: absolute; box-sizing: border-box; border: 1.5px dashed #2bb3ff; border-radius: 3px; cursor: move; touch-action: none; }
.ts-box:hover { background: #2bb3ff14; }
.ts-box.selected { border: 2px solid #2bb3ff; background: #2bb3ff10; }
.ts-box.empty { border-color: #ff9f2b; }
.ts-box.overflow { border-color: #ff4d4d; border-style: solid; }
.ts-box .ts-handle { position: absolute; right: -7px; bottom: -7px; width: 13px; height: 13px; border: 2px solid #fff; border-radius: 50%;
  background: #2bb3ff; cursor: nwse-resize; box-shadow: 0 1px 4px #0006; }
.ts-box:not(.selected) .ts-handle { display: none; }
.ts-box .ts-index { position: absolute; left: -2px; top: -18px; padding: 0 5px; border-radius: 4px; background: #2bb3ff; color: #00141f;   /* D10: dark number on the box blue (8.0:1; white was 2.33) */
  font: 700 var(--font-size-meta, 11px)/16px system-ui, sans-serif; pointer-events: none; }
.typesetter { position: fixed; z-index: 30; left: 22px; top: 50%; transform: translateY(-50%); width: 252px; max-height: calc(100vh - 40px);
  overflow-y: auto; display: flex; flex-direction: column; gap: 7px; padding: 12px; border: 1px solid var(--line, #3a3e35); border-radius: 8px;
  background: var(--panel, rgba(23,25,22,.97)); color: var(--ink, #eef0e8); box-shadow: var(--shadow-float, 0 12px 34px #0006); font-size: 11px; box-sizing: border-box; }
.typesetter[hidden] { display: none; }
.typesetter.docked { position: static; transform: none; width: auto; max-height: none; height: 100%; border: 0;
  border-left: 1px solid var(--line, #30332c); border-radius: 0; box-shadow: none; background: var(--panel, #171916); }
.typesetter h3 { margin: 0; color: var(--muted, #a2a69c); font-size: var(--font-size-label, 12px); font-weight: 700; letter-spacing: .01em; }   /* D10: no all-caps titles */
.typesetter .ts-section { display: flex; flex-direction: column; gap: 6px; padding-top: 8px; border-top: 1px solid var(--line, #30332c); }
.typesetter .ts-row { display: flex; gap: 6px; align-items: center; }
.typesetter .ts-row > * { flex: 1; min-width: 0; }
.typesetter button { min-height: 30px; padding: 0 8px; border: 1px solid var(--line, #3a3e35); border-radius: 4px; background: var(--panel, #20231e); color: var(--ink, #e3e6dc);
  cursor: pointer; font: inherit; font-weight: 650; }
.typesetter button:hover:not(:disabled) { border-color: var(--color-accent-line, #6f8530); background: var(--color-surface-hover, #262b1d); }
.typesetter button:disabled { opacity: .45; cursor: not-allowed; }
.typesetter button[aria-pressed="true"] { border-color: var(--color-accent-line, #d8fa67); color: var(--color-accent-ink, #d8fa67); background: var(--color-accent-100, #2f3a17); }
.typesetter button.primary { background: var(--color-accent, #d8fa67); border-color: var(--color-accent-line, #d8fa67); color: var(--color-accent-on, #28300f); }
.typesetter button.primary:disabled { background: var(--panel, #20231e); border-color: var(--line, #3a3e35); color: var(--ink, #e3e6dc); }
.typesetter textarea, .typesetter select, .typesetter input[type=number], .typesetter input[list] {
  box-sizing: border-box; width: 100%; min-height: 28px; padding: 4px 7px; border: 1px solid var(--line, #3a3e35); border-radius: 4px;
  background: var(--color-bg, #121410); color: var(--ink, #eef0e8); font: inherit; }
.typesetter textarea { min-height: 64px; resize: vertical; font-size: 12px; line-height: 1.35; }
.typesetter input[type=color] { height: 26px; padding: 0; border: 1px solid var(--line, #3a3e35); border-radius: 4px; background: none; cursor: pointer; }
.typesetter label { color: var(--muted, #c0c4ba); }
.typesetter .ts-check { display: flex; align-items: center; gap: 6px; }
.typesetter .ts-status { color: var(--muted, #a2a69c); font-size: var(--font-size-meta, 11px); line-height: 1.45; }
.typesetter .ts-lines { display: flex; flex-direction: column; gap: 4px; max-height: 150px; overflow-y: auto; }
.typesetter .ts-line { text-align: left; white-space: pre-wrap; font-weight: 500; min-height: 26px; padding: 4px 7px; }
.typesetter .ts-empty-note { color: var(--muted, #7d8276); font-size: var(--font-size-meta, 11px); }
.typesetter .ts-font-row > select { flex: 1 1 auto; }
.typesetter .ts-font-row > button { flex: 0 0 auto; }
.typesetter .ts-font-preview { padding: 6px 8px; border: 1px solid #30332c; border-radius: 3px; background: #fff; color: #111;
  font-size: 18px; line-height: 1.2; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
/* Read Chapter (translation screen): final pages only, no editing outlines. */
.tr-reading .ts-box { display: none; }
.tr-reading .ts-layer { pointer-events: none !important; }
`;

const uid = () => Math.random().toString(36).slice(2, 10);
const clamp = (v, min, max) => Math.min(max, Math.max(min, v));

/* Continuous chapter: a box belongs to one page (local coordinates) but may cross into its neighbours.
 * Each page is still lettered on its own canvas, the size of its image, and draws its own boxes PLUS the
 * parts of neighbours' boxes that reach it, shifted by the chapter layout (GET /api/batches/{id}/layout).
 * So the text is split between the two files at the seam, never cut. Only pages of one width (a layout
 * "segment") share boxes. Same rule on the server: toonix/core/chapter_space.py spill_boxes(). */

/** Boxes of OTHER pages that reach page `number`, as copies in its coordinates. */
export function spillBoxes(lay, pages, number) {
  const me = lay?.[number - 1];
  if (!me) return [];
  const out = [];
  for (const [key, page] of Object.entries(pages || {})) {
    const owner = Number(key), e = lay[owner - 1];
    if (owner === number || !e || e.segment !== me.segment) continue;
    const dy = e.offset - me.offset;
    for (const box of page?.boxes || []) {
      const y = box.y + dy;
      if (y < me.h && y + box.h > 0) out.push({ ...box, y, from: owner });
    }
  }
  return out;
}

/** Pages (other than the owner) that the boxes of page `number` reach. */
export function spillTargets(lay, pages, number) {
  const e = lay?.[number - 1];
  if (!e) return [];
  const out = new Set();
  for (const box of pages?.[number]?.boxes || []) {
    const y0 = e.offset + box.y, y1 = y0 + box.h;
    for (const o of lay) {
      if (o.page !== number && o.segment === e.segment && o.offset < y1 && o.offset + o.h > y0) out.add(o.page);
    }
  }
  return [...out];
}

/** Vertical room of the box's segment, in the owner page's coordinates: [top, bottom). */
export function segmentRange(lay, number) {
  const e = lay?.[number - 1];
  if (!e) return null;
  const seg = lay.filter(o => o.segment === e.segment);
  const last = seg[seg.length - 1];
  return [seg[0].offset - e.offset, last.offset + last.h - e.offset];
}

/** Page holding the box's centre (same segment), with the box's y in that page. null = stays. */
export function ownerOf(lay, number, box) {
  const e = lay?.[number - 1];
  if (!e) return null;
  const cy = e.offset + box.y + box.h / 2;
  const o = lay.find(p => p.segment === e.segment && cy >= p.offset && cy < p.offset + p.h);
  return o && o.page !== number ? { page: o.page, y: Math.round(box.y + e.offset - o.offset) } : null;
}


export function createTypesetter({ api, view, readerTools, getBatchId, getPages, toast = () => {},
                                   onError = () => {}, exportBlob, replaceUrl = () => {}, panelHost = null,
                                   onStatus = () => {}, shouldPrefetch = () => true, settings = null, cleaner = null }) {
  // Project main font (Settings → Translation · fonts): seeds the style of NEW chapters and new
  // boxes. Changing a single balloon's font never touches this.
  const mainStyle = () => {
    const get = (key, fallback) => { try { return settings?.get(key) ?? fallback; } catch { return fallback; } };
    return { font: get("typesetFont", DEFAULT_STYLE.font), bold: get("typesetBold", DEFAULT_STYLE.bold) !== false,
             italic: get("typesetItalic", DEFAULT_STYLE.italic) === true, align: get("typesetAlign", DEFAULT_STYLE.align) || "center" };
  };
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);
  loadBundledFonts().then(() => renderAll());
  useFontServer(api);
  purgeOldDocs();

  let doc = null;            // {pages: {n: {boxes, lines, applied, dirty, w, h}}, style, savedAt}
  let docBatch = null;
  let active = false;
  let selected = null;       // {page, id}
  let drag = null;
  let saveTimer = 0;
  let syncing = null;        // batch id whose server copy is being fetched
  let serverSavedAt = 0;     // savedAt of the server copy this tab last loaded or wrote
  let synced = null;         // batch id whose server copy answered at least once
  let sending = Promise.resolve();
  const areaCache = new Map();
  const layers = new Map();  // figure -> {layer, canvas, boxesEl}
  // Chapter layout (page sizes and offsets): boxes crossing a seam are drawn on both pages (see spillBoxes).
  let lay = null, layFor = null, layLoading = null;
  function loadLayout() {
    const batchId = getBatchId();
    if (!batchId || typeof api?.chapterLayout !== "function") return Promise.resolve(null);
    if (layFor === batchId && (lay || layLoading)) return layLoading || Promise.resolve(lay);
    layFor = batchId; lay = null;
    layLoading = api.chapterLayout(batchId)
      .then(result => { if (layFor === batchId) { lay = result?.pages || null; renderAll(); } return lay; })
      .catch(() => null)
      .finally(() => { layLoading = null; });
    return layLoading;
  }

  // ---- persistence (per chapter, in this browser) ------------------------------------------
  function purgeOldDocs() {
    try {
      for (let i = localStorage.length - 1; i >= 0; i--) {
        const key = localStorage.key(i);
        if (!key?.startsWith(KEY_PREFIX)) continue;
        const saved = JSON.parse(localStorage.getItem(key) || "{}");
        if (!saved.savedAt || Date.now() - saved.savedAt > MAX_AGE_MS) localStorage.removeItem(key);
      }
    } catch { /* storage blocked */ }
  }

  function currentDoc() {
    const batchId = getBatchId();
    if (!batchId) return null;
    if (docBatch !== batchId) {
      docBatch = batchId;
      areaCache.clear();
      selected = null;
      try { doc = JSON.parse(localStorage.getItem(KEY_PREFIX + batchId) || "null"); } catch { doc = null; }
      doc = prepareDoc(doc);
      serverSavedAt = 0;
      synced = null;
      syncFromServer(batchId);
    }
    return doc;
  }

  function prepareDoc(d) {
    if (!d?.pages) d = { pages: {}, style: { ...DEFAULT_STYLE, ...mainStyle() } };   // new chapter: use the main font
    d.style = { ...DEFAULT_STYLE, ...d.style };
    // The main font was changed in Settings while this chapter was closed: new text must use it.
    const main = mainStyle();
    if (d.mainFont !== undefined && d.mainFont !== main.font) d.style.font = main.font;
    d.mainFont = main.font;
    return d;
  }

  // The server copy (scan/typeset.json, saved with projects) is the source of truth; localStorage is a
  // fast cache and the old home of the boxes. Nothing is sent to the server before it answered once for
  // this chapter (`synced`), so an empty doc in a new browser, or a stale one, can never overwrite it.
  async function syncFromServer(batchId, { force = false } = {}) {
    if (typeof api?.typesetDoc !== "function") return;
    syncing = batchId;
    let remote;
    try { remote = (await api.typesetDoc(batchId))?.doc; } catch { remote = undefined; }
    if (docBatch !== batchId) return;
    syncing = null;
    if (remote === undefined) return;                                   // server unreachable: retried on the next save
    synced = batchId;
    serverSavedAt = remote?.savedAt || 0;
    if (remote?.pages && (force || (remote.savedAt || 0) >= (doc.savedAt || 0))) {
      doc = prepareDoc(remote);
      try { localStorage.setItem(KEY_PREFIX + batchId, JSON.stringify(doc)); } catch { /* quota */ }
      renderAll();
    } else if (doc.savedAt) {
      save();                                                           // browser-only chapter: move it to the server
    }
  }

  // AutoPilot changed the boxes after this tab loaded them: keep what this tab had in a backup key, then
  // show the server version.
  function reloadAfterConflict(batchId, rejected) {
    try { localStorage.setItem(`${KEY_PREFIX}conflict-${batchId}`, JSON.stringify(rejected)); } catch { /* quota */ }
    toast("The text boxes were changed by AutoPilot: showing that version. Your last changes were kept in a backup in this browser.");
    if (docBatch === batchId) syncFromServer(batchId, { force: true });
  }

  // One request at a time: each save waits for the previous answer, so it carries the right base.
  function sendToServer(batchId) {
    sending = sending.then(async () => {
      if (docBatch !== batchId || synced !== batchId) return;
      const sent = { ...doc };
      try {
        // baseSavedAt: the server refuses (409) if AutoPilot changed the boxes after we loaded them.
        await api.saveTypesetDoc(batchId, { ...sent, baseSavedAt: serverSavedAt });
        if (docBatch === batchId) serverSavedAt = sent.savedAt;
      } catch (e) {
        if (e?.code === "conflict") reloadAfterConflict(batchId, sent);
        else onError(e, "Could not save the text boxes");
      }
    });
    return sending;
  }

  function save() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      if (!doc || !docBatch) return;
      doc.savedAt = Date.now();
      try { localStorage.setItem(KEY_PREFIX + docBatch, JSON.stringify(doc)); } catch { /* quota */ }
      if (syncing === docBatch || typeof api?.saveTypesetDoc !== "function") return;
      if (synced !== docBatch) { syncFromServer(docBatch); return; }      // the server never answered: ask first
      sendToServer(docBatch);
    }, 250);
  }

  /** Before lettering pages: make sure the boxes are the server's latest (AutoPilot may have run). */
  async function upToDate() {
    const batchId = docBatch;
    if (!batchId || typeof api?.typesetDoc !== "function") return true;
    await sending;
    let remote;
    try { remote = (await api.typesetDoc(batchId))?.doc; } catch { return true; }   // offline: letter what we have
    if (!remote?.pages || (remote.savedAt || 0) <= serverSavedAt || remote.savedAt === doc?.savedAt) return true;
    reloadAfterConflict(batchId, { ...doc });
    return false;
  }

  function pageDoc(number, create = true) {
    const d = currentDoc();
    if (!d) return null;
    if (!d.pages[number] && create) d.pages[number] = { boxes: [], lines: [], applied: false, dirty: false, w: 0, h: 0 };
    return d.pages[number] || null;
  }

  function markDirty(number) {
    const page = pageDoc(number);
    page.dirty = true;
    save();
    refreshPanel();
  }

  // ---- panel ---------------------------------------------------------------------------------
  const panel = document.createElement("aside");
  panel.className = "typesetter";
  panel.hidden = true;
  panel.setAttribute("aria-label", "Translation and text");
  panel.innerHTML = `
    <h3>Translation</h3>
    <div class="ts-row"><button type="button" data-ts="load" title="Load a translation script (.txt)">Load script…</button>
      <button type="button" data-ts="template" title="Download an empty script with one line per detected balloon">Script template</button></div>
    <button type="button" data-ts="autoplace" title="Put the script lines into the detected balloons, in reading order">Auto-place script in balloons</button>
    <div class="ts-status" data-ts="status">Click inside a balloon to add text, or load a script.</div>
    <input type="file" data-ts="file" accept=".txt,text/plain" hidden>
    <div class="ts-section" data-ts="editor">
      <h3>Selected text</h3>
      <textarea data-ts="text" placeholder="Type the translation… (Enter = new line)" aria-label="Text"></textarea>
      <label for="tsFont">Font</label>
      <div class="ts-row ts-font-row">
        <select id="tsFont" data-ts="font" aria-label="Font"></select>
        <button type="button" data-ts="font-add" title="Import a .ttf / .otf font (e.g. CC Wild Words, Anime Ace). Kept in this browser.">+ Font</button>
      </div>
      <div class="ts-font-preview" data-ts="font-preview" aria-hidden="true">Ei! Ação, coração!</div>
      <button type="button" data-ts="font-remove" hidden title="Remove this imported font from Toonix">Remove imported font</button>
      <input type="file" data-ts="font-file" accept=".ttf,.otf,.woff,.woff2" hidden>
      <div class="ts-row">
        <label>Size <input data-ts="size" type="number" min="6" max="400" step="1" aria-label="Font size"></label>
        <label class="ts-check" title="Shrink the text until it fits the box (size = maximum)"><input data-ts="autofit" type="checkbox"> Auto-fit</label>
      </div>
      <div class="ts-row">
        <button type="button" data-ts="bold" aria-pressed="false" title="Bold"><b>B</b></button>
        <button type="button" data-ts="italic" aria-pressed="false" title="Italic"><i>I</i></button>
        <button type="button" data-ts="upper" aria-pressed="false" title="UPPERCASE">AA</button>
        <select data-ts="align" aria-label="Alignment"><option value="center">Center</option><option value="left">Left</option><option value="right">Right</option></select>
      </div>
      <div class="ts-row">
        <label>Text <input data-ts="color" type="color"></label>
        <label>Outline <input data-ts="stroke" type="color"></label>
        <label title="Outline width (0 = none)">Width <input data-ts="strokeWidth" type="number" min="0" max="40" step="1"></label>
      </div>
      <div class="ts-row"><button type="button" data-ts="style-all" title="Use this style for every text in the chapter">Style → all</button>
        <button type="button" data-ts="delete" title="Delete this text box (Del)">Delete box</button></div>
    </div>
    <div class="ts-section" data-ts="fontall">
      <h3>Font of existing text</h3>
      <select data-ts="fontall-select" aria-label="Font to apply"></select>
      <div class="ts-row"><button type="button" data-ts="font-box" title="Only the selected text box">Selected</button>
        <button type="button" data-ts="font-page" title="Every text box of the page in view">This page</button>
        <button type="button" data-ts="font-chapter" title="Every text box of the chapter">Chapter</button></div>
      <div class="ts-status">Changes only the font. Size, colour, outline, alignment and position stay as they are.</div>
    </div>
    <div class="ts-section" data-ts="lines-section">
      <h3 data-ts="lines-title">Lines not placed</h3>
      <div class="ts-lines" data-ts="lines"></div>
    </div>
    <div class="ts-section">
      <button type="button" class="primary" data-ts="apply" title="Save the text into the chapter pages (and the ZIP)">Apply text to pages</button>
      <button type="button" data-ts="remove" title="Remove the saved text from the page in view">Remove text from this page</button>
      <div class="ts-status">Drag a box to move it, the round corner to resize, double-click to edit, Del to delete.
        Applying again replaces the old text (never stacks). Switching to the Cleaner saves automatically.</div>
    </div>`;
  (panelHost || document.body).append(panel);
  if (panelHost) panel.classList.add("docked");
  const $ = name => panel.querySelector(`[data-ts="${name}"]`);
  // Keys typed in the panel must never reach the page shortcuts (B, E, R, T...).
  panel.addEventListener("keydown", event => { if (event.key !== "Escape") event.stopPropagation(); });

  function selectedBox() {
    if (!selected) return null;
    return pageDoc(selected.page, false)?.boxes.find(box => box.id === selected.id) || null;
  }

  function visiblePage() {
    const figures = [...view.querySelectorAll(PAGE)].filter(figure => figure.offsetParent);
    const middle = window.innerHeight / 2;
    let best = null, bestDistance = Infinity;
    for (const figure of figures) {
      const rect = figure.getBoundingClientRect();
      const distance = rect.top <= middle && rect.bottom >= middle ? 0 : Math.min(Math.abs(rect.top - middle), Math.abs(rect.bottom - middle));
      if (distance < bestDistance) { bestDistance = distance; best = figure; }
    }
    return best ? Number(best.dataset.page) : null;
  }

  function refreshPanel() {
    if (!active) return;
    const d = currentDoc();
    if (!d) {   // no chapter yet: nothing to edit or apply
      $("editor").style.display = "none";
      $("lines").innerHTML = '<div class="ts-empty-note">Lines appear here once a chapter is cleaned.</div>';
      $("apply").disabled = true;
      $("remove").disabled = true;
      return;
    }
    const box = selectedBox();
    $("editor").style.display = box ? "" : "none";
    if (box) {
      const st = { ...d.style, ...box.style };
      if (document.activeElement !== $("text")) $("text").value = box.text || "";
      if (document.activeElement !== $("font")) setFontValue(st.font);
      $("font-preview").style.fontFamily = `"${st.font}", "Comic Neue", sans-serif`;
      $("font-remove").hidden = !isUserFont(st.font);
      if (document.activeElement !== $("size")) $("size").value = String(Math.round(st.size));
      $("autofit").checked = st.autoFit;
      $("bold").setAttribute("aria-pressed", String(st.bold));
      $("italic").setAttribute("aria-pressed", String(st.italic));
      $("upper").setAttribute("aria-pressed", String(st.uppercase));
      $("align").value = st.align;
      $("color").value = st.color;
      $("stroke").value = st.stroke;
      if (document.activeElement !== $("strokeWidth")) $("strokeWidth").value = String(st.strokeWidth);
    }
    const number = selected?.page ?? visiblePage();
    const page = number ? pageDoc(number, false) : null;
    const lines = (page?.lines || []).filter(line => line);
    $("lines-title").textContent = number ? `Lines not placed · page ${number}` : "Lines not placed";
    $("lines").innerHTML = lines.length
      ? lines.map((line, i) => `<button type="button" class="ts-line" data-line="${i}" title="Click to add it to the next free balloon">${escapeHtml(line)}</button>`).join("")
      : `<div class="ts-empty-note">${page?.boxes.length ? "All lines of this page are placed." : "No script lines for this page."}</div>`;
    $("lines").dataset.page = number || "";
    const dirty = Object.values(d.pages).filter(p => p.dirty).length;
    $("apply").disabled = dirty === 0;
    $("apply").textContent = dirty ? `Apply text to pages (${dirty})` : "Text saved in the pages";
    $("remove").disabled = !(number && pageDoc(number, false)?.applied);
  }

  const escapeHtml = text => String(text).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

  // ---- per-figure layers ------------------------------------------------------------------------
  function figureLayer(figure) {
    let entry = layers.get(figure);
    if (!entry || !entry.layer.isConnected) {
      const layer = document.createElement("div");
      layer.className = "ts-layer";
      const canvas = document.createElement("canvas");
      const boxesEl = document.createElement("div");
      layer.append(canvas, boxesEl);
      figure.append(layer);
      entry = { layer, canvas, boxesEl };
      layers.set(figure, entry);
    }
    return entry;
  }

  function renderFigure(figure) {
    const img = figure.querySelector("img");
    const number = Number(figure.dataset.page);
    const page = pageDoc(number, false);
    const showLayer = active && isLoaded(img);
    if (!showLayer) {
      const entry = layers.get(figure);
      if (entry) { entry.layer.hidden = true; entry.canvas.width = entry.canvas.height = 0; }
      return;
    }
    const { layer, canvas, boxesEl } = figureLayer(figure);
    layer.hidden = false;
    layer.style.top = `${img.offsetTop}px`;
    layer.style.left = `${img.offsetLeft}px`;
    layer.style.width = `${img.getBoundingClientRect().width}px`;
    layer.style.height = `${img.getBoundingClientRect().height}px`;
    layer.dataset.page = String(number);
    const w = img.naturalWidth, h = img.naturalHeight;
    if (page && (page.w !== w || page.h !== h)) { page.w = w; page.h = h; }
    const boxes = page?.boxes || [];
    if (!lay) loadLayout();
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, w, h);
    // own boxes + the parts of neighbours' boxes crossing into this page (the canvas edge is the file's edge)
    drawTextBoxes(ctx, [...boxes, ...spillBoxes(lay, currentDoc().pages, number)], currentDoc().style);
    // Interactive outlines (percent coordinates, so zoom/resizing never misplaces them).
    const existing = new Map([...boxesEl.children].map(el => [el.dataset.id, el]));
    boxes.forEach((box, index) => {
      let el = existing.get(box.id);
      existing.delete(box.id);
      if (!el) {
        el = document.createElement("div");
        el.className = "ts-box";
        el.dataset.id = box.id;
        el.innerHTML = '<span class="ts-index"></span><span class="ts-handle" title="Resize"></span>';
        boxesEl.append(el);
      }
      el.style.left = `${box.x / w * 100}%`;
      el.style.top = `${box.y / h * 100}%`;
      el.style.width = `${box.w / w * 100}%`;
      el.style.height = `${box.h / h * 100}%`;
      el.classList.toggle("selected", selected?.page === number && selected.id === box.id);
      el.classList.toggle("empty", !String(box.text || "").trim());
      // text larger than its box is drawn past the box (and may be cut): say so instead
      const overflow = Boolean(String(box.text || "").trim())
        && !layoutText(ctx, box, { ...DEFAULT_STYLE, ...currentDoc().style, ...(box.style || {}) }).fits;
      el.classList.toggle("overflow", overflow);
      el.title = overflow ? "The text does not fit in this box: make the box bigger or the font smaller" : "";
      el.querySelector(".ts-index").textContent = String(index + 1);
    });
    existing.forEach(el => el.remove());
    if (!page || active) syncBaseImage(figure, number);
  }

  let renderQueued = false;
  function renderAll() {
    if (renderQueued) return;
    renderQueued = true;
    requestAnimationFrame(() => {
      renderQueued = false;
      if (!getBatchId()) { refreshPanel(); return; }
      for (const figure of view.querySelectorAll(PAGE)) renderFigure(figure);
      refreshPanel();
    });
  }

  function renderPage(number) {
    // the neighbours too: they draw the parts of this page's boxes that cross the seam
    const pages = new Set([number - 1, number, number + 1, ...spillTargets(lay, currentDoc()?.pages, number)]);
    for (const n of pages) for (const figure of view.querySelectorAll(`${PAGE}[data-page="${n}"]`)) renderFigure(figure);
  }

  // ---- show the text-free page while editing pages that already have saved text ---------------
  async function syncBaseImage(figure, number) {
    const img = figure.querySelector("img");
    const page = pageDoc(number, false);
    if (!img || !active || !page?.applied || img.dataset.tsBase || img.dataset.tsSwapping) return;
    img.dataset.tsSwapping = "1";
    try {
      const blob = await api.textBase(getBatchId(), number);
      if (!active || !img.isConnected) return;
      img.dataset.tsOrig = img.src;
      img.dataset.tsBase = URL.createObjectURL(blob);
      img.src = img.dataset.tsBase;
    } catch (error) { onError(error, "Could not load the page without text"); }
    finally { delete img.dataset.tsSwapping; }
  }

  async function restoreImages() {
    const swapped = [...view.querySelectorAll(`${PAGE} img[data-ts-base], ${PAGE} img[data-ts-stale]`)];
    await Promise.all(swapped.map(async img => {
      const original = img.dataset.tsOrig || img.src;
      const baseUrl = img.dataset.tsBase;
      delete img.dataset.tsBase;
      delete img.dataset.tsOrig;
      delete img.dataset.tsStale;
      const number = Number(img.closest("figure").dataset.page);
      if (original?.startsWith("blob:")) {     // side by side keeps blob URLs owned by the editor
        try {
          const fresh = URL.createObjectURL(await api.batchPage(getBatchId(), number));
          img.src = fresh;
          replaceUrl(original, fresh);
          URL.revokeObjectURL(original);
        } catch (error) { onError(error, "Could not reload the page"); }
      } else if (original) {
        const clean = original.replace(/([?&])v=\d+&?/, "$1").replace(/[?&]$/, "");
        img.src = `${clean}${clean.includes("?") ? "&" : "?"}v=${Date.now()}`;
      }
      if (baseUrl) URL.revokeObjectURL(baseUrl);
    }));
  }

  // ---- text areas (detected balloons) --------------------------------------------------------
  function areasFor(number) {
    if (!areaCache.has(number)) {
      areaCache.set(number, api.textAreas(getBatchId(), number).catch(error => { areaCache.delete(number); throw error; }));
    }
    return areaCache.get(number);
  }

  function newBox(number, rect, text, extra = {}) {
    const d = currentDoc();
    const box = { id: uid(), x: Math.round(rect.x), y: Math.round(rect.y), w: Math.round(rect.w), h: Math.round(rect.h),
      text: text || "", style: { ...d.style }, ...extra };
    pageDoc(number).boxes.push(box);
    return box;
  }

  async function placeIntoNextBalloon(number, text) {
    const page = pageDoc(number);
    let areas = [];
    try { areas = (await areasFor(number)).filter(area => area.kind === "balloon"); } catch (error) { onError(error, "Balloon detection failed"); }
    const used = area => page.boxes.some(box => Math.abs(box.x - area.x) < 6 && Math.abs(box.y - area.y) < 6);
    const area = areas.find(a => !used(a));
    if (area) return newBox(number, area, text, { auto: true });
    const w = page.w || 800;
    const figure = view.querySelector(`${PAGE}[data-page="${number}"]`);
    const rect = figure?.getBoundingClientRect();
    const scale = rect ? (page.w || w) / rect.width : 1;
    const centreY = rect ? clamp((window.innerHeight / 2 - rect.top) * scale, 0, (page.h || w) - 1) : w / 2;
    return newBox(number, { x: w * 0.3, y: centreY - w * 0.08, w: w * 0.4, h: w * 0.16 }, text);
  }

  /** Place reviewed lines (from the OCR panel's OK) as text boxes on a page. Boxes placed by a
   *  previous OK on that page are replaced; the user's own boxes are kept. Returns the count. */
  function placeBoxes(number, items) {
    const page = pageDoc(number);
    if (!page) return 0;
    // Translating again replaces the TEXT of a line but keeps what the user set on its box: font, size,
    // colour, outline, alignment and (if it was moved by hand) the position.
    const previous = new Map(page.boxes.filter(box => box.ocr && box.lineId).map(box => [box.lineId, box]));
    page.boxes = page.boxes.filter(box => !box.ocr);
    for (const item of items) {
      const old = item.lineId ? previous.get(item.lineId) : null;
      if (!old) {
        const box = newBox(number, item.rect, item.text, { ocr: true, lineId: item.lineId || null, placedText: item.text });
        if (item.style) box.style = { ...box.style, ...item.style };
        continue;
      }
      // text typed on the box itself (it differs from what was placed last time) is the user's: kept
      const edited = "placedText" in old && old.text !== old.placedText;
      const box = { ...old, text: edited ? old.text : item.text, placedText: item.text };
      if (!old.moved) Object.assign(box, { x: Math.round(item.rect.x), y: Math.round(item.rect.y), w: Math.round(item.rect.w), h: Math.round(item.rect.h) });
      page.boxes.push(box);
    }
    page.dirty = true;
    save();
    renderPage(number);
    refreshPanel();
    return items.length;
  }

  /** Remove placed translation boxes whose region no longer exists (e.g. duplicate regions removed). */
  function pruneOcrBoxes(number, keepIds) {
    const page = pageDoc(number, false);
    if (!page?.boxes) return 0;
    const keep = new Set(keepIds);
    const before = page.boxes.length;
    // only boxes placed from scanner regions (ids "r…"); older OCR-panel boxes are left alone
    page.boxes = page.boxes.filter(box => !box.ocr || !/^r[0-9a-f]{6,}$/.test(box.lineId || "") || keep.has(box.lineId));
    const removed = before - page.boxes.length;
    if (removed) { page.dirty = true; save(); renderPage(number); refreshPanel(); }
    return removed;
  }

  /** OCR/translation boxes already on a page (by OCR line id). */
  function ocrBoxes(number) {
    return (pageDoc(number, false)?.boxes || []).filter(box => box.ocr);
  }

  /** Live update of one OCR line's box after the user corrects its translation. */
  function setOcrBoxText(number, lineId, text) {
    const page = pageDoc(number, false);
    const box = page?.boxes.find(item => item.ocr && item.lineId === lineId);
    if (!box) return false;
    box.text = text;
    box.placedText = text;           // the line's translation changed: not an edit made on the box itself
    page.dirty = true;
    save();
    renderPage(number);
    refreshPanel();
    return true;
  }

  function removeOcrBox(number, lineId) {
    const page = pageDoc(number, false);
    if (!page) return;
    const before = page.boxes.length;
    page.boxes = page.boxes.filter(box => !(box.ocr && box.lineId === lineId));
    if (page.boxes.length !== before) { page.dirty = true; save(); renderPage(number); refreshPanel(); }
  }

  // ---- script ----------------------------------------------------------------------------------
  function loadScriptText(text, fileName = "script") {
    const parsed = parseScript(text);
    if (!parsed.length) { toast("No translation lines found in this file."); return; }
    const files = getPages().map(page => page.file);
    const matched = matchScript(parsed, files);
    let total = 0;
    for (const [number, lines] of matched) {
      const page = pageDoc(number);
      page.lines = lines;
      total += lines.filter(Boolean).length;
    }
    save();
    $("status").textContent = `${fileName}: ${total} lines for ${matched.size} of ${files.length} pages. Click "Auto-place" or click a line.`;
    refreshPanel();
    toast(`Script loaded: ${total} lines on ${matched.size} pages.`);
  }

  async function autoPlace() {
    const d = currentDoc();
    const numbers = Object.keys(d.pages).map(Number).filter(n => d.pages[n].lines?.some(Boolean)).sort((a, b) => a - b);
    if (!numbers.length) { toast("Load a script first (or click a balloon and type)."); return; }
    $("autoplace").disabled = true;
    let placed = 0, left = 0;
    try {
      for (const [i, number] of numbers.entries()) {
        $("status").textContent = `Finding balloons… page ${number} (${i + 1}/${numbers.length})`;
        const page = pageDoc(number);
        let areas = [];
        try { areas = (await areasFor(number)).filter(area => area.kind === "balloon"); }
        catch (error) { onError(error, `Balloon detection failed on page ${number}`); continue; }
        page.boxes = page.boxes.filter(box => !box.auto);          // re-running replaces earlier auto boxes
        const lines = page.lines;
        const rest = [];
        lines.forEach((line, index) => {
          if (index < areas.length) { if (line) { newBox(number, areas[index], line, { auto: true }); placed++; } }
          else if (line) rest.push(line);
        });
        page.lines = rest;
        left += rest.length;
        page.dirty = true;
        renderPage(number);
      }
    } finally { $("autoplace").disabled = false; }
    save();
    $("status").textContent = `${placed} lines placed${left ? `, ${left} waiting (more lines than balloons): click them to add` : ""}. Check the pages, then Apply.`;
    renderAll();
  }

  async function downloadTemplate() {
    const pages = getPages();
    $("template").disabled = true;
    const counts = [];
    try {
      for (let i = 0; i < pages.length; i++) {
        $("status").textContent = `Counting balloons… page ${i + 1}/${pages.length}`;
        try { counts.push((await areasFor(i + 1)).filter(area => area.kind === "balloon").length); } catch { counts.push(1); }
      }
      const text = buildTemplate(pages.map(page => page.file), counts);
      exportBlob(new Blob([text], { type: "text/plain;charset=utf-8" }), "translation-script.txt");
      $("status").textContent = `Template with ${counts.reduce((a, b) => a + b, 0)} balloons. Fill it in and load it back.`;
    } finally { $("template").disabled = false; }
  }

  // ---- apply (save into the pages) -------------------------------------------------------------
  async function applyPage(number) {
    const page = pageDoc(number, false);
    if (!page?.dirty) return;
    const batchId = getBatchId();
    await loadLayout();
    // this page's boxes + the parts of neighbours' boxes that cross into it (clipped by the canvas = the file)
    const spill = spillBoxes(lay, currentDoc().pages, number).filter(box => String(box.text || "").trim());
    const boxes = [...page.boxes.filter(box => String(box.text || "").trim()), ...spill];
    page.spillFrom = [...new Set(spill.map(box => box.from))];
    if (!boxes.length) {
      if (page.applied) await api.removeTypeset(batchId, number);
      page.applied = false;
    } else {
      const size = lay?.[number - 1];
      if (size) { page.w = size.w; page.h = size.h; }
      if (!page.w || !page.h) {     // page never shown: read its size from the image itself
        const bitmap = await createImageBitmap(await api.textBase(batchId, number));
        page.w = bitmap.width; page.h = bitmap.height; bitmap.close();
      }
      await Promise.all(boxes.map(box => ensureFont({ ...currentDoc().style, ...box.style })));
      const canvas = document.createElement("canvas");
      canvas.width = page.w; canvas.height = page.h;
      drawTextBoxes(canvas.getContext("2d"), boxes, currentDoc().style);
      const blob = await new Promise((resolve, reject) => canvas.toBlob(b => b ? resolve(b) : reject(new Error("Could not render the text.")), "image/png"));
      canvas.width = canvas.height = 0;
      await api.typesetPage(batchId, number, blob);
      page.applied = true;
    }
    // Images still showing the old version are reloaded when the text tool closes.
    view.querySelectorAll(`${PAGE}[data-page="${number}"] img:not([data-ts-base])`).forEach(img => { img.dataset.tsStale = "1"; });
    page.dirty = false;
    save();
  }

  /** Writes pending text into the pages. Returns {saved, failed: [page numbers]} so callers (export) can stop. */
  async function applyAll({ quiet = false } = {}) {
    const d = currentDoc();
    if (!d) return { saved: 0, failed: [] };
    if (!(await upToDate())) return { saved: 0, failed: [] };   // stale boxes must never re-letter pages AutoPilot just lettered
    await loadLayout();
    // A changed page also re-letters the pages its boxes cross into now, and those that drew its boxes before.
    const changed = Object.keys(d.pages).map(Number).filter(n => d.pages[n].dirty);
    for (const n of changed) for (const t of spillTargets(lay, d.pages, n)) pageDoc(t).dirty = true;
    for (const [key, p] of Object.entries(d.pages)) {
      if ((p.spillFrom || []).some(n => changed.includes(n))) p.dirty = true;
    }
    const numbers = Object.keys(d.pages).map(Number).filter(n => d.pages[n].dirty);
    if (!numbers.length) return { saved: 0, failed: [] };
    $("apply").disabled = true;
    let done = 0;
    const failed = [];
    for (const number of numbers) {
      $("apply").textContent = `Saving page ${number}…`;
      try { await applyPage(number); done++; } catch (error) { failed.push(number); onError(error, `Text could not be saved on page ${number}`); }
    }
    refreshPanel();
    if (!quiet) toast(`Text saved on ${done} page(s). The chapter ZIP and strips include it.`);
    return { saved: done, failed };
  }

  async function removeFromPage() {
    const number = selected?.page ?? visiblePage();
    const page = number && pageDoc(number, false);
    if (!page?.applied) return;
    try {
      await api.removeTypeset(getBatchId(), number);
      page.applied = false;
      page.dirty = page.boxes.length > 0;
      save();
      toast(`Saved text removed from page ${number}. The boxes stay here so you can edit and apply again.`);
      refreshPanel();
    } catch (error) { onError(error, "Could not remove the text"); }
  }

  // ---- editing the selected box -----------------------------------------------------------------
  function updateSelected(changes, styleChanges) {
    const box = selectedBox();
    if (!box) return;
    const number = selected.page;
    Object.assign(box, changes || {});
    if (styleChanges) {
      box.style = { ...currentDoc().style, ...box.style, ...styleChanges };
      currentDoc().style = { ...currentDoc().style, ...styleChanges };   // next boxes use the last style
      ensureFont(box.style).then(() => renderPage(number));
    }
    box.auto = false;   // edited by hand: a new auto-place will not replace it
    markDirty(number);
    renderPage(number);
  }

  $("text").addEventListener("input", event => updateSelected({ text: event.target.value }));
  $("font").addEventListener("change", event => updateSelected(null, { font: event.target.value || DEFAULT_STYLE.font }));
  $("font-add").addEventListener("click", () => $("font-file").click());
  $("font-file").addEventListener("change", async event => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    try {
      const family = await importFontFile(file);
      fillFontSelect();
      if (selectedBox()) updateSelected(null, { font: family });
      else if (currentDoc()) currentDoc().style.font = family;
      toast(`Font "${family}" imported. It stays available in this browser.`);
    } catch (error) { onError(error, "Font could not be imported"); }
  });
  $("font-remove").addEventListener("click", async () => {
    const family = ({ ...currentDoc().style, ...selectedBox()?.style }).font;
    if (!isUserFont(family)) return;
    await removeUserFont(family);
    fillFontSelect();
    updateSelected(null, { font: DEFAULT_STYLE.font });
    toast(`Font "${family}" removed.`);
  });

  // Font picker grouped by use: manga/comic lettering (bundled), imported, system.
  function fillFontSelect() {
    const groups = catalog();
    const current = $("font").value;
    const currentAll = $("fontall-select").value;
    const option = font => `<option value="${escapeHtml(font.family)}" style="font-family:'${escapeHtml(font.family)}'">${escapeHtml(font.family)}${font.role && font.role !== "System" && font.role !== "Imported" ? ` · ${escapeHtml(font.role)}` : ""}</option>`;
    const html =
      `<optgroup label="Manga / comic lettering">${groups.bundled.map(option).join("")}</optgroup>` +
      (groups.user.length ? `<optgroup label="Imported fonts">${groups.user.map(option).join("")}</optgroup>` : "") +
      `<optgroup label="System">${groups.system.map(option).join("")}</optgroup>`;
    $("font").innerHTML = html;
    $("fontall-select").innerHTML = html;
    $("fontall-select").value = currentAll || mainStyle().font;
    if (current) setFontValue(current);
  }

  function setFontValue(family) {
    const select = $("font");
    if (![...select.options].some(o => o.value === family)) {   // e.g. an imported font used on another PC
      const missing = document.createElement("option");
      missing.value = family;
      missing.textContent = `${family} (not installed)`;
      select.prepend(missing);
    }
    select.value = family;
  }
  fillFontSelect();
  loadBundledFonts().then(fillFontSelect);
  // ---- change only the FONT of existing text (box / page / chapter) --------------------------------
  /** scope: "box" | "page" | "chapter". Other style properties and positions are not touched. */
  function applyFont(scope, family, number = null) {
    const d = currentDoc();
    if (!d || !family) return 0;
    const pages = scope === "chapter" ? Object.entries(d.pages)
      : scope === "page" ? (number && d.pages[number] ? [[number, d.pages[number]]] : [])
      : (selected && d.pages[selected.page] ? [[selected.page, d.pages[selected.page]]] : []);
    let count = 0;
    for (const [n, page] of pages) {
      for (const box of page.boxes) {
        if (scope === "box" && box.id !== selected?.id) continue;
        box.style = { ...d.style, ...box.style, font: family };
        count++;
      }
      if (page.boxes.length && (scope !== "box" || count)) { page.dirty = true; }
    }
    d.style = { ...d.style, font: family };          // boxes created from now on use it too
    save();
    ensureFont(d.style).then(() => { for (const [n] of pages) renderPage(n); refreshPanel(); });
    for (const [n] of pages) renderPage(n);
    refreshPanel();
    return count;
  }

  const fontTarget = () => $("fontall-select").value;
  $("font-box").addEventListener("click", () => {
    const n = applyFont("box", fontTarget());
    toast(n ? "Font changed on the selected text." : "Select a text box on the page first.");
  });
  $("font-page").addEventListener("click", () => {
    const number = selected?.page ?? visiblePage();
    const n = applyFont("page", fontTarget(), number);
    toast(n ? `Font changed on ${n} text(s) of page ${number}. Apply to save it in the page.` : "This page has no text yet.");
  });
  $("font-chapter").addEventListener("click", () => {
    const n = applyFont("chapter", fontTarget());
    toast(n ? `Font changed on ${n} text(s) of the chapter. Apply to save it in the pages.` : "The chapter has no text yet.");
  });

  // Settings -> main font changed: it becomes the font of new text, and (on request) of the existing text.
  let inSettingsFont = false;
  settings?.onChange?.(async key => {
    if (!["typesetFont", "typesetBold", "typesetItalic", "typesetAlign"].includes(key) || inSettingsFont) return;
    const d = currentDoc();
    if (!d) return;
    inSettingsFont = true;
    try {
      const main = mainStyle();
      d.style = { ...d.style, ...main };
      d.mainFont = main.font;
      if ([...$("fontall-select").options].some(o => o.value === main.font)) $("fontall-select").value = main.font;
      save();
      const total = Object.values(d.pages).reduce((n, page) => n + page.boxes.length, 0);
      if (key === "typesetFont" && total && await ask(`Apply the font “${main.font}” to the ${total} text(s) already in this chapter?\n\n`
        + "Only the font changes (size, colour, outline, alignment and position stay).", { ok: "Apply" })) {
        applyFont("chapter", main.font);
        if (!active) {                       // Settings screen: save into the pages now, the cleaner shows them
          await applyAll({ quiet: true });
          Object.entries(d.pages).forEach(([n, page]) => { if (page.applied) cleaner?.pageEdited?.(Number(n)); });
        }
        toast(`Font “${main.font}” applied to ${total} text(s).`);
      }
    } finally { inSettingsFont = false; }
  });

  $("size").addEventListener("input", event => { const v = Number(event.target.value); if (v >= 6) updateSelected(null, { size: v }); });
  $("autofit").addEventListener("change", event => updateSelected(null, { autoFit: event.target.checked }));
  $("align").addEventListener("change", event => updateSelected(null, { align: event.target.value }));
  $("color").addEventListener("input", event => updateSelected(null, { color: event.target.value }));
  $("stroke").addEventListener("input", event => updateSelected(null, { stroke: event.target.value }));
  $("strokeWidth").addEventListener("input", event => updateSelected(null, { strokeWidth: clamp(Number(event.target.value) || 0, 0, 40) }));
  for (const key of ["bold", "italic"]) {
    $(key).addEventListener("click", () => updateSelected(null, { [key]: !({ ...currentDoc().style, ...selectedBox()?.style })[key] }));
  }
  $("upper").addEventListener("click", () => updateSelected(null, { uppercase: !({ ...currentDoc().style, ...selectedBox()?.style }).uppercase }));
  $("style-all").addEventListener("click", () => {
    const box = selectedBox();
    if (!box) return;
    const st = { ...box.style };
    for (const [number, page] of Object.entries(currentDoc().pages)) {
      if (!page.boxes.length) continue;
      page.boxes.forEach(other => { other.style = { ...st }; });
      page.dirty = true;
      renderPage(number);
    }
    currentDoc().style = st;
    save(); refreshPanel();
    toast("Style applied to every text box. Click Apply to save the pages.");
  });
  $("delete").addEventListener("click", deleteSelected);
  $("load").addEventListener("click", () => $("file").click());
  $("file").addEventListener("change", async event => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) loadScriptText(await file.text(), file.name);
  });
  $("template").addEventListener("click", () => downloadTemplate().catch(error => onError(error, "Template failed")));
  $("autoplace").addEventListener("click", () => autoPlace().catch(error => onError(error, "Auto-place failed")));
  $("apply").addEventListener("click", () => applyAll());
  $("remove").addEventListener("click", removeFromPage);
  $("lines").addEventListener("click", async event => {
    const button = event.target.closest(".ts-line");
    if (!button) return;
    const number = Number($("lines").dataset.page);
    const page = pageDoc(number);
    const text = page.lines.filter(Boolean)[Number(button.dataset.line)];
    const index = page.lines.indexOf(text);
    if (index >= 0) page.lines.splice(index, 1);
    const box = await placeIntoNextBalloon(number, text);
    selected = { page: number, id: box.id };
    markDirty(number);
    renderPage(number);
  });

  function markManual(number) {
    const box = selectedBox();
    if (box && selected.page === number) { box.auto = false; box.moved = true; }
  }

  function deleteSelected() {
    if (!selected) return;
    const page = pageDoc(selected.page, false);
    if (!page) return;
    page.boxes = page.boxes.filter(box => box.id !== selected.id);
    const number = selected.page;
    selected = null;
    markDirty(number);
    renderPage(number);
  }

  // ---- pointer interaction on the pages ----------------------------------------------------------
  function toPagePoint(event, layer, page) {
    const rect = layer.getBoundingClientRect();
    return { x: (event.clientX - rect.left) * page.w / rect.width, y: (event.clientY - rect.top) * page.h / rect.height,
      scale: page.w / rect.width };
  }

  view.addEventListener("pointerdown", event => {
    if (!active || event.button !== 0) return;
    // A box crossing the seam lies partly under the next page's layer: find it under the pointer anyway.
    const under = event.target.closest?.(".ts-box") ? event.target
      : document.elementsFromPoint(event.clientX, event.clientY).find(el => el.closest?.(".ts-box") && view.contains(el));
    const layer = (under || event.target).closest?.(".ts-layer");
    if (!layer) return;
    event.preventDefault();
    const number = Number(layer.dataset.page);
    const page = pageDoc(number);
    const img = layer.parentElement?.querySelector("img");
    if (isLoaded(img)) { page.w = img.naturalWidth; page.h = img.naturalHeight; }
    if (!page.w) return;
    const point = toPagePoint(event, layer, page);
    const boxEl = under?.closest(".ts-box");
    if (boxEl) {
      const box = page.boxes.find(item => item.id === boxEl.dataset.id);
      selected = { page: number, id: box.id };
      drag = { kind: event.target.closest(".ts-handle") ? "resize" : "move", page: number, box, start: point,
        orig: { ...box }, moved: false };
    } else {
      // Click on the page: new box. Uses the next script line of this page when there is one.
      const lineIndex = page.lines.findIndex(Boolean);
      const text = lineIndex >= 0 ? page.lines.splice(lineIndex, 1)[0] : "";
      const w = page.w * 0.36, h = page.w * 0.15;
      const box = newBox(number, { x: clamp(point.x - w / 2, 0, page.w - w), y: clamp(point.y - h / 2, 0, page.h - h), w, h }, text);
      selected = { page: number, id: box.id };
      drag = { kind: "move", page: number, box, start: point, orig: { ...box }, moved: false, created: true };
      markDirty(number);
    }
    try { layer.setPointerCapture(event.pointerId); } catch { /* pointer gone */ }
    renderPage(number);
    refreshPanel();
  });

  view.addEventListener("pointermove", event => {
    if (!drag) return;
    const layer = view.querySelector(`${PAGE}[data-page="${drag.page}"] .ts-layer`);
    if (!layer) return;
    const page = pageDoc(drag.page);
    const point = toPagePoint(event, layer, page);
    const dx = point.x - drag.start.x, dy = point.y - drag.start.y;
    if (Math.abs(dx) + Math.abs(dy) > 2) drag.moved = true;
    const { box, orig } = drag;
    // Up and down the box may cross into the neighbour pages of the same width (the chapter is one strip);
    // without the chapter layout it stays inside its page. Sideways it always stays inside the page.
    const [top, bottom] = segmentRange(lay, drag.page) || [0, page.h];
    if (drag.kind === "move") {
      box.x = Math.round(clamp(orig.x + dx, 0, Math.max(0, page.w - orig.w)));
      box.y = Math.round(clamp(orig.y + dy, top, Math.max(top, bottom - orig.h)));
    } else {
      box.w = Math.round(clamp(orig.w + dx, Math.min(20, page.w - orig.x), page.w - orig.x));
      box.h = Math.round(clamp(orig.h + dy, Math.min(16, bottom - orig.y), bottom - orig.y));
    }
    renderPage(drag.page);
  });

  const endDrag = () => {
    if (!drag) return;
    const { page, moved, created, box } = drag;
    drag = null;
    if (moved) markManual(page);
    if (moved || created) markDirty(page);
    // Dropped with its centre on another page: the box now belongs to that page (its text, its file).
    const target = moved && ownerOf(lay, page, box);
    if (target) {
      const from = pageDoc(page);
      from.boxes = from.boxes.filter(item => item.id !== box.id);
      box.y = target.y;
      pageDoc(target.page).boxes.push(box);
      selected = { page: target.page, id: box.id };
      markDirty(target.page);
      renderAll();
    }
    if (created) { $("text").focus(); $("text").select(); }
  };
  view.addEventListener("pointerup", endDrag);
  view.addEventListener("pointercancel", endDrag);
  view.addEventListener("dblclick", event => {
    if (active && event.target.closest?.(".ts-box")) { $("text").focus(); $("text").select(); }
  });

  window.addEventListener("keydown", event => {
    if (!active || !selected) return;
    const typing = event.target instanceof HTMLInputElement || event.target instanceof HTMLTextAreaElement
      || event.target instanceof HTMLSelectElement || event.target?.isContentEditable;
    if (typing) return;
    if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault(); event.stopImmediatePropagation(); deleteSelected();
    }
  }, true);

  // ---- background balloon detection (the "translation AI") ------------------------------------
  // While the service is active it prepares the balloon areas of every page, one page at a time,
  // so Auto-place and clicks are instant. Stopping the service stops the queue after the current page.
  let prefetchRun = 0;
  async function prefetchAreas() {
    const run = ++prefetchRun;
    const pages = getPages();
    let ready = 0;
    for (let number = 1; number <= pages.length; number++) {
      if (run !== prefetchRun || !active || !getBatchId()) return;
      onStatus({ state: "detecting", done: ready, total: pages.length });
      try { await areasFor(number); ready++; } catch { /* reported when the page is used */ }
    }
    if (run === prefetchRun) onStatus({ state: "ready", done: ready, total: pages.length });
  }

  // Optional (Settings → Background work): without it balloons are detected per page, on demand.
  function startPrefetch() {
    if (shouldPrefetch()) { prefetchAreas(); return; }
    prefetchRun++;
    onStatus({ state: "on-demand", done: 0, total: getPages().length });
  }

  // ---- activation (lifecycle controlled by the workspace manager) -------------------------------
  async function setActive(on) {
    if (on === active) return;
    active = on;
    panel.hidden = !on;
    if (on) {
      currentDoc();
      loadBundledFonts().then(renderAll);
      renderAll();
      if (getBatchId()) startPrefetch();
      return;
    }
    prefetchRun++;                                  // stops the detection queue
    onStatus({ state: "stopped" });
    // Leaving the text tool saves the work, like the repair brush does.
    const pending = Object.values(currentDoc()?.pages || {}).some(page => page.dirty);
    drag = null;
    selected = null;
    renderAll();
    if (pending) await applyAll({ quiet: true });
    await restoreImages();
    if (pending) toast("Text saved into the pages.");
  }

  readerTools?.addFlushHook?.(async () => {   // before the shown page changes (side by side) or review closes
    if (!active) return;
    await applyAll({ quiet: true });
    await restoreImages();
  });

  // Pages are created/replaced by the editor (reading view, side by side): keep layers in sync.
  new MutationObserver(mutations => {
    if (!active) return;
    const ours = node => node instanceof Element && (node.classList.contains("ts-layer") || node.closest(".ts-layer"));
    const relevant = mutations.some(m => {
      if (ours(m.target)) return false;
      if (m.type === "childList") {
        const nodes = [...m.addedNodes, ...m.removedNodes];
        return nodes.length > 0 && !nodes.every(node => ours(node) || (node instanceof Element && node.classList.contains("rt-layer")));
      }
      return true;
    });
    if (relevant) renderAll();
  }).observe(view, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-page", "src", "hidden", "class"] });
  view.addEventListener("load", () => { if (active) renderAll(); }, true);
  window.addEventListener("resize", () => { if (active) renderAll(); });
  view.addEventListener("scroll", () => { if (active && !selected) refreshPanel(); }, { passive: true });

  return {
    placeBoxes,
    ocrBoxes,
    pruneOcrBoxes,
    setOcrBoxText,
    removeOcrBox,
    loadScriptText,
    applyAll,
    autoPlace: () => autoPlace(),
    setActive,
    /** Re-place layers after the page display size changed. */
    relayout: () => renderAll(),
    /** Read mode: drop the selection so nothing is highlighted. */
    clearSelection: () => { selected = null; drag = null; renderAll(); },
    /** The cleaner saved an edit of this page (Side by side): show the new cleaned image, and drop the cached text-free
     * copy so it is fetched again (the server edits both). Boxes, text and regions stay: they are in page pixels. */
    pageImageChanged(number) {
      for (const img of view.querySelectorAll(`${PAGE}[data-page="${number}"] img`)) {
        const base = img.dataset.tsBase, source = img.dataset.tsOrig || img.getAttribute("src");
        delete img.dataset.tsBase; delete img.dataset.tsOrig; delete img.dataset.tsStale;
        if (base) URL.revokeObjectURL(base);
        if (!source || source.startsWith("blob:")) continue;
        const clean = source.replace(/([?&])v=\d+&?/, "$1").replace(/[?&]$/, "");
        img.src = `${clean}${clean.includes("?") ? "&" : "?"}v=${Date.now()}`;
      }
      renderPage(number);                  // a page with applied text swaps to its (new) text-free copy again
    },
    /** Call when the chapter shown in `view` changed (new batch or pages rebuilt). */
    chapterChanged() {
      layFor = null; lay = null;           // pages may have been added, deleted or rebuilt
      currentDoc();
      renderAll();
      if (active && getBatchId()) startPrefetch();
    },
    get active() { return active; },
  };
}
