/* Chapter review tools: Hand, Repair, AI reconstruction and Eyedropper directly on the chapter
 * pages (continuous Read Chapter and the Side-by-side comparison). Self-contained module.
 * The editor only has to call
 *   createReaderTools({ api, layout, view, getBatchId, toast, onError, replaceUrl })
 * where `view` contains the page areas (marked with [data-rt-content]) and every editable page is
 * a <figure data-page="N"> with an <img>. The palette appears while `layout` has the class
 * "review-reading-mode" or "review-side-by-side". */
import { pickAndCopy, eventToSourcePoint, copyText } from "./eyedropper.js";
import { ReconstructService, toWireStrokes } from "./reconstruct.js";
import { imageSettled } from "./lazy-images.js";
import { pageOf } from "./chapter-space.js";
import { createBrushCursor } from "./brush-cursor.js";

const CSS = `
.reader-tools { position: fixed; z-index: 30; right: 22px; top: 50%; transform: translateY(-50%); width: 168px; overflow-y: auto; overscroll-behavior: contain;
  display: flex; flex-direction: column; gap: 6px; padding: 10px; border: 1px solid #3a3e35; border-radius: 12px;
  background: rgba(23,25,22,.96); color: #eef0e8; box-shadow: 0 12px 34px #0006; font-size: 11px; }
.reader-tools[hidden] { display: none; }
/* F3: title row = drag handle when unlocked; the lock button says which state it is in. */
.reader-tools .rt-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; user-select: none; }
.reader-tools.rt-movable .rt-head { cursor: grab; }
.reader-tools.rt-dragging { user-select: none; }
.reader-tools.rt-dragging .rt-head { cursor: grabbing; }
.reader-tools button.rt-lock { min-height: 24px; width: 26px; padding: 0; justify-content: center; border-color: transparent; background: transparent; color: #a2a69c; }
.reader-tools button.rt-lock[aria-pressed="false"] { border-color: var(--color-accent-muted); color: var(--color-accent-on-dark); }
.reader-tools .rt-title { margin: 0 2px 2px; color: #a2a69c; font-size: var(--font-size-meta); font-weight: 700; }
.reader-tools button { min-height: 32px; display: flex; align-items: center; gap: 8px; padding: 0 10px; border: 1px solid #3a3e35;
  border-radius: 8px; background: #20231e; color: #e3e6dc; cursor: pointer; font: inherit; font-weight: 650; text-align: left; }
.reader-tools button:hover:not(:disabled) { border-color: var(--color-accent-muted); background: var(--color-accent-deep); }
.reader-tools button[aria-pressed="true"] { border-color: var(--color-accent); background: var(--color-accent-deep); color: var(--color-accent-on-dark); }
.reader-tools button:disabled { opacity: .45; cursor: not-allowed; }
.reader-tools button.rt-save { background: var(--color-accent); border-color: var(--color-accent); color: var(--color-accent-text); }
.reader-tools button.rt-save:disabled { background: #20231e; border-color: #3a3e35; color: #e3e6dc; }
.reader-tools kbd { margin-left: auto; padding: 0 4px; border: 1px solid #4a4f44; border-radius: 4px; color: #a2a69c; font-size: var(--font-size-meta); }
.reader-tools label { display: flex; justify-content: space-between; margin: 4px 2px 0; color: #c0c4ba; }
.reader-tools input[type=range] { width: 100%; }
.reader-tools input[type=color] { width: 34px; height: 20px; padding: 0; border: 1px solid #4a4f44; border-radius: 4px; background: none; cursor: pointer; }
.reader-tools .rt-pair { display: flex; gap: 6px; }
.reader-tools .rt-pair button { flex: 1; justify-content: center; }
.reader-tools .rt-hint { min-height: 28px; margin: 2px; color: #a2a69c; font-size: var(--font-size-meta); line-height: 1.4; }
.reader-tools .rt-chip { display: flex; align-items: center; gap: 8px; padding: 5px 8px; border: 1px solid #3a3e35; border-radius: 8px; cursor: pointer; }
.reader-tools .rt-chip[hidden] { display: none; }
.reader-tools .rt-chip i { width: 18px; height: 18px; border-radius: 5px; border: 1px solid #fff5; background: var(--picked, #000); }
[data-rt-content] figure[data-page] { position: relative; }
.rt-root.rt-paint [data-rt-content] figure[data-page] img { cursor: crosshair; }
.rt-root.rt-paint [data-rt-content] { touch-action: none; }
.rt-root.rt-hand [data-rt-content], .rt-root.rt-hand [data-rt-content] img,
.rt-root.rt-free [data-rt-content] img { cursor: grab; user-select: none; }
.rt-root.rt-hand [data-rt-content] { touch-action: none; }
.rt-root.rt-panning [data-rt-content], .rt-root.rt-panning [data-rt-content] img { cursor: grabbing; }
.rt-layer { position: absolute; left: 0; pointer-events: none; }
.rt-ai-layer { opacity: .5; }
/* Busy label next to the last stroke (not the middle of a 2000px page, where it was off screen when
   working on the lower part of a page) and with the number of queued strokes. */
figure[data-page].rt-busy::after { content: var(--rt-busy-text, "AI working…"); position: absolute; left: 50%;
  top: var(--rt-busy-y, 50%); transform: translate(-50%, -140%); white-space: nowrap; pointer-events: none;
  padding: 7px 11px; border-radius: 3px; background: #171916e6; color: var(--color-accent-on-dark); font-size: 12px; font-weight: 700; }
`;

const BRUSHES = ["repair", "ai", "paint"];

const TOOL_INFO = {
  hand: { label: "Hand", key: "H", hint: "Drag the pages to scroll (also works with no tool, or with the middle mouse button)." },
  repair: { label: "Repair", key: "R", hint: "Paint where the cleaner removed something by mistake. Each stroke is saved right away. Shift+click draws a straight line." },
  ai: { label: "AI reconstruct", key: "A", hint: "Paint over an object, watermark or leftover: the local AI removes it when you release. Shift+click draws a straight line." },
  lasso: { label: "AI lasso", key: "L", hint: "Draw around an object (watermark, SFX): the local AI regenerates everything inside when you release." },
  paint: { label: "Paint colour", key: "D", hint: "Fill leftovers on flat balloons with one colour, no AI (instant). Alt+click picks the colour from the page." },
  picker: { label: "Eyedropper", key: "I", hint: "Click a pixel to copy its colour (#hex) to the clipboard." },
};

export function createReaderTools({ api, layout, view, getBatchId, toast = () => {}, onError = () => {},
                                    replaceUrl = () => {}, autoSaveRepairs = () => false }) {
  view.classList.add("rt-root");
  const PAGE = "[data-rt-content] figure[data-page]";
  const inContent = target => Boolean(target?.closest?.("[data-rt-content]"));
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);

  const reconstruct = new ReconstructService(api);
  const pages = new Map();       // page number -> page state
  const actions = [];            // undo stack: {page, kind: "repair" | "server"} or {pages:[...], kind: "server"} (stroke across pages)
  const redoStack = [];          // page numbers (or {pages:[...]}) whose last server edit was undone (redo re-applies it)
  let layoutCache = null;        // {id, count, pages}: chapter layout, one fetch per chapter
  let paintColor = "#ffffff";
  let lastPoint = null;          // {page, point} for Shift+click straight lines
  let tool = null;
  let size = 36;
  let drawing = null;
  let enabled = false;
  let pan = null;
  let repairTimer = 0;
  const cursor = createBrushCursor();
  cursor.element?.classList.add("rt-cursor");
  // Whatever actually scrolls the chapter: the editor viewport, or the window in Read Chapter.
  const scroller = () => {
    const box = view.closest(".canvas-viewport");
    return box && box.scrollHeight > box.clientHeight + 1 ? box : document.scrollingElement;
  };
  const release = id => { try { view.releasePointerCapture(id); } catch { /* not captured */ } };
  const capture = id => { try { view.setPointerCapture(id); } catch { /* pointer already gone */ } };
  const IDLE_HINT = "No tool active: scroll with the wheel or drag the pages. Choose a tool to edit.";
  const scratch = document.createElement("canvas");
  const scratchCtx = scratch.getContext("2d");

  // ---- palette -------------------------------------------------------------------------
  const palette = document.createElement("aside");
  palette.className = "reader-tools";
  palette.hidden = true;
  palette.setAttribute("aria-label", "Chapter editing tools");
  palette.innerHTML = `
    <div class="rt-head"><div class="rt-title">Chapter tools</div><button type="button" class="rt-lock" data-rt="lock" aria-pressed="true"></button></div>
    ${Object.entries(TOOL_INFO).map(([id, info]) =>
      `<button type="button" data-rt-tool="${id}" aria-pressed="false" title="${info.hint} (${info.key})">${info.label}<kbd>${info.key}</kbd></button>`).join("")}
    <label>Brush size <span data-rt="size-value">36 px</span></label>
    <input data-rt="size" type="range" min="4" max="240" step="2" value="36" aria-label="Brush size">
    <label>Paint colour <input data-rt="color" type="color" value="#ffffff" aria-label="Paint colour"></label>
    <div class="rt-hint" data-rt="hint">No tool active: scroll freely. Choose a tool to edit.</div>
    <div class="rt-chip" data-rt="chip" hidden title="Picked colour"><i></i><b></b></div>
    <div class="rt-pair"><button type="button" data-rt="undo" disabled title="Undo (Ctrl+Z)">Undo</button>
      <button type="button" data-rt="redo" disabled title="Redo (Ctrl+Shift+Z or Ctrl+Y)">Redo</button></div>
    <button type="button" data-rt="save" class="rt-save" disabled>Save repairs</button>`;
  document.body.append(palette);
  const $ = name => palette.querySelector(`[data-rt="${name}"]`);

  function setTool(next) {
    tool = next === tool ? null : next;   // second click on the active tool turns it off = free scroll
    palette.querySelectorAll("[data-rt-tool]").forEach(button =>
      button.setAttribute("aria-pressed", String(button.dataset.rtTool === tool)));
    view.classList.toggle("rt-paint", ["repair", "ai", "picker", "paint", "lasso"].includes(tool));
    view.classList.toggle("rt-hand", tool === "hand");
    view.classList.toggle("rt-free", !tool);
    view.classList.toggle("rt-text", tool === "text");
    view.dispatchEvent(new CustomEvent("rt-toolchange", { detail: { tool } }));
    $("hint").textContent = tool ? TOOL_INFO[tool].hint : IDLE_HINT;
    if (!BRUSHES.includes(tool)) cursor.hide();
  }

  function setPaintColor(hex) {
    paintColor = hex;
    $("color").value = hex;
  }

  function updateCursor(event) {
    const img = event.target?.closest?.(PAGE)?.querySelector("img");
    if (!enabled || !BRUSHES.includes(tool) || !img || !img.naturalWidth
        || (event.target !== img && !drawing)) { cursor.hide(); return; }
    const width = (drawing?.page.img || img).getBoundingClientRect().width;
    const natural = (drawing?.page.img || img).naturalWidth;
    cursor.show(event.clientX, event.clientY, size * width / natural, tool);
  }

  function pendingCount() {
    let count = 0;
    for (const page of pages.values()) count += page.repairs.length;
    return count;
  }

  function refreshButtons() {
    const pending = pendingCount();
    $("save").disabled = pending === 0;
    $("save").textContent = pending ? `Save repairs (${pending})` : "Save repairs";
    $("undo").disabled = actions.length === 0;
    $("redo").disabled = redoStack.length === 0;
  }

  // ---- per-page layers ---------------------------------------------------------------------
  function pageState(figure) {
    const number = Number(figure.dataset.page);
    let page = pages.get(number);
    const img = figure.querySelector("img");
    if (page && page.figure === figure) return page;
    page = {
      // The view can be rebuilt (Read Chapter ↔ side by side): keep the page's server queue so work
      // queued on the old figure still runs in order before new strokes.
      number, figure, img, repairs: page?.repairs || [], queue: page?.queue || Promise.resolve(), pending: 0,
      original: null, originalBitmap: null, repairLayer: null, aiLayer: null,
    };
    pages.set(number, page);
    return page;
  }

  function layer(page, kind) {
    const key = kind === "ai" ? "aiLayer" : "repairLayer";
    if (!page[key] || !page[key].isConnected) {
      const canvas = document.createElement("canvas");
      canvas.className = `rt-layer${kind === "ai" ? " rt-ai-layer" : ""}`;
      page.figure.append(canvas);
      page[key] = canvas;
    }
    const canvas = page[key];
    const { img } = page;
    if (canvas.width !== img.naturalWidth || canvas.height !== img.naturalHeight) {
      canvas.width = img.naturalWidth;
      canvas.height = img.naturalHeight;
    }
    canvas.style.top = `${img.offsetTop}px`;
    canvas.style.left = `${img.offsetLeft}px`;
    canvas.style.width = `${img.getBoundingClientRect().width}px`;
    canvas.style.height = `${img.getBoundingClientRect().height}px`;
    return canvas;
  }

  function loadOriginal(page) {
    if (!page.original) {
      page.original = api.batchPage(getBatchId(), page.number, { original: true })
        .then(blob => createImageBitmap(blob))
        .then(bitmap => { page.originalBitmap = bitmap; redrawRepairs(page); return bitmap; })
        .catch(error => { page.original = null; onError(error, "Original page could not be loaded"); });
    }
    return page.original;
  }

  function repairSegment(page, from, to, brush) {
    const bitmap = page.originalBitmap;
    if (!bitmap) return;
    const ctx = layer(page, "repair").getContext("2d");
    const r = brush / 2 + 2;
    const bx = Math.max(0, Math.floor(Math.min(from.x, to.x) - r));
    const by = Math.max(0, Math.floor(Math.min(from.y, to.y) - r));
    const bw = Math.min(bitmap.width, Math.ceil(Math.max(from.x, to.x) + r)) - bx;
    const bh = Math.min(bitmap.height, Math.ceil(Math.max(from.y, to.y) + r)) - by;
    if (bw <= 0 || bh <= 0) return;
    if (scratch.width < bw) scratch.width = bw;
    if (scratch.height < bh) scratch.height = bh;
    scratchCtx.save();
    scratchCtx.clearRect(0, 0, scratch.width, scratch.height);
    scratchCtx.globalCompositeOperation = "source-over";
    scratchCtx.fillStyle = scratchCtx.strokeStyle = "#fff";
    scratchCtx.lineCap = "round"; scratchCtx.lineWidth = brush;
    scratchCtx.beginPath(); scratchCtx.moveTo(from.x - bx, from.y - by); scratchCtx.lineTo(to.x - bx, to.y - by); scratchCtx.stroke();
    for (const p of [from, to]) { scratchCtx.beginPath(); scratchCtx.arc(p.x - bx, p.y - by, brush / 2, 0, Math.PI * 2); scratchCtx.fill(); }
    scratchCtx.globalCompositeOperation = "source-in";
    scratchCtx.drawImage(bitmap, bx, by, bw, bh, 0, 0, bw, bh);
    scratchCtx.restore();
    ctx.drawImage(scratch, 0, 0, bw, bh, bx, by, bw, bh);
  }

  function drawStroke(page, stroke, kind) {
    const pts = stroke.points;
    if (kind === "repair") {
      repairSegment(page, pts[0], pts[0], stroke.size);
      for (let i = 1; i < pts.length; i++) repairSegment(page, pts[i - 1], pts[i], stroke.size);
      return;
    }
    const ctx = layer(page, "ai").getContext("2d");
    ctx.strokeStyle = ctx.fillStyle = kind === "paint" ? paintColor : "#ff3b2f";
    ctx.lineCap = ctx.lineJoin = "round";
    ctx.lineWidth = stroke.size;
    ctx.beginPath(); ctx.moveTo(pts[0].x, pts[0].y);
    for (const p of pts.slice(1)) ctx.lineTo(p.x, p.y);
    ctx.stroke();
    ctx.beginPath(); ctx.arc(pts[0].x, pts[0].y, stroke.size / 2, 0, Math.PI * 2); ctx.fill();
  }

  function redrawRepairs(page) {
    if (!page.repairLayer && !page.repairs.length) return;
    const canvas = layer(page, "repair");
    canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
    for (const stroke of page.repairs) drawStroke(page, stroke, "repair");
    if (drawing?.page === page && drawing.kind === "repair") drawStroke(page, drawing.stroke, "repair");
  }

  function clearLayer(page, kind) {
    const canvas = kind === "ai" ? page.aiLayer : page.repairLayer;
    canvas?.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
  }

  async function reloadImage(page) {
    const { img } = page;
    // Never wait forever: a lazy image below/above the viewport (or detached by a re-render) may
    // never fire "load", which used to leave the page busy and the queue stuck.
    const loaded = () => imageSettled(img);
    if (img.src.startsWith("blob:")) {   // side-by-side view shows blob URLs owned by the editor
      const blob = await api.batchPage(getBatchId(), page.number);
      const oldUrl = img.src;
      const newUrl = URL.createObjectURL(blob);
      const done = loaded();
      img.src = newUrl;
      replaceUrl(oldUrl, newUrl);
      URL.revokeObjectURL(oldUrl);
      return done;
    }
    const current = img.dataset.lazySrc || img.src;   // lazy-images may have swapped in a 1px placeholder
    delete img.dataset.lazySrc;
    const base = current.replace(/([?&])v=\d+&?/, "$1").replace(/[?&]$/, "");
    const done = loaded();
    img.src = `${base}${base.includes("?") ? "&" : "?"}v=${Date.now()}`;
    return done;
  }

  // Server work is serialised per page (a queue), so you can keep painting: strokes made while the
  // AI works on that page are queued and run one after another; other pages run in parallel.
  function busyLabel(page) {
    const waiting = page.pending - 1;
    page.figure.style.setProperty("--rt-busy-text",
      JSON.stringify(waiting > 0 ? `AI working… ${waiting} more queued` : "AI working… keep painting, strokes queue up"));
  }

  function run(page, task, { y = null } = {}) {
    page.pending = (page.pending || 0) + 1;
    if (y !== null && page.img.naturalHeight) page.figure.style.setProperty("--rt-busy-y", `${Math.max(4, Math.min(96, y / page.img.naturalHeight * 100))}%`);
    busyLabel(page);
    page.queue = page.queue.then(async () => {
      page.figure.classList.add("rt-busy");
      busyLabel(page);
      try { await task(); } catch (error) { onError(error, "Page edit failed"); }
      finally {
        page.pending--;
        if (!page.pending) { page.figure.classList.remove("rt-busy"); clearLayer(page, "ai"); }
        else busyLabel(page);
        refreshButtons();
      }
    });
    return page.queue;
  }

  async function saveRepairs(page) {
    if (!page.repairs.length) return;
    const strokes = toWireStrokes(page.repairs);
    await api.restoreBatchPage(getBatchId(), page.number, strokes);
    page.repairs = [];
    for (let i = actions.length - 1; i >= 0; i--) if (actions[i].page === page.number && actions[i].kind === "repair") actions.splice(i, 1);
    pushServerEdit(page.number);
    if (page.figure.isConnected) {
      await reloadImage(page);
      clearLayer(page, "repair");
    }
  }

  // Any new server edit invalidates redo for that page (the server clears its redo chain too).
  // `number` may be an array: one stroke across several pages = one undo entry.
  function pushServerEdit(number) {
    const nums = [].concat(number);
    actions.push(nums.length > 1 ? { pages: nums, kind: "server" } : { page: nums[0], kind: "server" });
    for (let i = redoStack.length - 1; i >= 0; i--) if ([].concat(redoStack[i].pages ?? redoStack[i]).some(n => nums.includes(n))) redoStack.splice(i, 1);
  }

  // Run `task(page|null)` queued on the page's figure, or straight away when it is not on screen.
  async function withPage(number, task) {
    const figure = figureOf(number);
    let failed = null;   // run() reports the error itself; rethrow so undo/redo keep their stacks honest
    const guarded = async page => { try { await task(page); } catch (error) { failed = error; throw error; } };
    if (figure) await run(pageState(figure), () => guarded(pageState(figure)));
    else await guarded(null).catch(error => onError(error, "Page edit failed"));
    if (failed) throw failed;
  }
  const pagesLabel = nums => nums.length > 1 ? `pages ${nums.join(", ")}` : `page ${nums[0]}`;

  async function redo() {
    const entry = redoStack.pop();
    if (entry === undefined) { toast("Nothing to redo."); return; }
    const nums = entry.pages ?? [entry];
    try {
      await Promise.all(nums.map(n => withPage(n, async page => {
        await api.redoBatchPage(getBatchId(), n);
        if (page?.figure.isConnected) await reloadImage(page);
      })));
    } catch { redoStack.push(entry); toast("Redo failed; the edit was not re-applied."); refreshButtons(); return; }
    actions.push(entry.pages ? { pages: nums, kind: "server" } : { page: entry, kind: "server" });
    toast(`Redid the last edit on ${pagesLabel(nums)}.`);
    refreshButtons();
  }

  async function saveAll({ quiet = false } = {}) {
    const dirty = [...pages.values()].filter(page => page.repairs.length);
    await Promise.all(dirty.map(page => run(page, () => saveRepairs(page))));
    if (dirty.length && !quiet) toast(`Repairs saved on ${dirty.length} page(s). The chapter ZIP is up to date.`);
  }

  async function undo() {
    const last = actions.pop();
    if (!last) { toast("Nothing to undo."); return; }
    // The view may have been rebuilt (e.g. side by side toggled): use the page's current figure.
    if (last.kind === "repair") {
      const figure = figureOf(last.page);
      const page = figure ? pageState(figure) : pages.get(last.page);
      if (page) { page.repairs.pop(); redrawRepairs(page); refreshButtons(); return; }
    }
    const nums = last.pages ?? [last.page];
    try {
      await Promise.all(nums.map(n => withPage(n, async page => {
        await api.undoBatchPage(getBatchId(), n);
        if (page?.figure.isConnected) await reloadImage(page);
      })));
    } catch { actions.push(last); toast("Undo failed; the edit was kept in the history."); refreshButtons(); return; }
    redoStack.push(last.pages ? last : last.page);
    toast(`Undid the last saved edit on ${pagesLabel(nums)}.`);
    refreshButtons();
  }

  // ---- chapter-wide strokes: points carry GLOBAL y (page offset + local y) ------------------
  async function getLayout() {
    const id = getBatchId(), count = view.querySelectorAll(PAGE).length;   // count changes when a page is deleted
    if (layoutCache?.id !== id || layoutCache.count !== count) {
      layoutCache = { id, count, pages: (await api.chapterLayout(id)).pages };
    }
    return layoutCache.pages;
  }
  const figureOf = number => view.querySelector(`${PAGE}[data-page="${number}"]`);
  function spanPoint(event, lay) {
    const figure = document.elementFromPoint(event.clientX, event.clientY)?.closest?.(PAGE);
    const img = figure?.querySelector("img");
    const e = figure && lay[Number(figure.dataset.page) - 1];
    if (!e || !img || img.dataset.lazySrc || img.naturalWidth <= 1) return null;   // virtualised page: placeholder size
    const p = eventToSourcePoint(event, img, e.w, e.h);   // rect scale, never offsetWidth
    return { x: p.x, y: e.offset + Math.min(Math.max(p.y, 0), e.h - 0.01) };
  }
  const touched = (lay, pts) => {
    const ys = pts.map(p => p.y);
    return [pageOf(lay, Math.min(...ys)), pageOf(lay, Math.max(...ys))];
  };
  /** Draw the global-y segment a->b on every page figure it touches (with that page's offset). */
  function previewSegment(d, a, b) {
    const [first, last] = touched(d.lay, [a, b]);
    for (let n = first; n <= last; n++) {
      const figure = figureOf(n);
      if (!figure?.querySelector("img")?.naturalWidth) continue;
      const ps = pageState(figure), off = d.lay[n - 1].offset;
      const la = { x: a.x, y: a.y - off }, lb = { x: b.x, y: b.y - off };
      if (d.kind === "repair") { loadOriginal(ps); repairSegment(ps, la, lb, d.stroke.size); }
      else drawStroke(ps, { size: d.stroke.size, points: [la, lb] }, d.kind);
    }
  }

  /** Queue `task` on every page state at once: it runs when each page's earlier work is done. */
  function runSpan(states, task) {
    let waiting = states.length, go, release;
    const ready = new Promise(r => { go = r; }), held = new Promise(r => { release = r; });
    return Promise.all(states.map(p => run(p, async () => {
      if (--waiting === 0) go();
      await ready;
      if (p !== states[0]) return held;
      try { await task(); } finally { release(); }
    })));
  }

  // ---- pointer handling (delegated on the reading view) -----------------------------------
  function pagePoint(event, page) {
    return eventToSourcePoint(event, page.img, page.img.naturalWidth, page.img.naturalHeight);
  }

  view.addEventListener("mousedown", event => { if (enabled && event.button === 1) event.preventDefault(); });
  view.addEventListener("dragstart", event => { if (enabled) event.preventDefault(); });
  view.addEventListener("pointerdown", async event => {
    if (!enabled || !inContent(event.target)) return;
    // Hand, no tool (free reading) or middle mouse button: drag the chapter to scroll.
    const dragScroll = event.button === 1 || (event.button === 0 && (!tool || tool === "hand"));
    if (event.button !== 0 && !dragScroll) return;
    if (!dragScroll && tool === "text") return;   // the typesetter module handles text boxes
    if (dragScroll) {
      const box = scroller();
      pan = { y: event.clientY, x: event.clientX, top: box.scrollTop, left: box.scrollLeft };
      view.classList.add("rt-panning");
      capture(event.pointerId);
      event.preventDefault();
      return;
    }
    const figure = event.target.closest?.(PAGE);
    const img = figure?.querySelector("img");
    if (!figure || event.target !== img || !img.naturalWidth || !figure.dataset.page) return;
    event.preventDefault();
    const page = pageState(figure);
    const point = pagePoint(event, page);   // local: only the eyedropper uses it
    if (tool === "picker" || (tool === "paint" && event.altKey)) {
      try {
        const color = await pickAndCopy(img, point.x, point.y, $("chip"));
        setPaintColor(color.hex);
        toast(tool === "paint" ? `Paint colour set to ${color.hex}.`
          : color.copied ? `Colour ${color.hex} copied (also set as the paint colour).` : `Colour ${color.hex} (copy blocked by the browser).`);
      } catch (error) { onError(error, "Colour could not be read"); }
      return;
    }
    // Busy page: AI/lasso/paint strokes are queued; Repair waits (it paints from the current image).
    if (figure.classList.contains("rt-busy") && tool === "repair") { toast("Repair is available again when the AI finishes this page."); return; }
    // Shift+click: straight line from the previous click on the same page.
    const from = event.shiftKey && tool !== "lasso" && lastPoint?.batchId === getBatchId() ? lastPoint.point : null;
    const strokeSize = tool === "lasso" ? Math.max(2, Math.round(img.naturalWidth / 300)) : size;
    // Capture before any await so a slow first layout fetch cannot lose the pointer.
    capture(event.pointerId);
    let lay;
    try { lay = await getLayout(); } catch (error) { release(event.pointerId); onError(error, "Chapter layout could not be loaded"); return; }
    const start = spanPoint(event, lay);
    if (!start) { release(event.pointerId); return; }
    drawing = { page, kind: tool, lay, stroke: { size: strokeSize, points: from ? [from, start] : [start] } };
    if (tool === "repair") loadOriginal(page);
    previewSegment(drawing, start, start);
    if (from) previewSegment(drawing, from, start);
  });

  view.addEventListener("pointermove", event => {
    if (pan) {
      const box = scroller();
      box.scrollTop = pan.top - (event.clientY - pan.y);
      box.scrollLeft = pan.left - (event.clientX - pan.x);
      return;
    }
    updateCursor(event);
    if (!drawing) return;
    const point = spanPoint(event, drawing.lay);
    if (!point) return;   // pointer over a gap or outside the pages
    const pts = drawing.stroke.points;
    const last = pts[pts.length - 1];
    pts.push(point);
    previewSegment(drawing, last, point);
  });

  view.addEventListener("pointerleave", () => { if (!drawing) cursor.hide(); });
  const finish = () => {
    if (pan) { pan = null; view.classList.remove("rt-panning"); }
    if (!drawing) return;
    let { page, kind, stroke } = drawing;
    const { lay } = drawing;
    drawing = null;
    const [first, last] = touched(lay, stroke.points);
    lastPoint = { batchId: getBatchId(), point: stroke.points[stroke.points.length - 1] };
    if (kind === "lasso" && stroke.points.length < 3) {
      for (let n = first; n <= last; n++) { const s = pages.get(n); if (s) clearLayer(s, "ai"); }
      toast("Draw around the object to select it."); return;
    }
    if (kind === "lasso") stroke.shape = "polygon";
    if (first !== last) { finishSpan(lay, kind, stroke, first, last); return; }
    // One page only: the per-page routes, exactly as before (local coordinates).
    const off = lay[first - 1].offset;
    stroke = { ...stroke, points: stroke.points.map(p => ({ x: p.x, y: p.y - off })) };
    if (page.number !== first) page = pageState(figureOf(first));
    if (kind === "lasso") {
      const ctx = layer(page, "ai").getContext("2d");   // show the closed selection
      ctx.fillStyle = "#ff3b2f";
      ctx.beginPath(); ctx.moveTo(stroke.points[0].x, stroke.points[0].y);
      for (const p of stroke.points.slice(1)) ctx.lineTo(p.x, p.y);
      ctx.closePath(); ctx.fill();
    }
    if (kind === "paint") {
      const color = paintColor;
      run(page, async () => {
        await saveRepairs(page);
        await api.paintBatchPage(getBatchId(), page.number, toWireStrokes([stroke]), color);
        pushServerEdit(page.number);
        await reloadImage(page);
      }, { y: stroke.points[stroke.points.length - 1].y });
      return;
    }
    if (kind === "repair") {
      page.repairs.push(stroke);
      actions.push({ page: page.number, kind: "repair" });
      refreshButtons();
      // Side by side: the panel next to the cleaner shows the saved page, so repairs are saved as soon as the user
      // pauses (one save for a quick series of strokes) instead of waiting for "Save repairs".
      if (autoSaveRepairs()) { clearTimeout(repairTimer); repairTimer = setTimeout(() => saveAll({ quiet: true }), 600); }
      return;
    }
    run(page, async () => {
      await saveRepairs(page);              // keep pending repairs underneath the AI result
      await reconstruct.reconstructBatchPage(getBatchId(), page.number, [stroke]);
      pushServerEdit(page.number);
      await reloadImage(page);
      if (page.pending === 1) toast(`Page ${page.number} reconstructed by the local AI. Keep painting on any page, or Ctrl+Z to undo.`);
    }, { y: stroke.points[stroke.points.length - 1].y });
  };
  function finishSpan(lay, kind, stroke, first, last) {
    const numbers = Array.from({ length: last - first + 1 }, (_, i) => first + i);
    const states = numbers.map(n => figureOf(n)).filter(Boolean).map(pageState);
    const op = kind === "repair" ? "restore" : kind === "paint" ? "paint" : "reconstruct";
    if (kind === "lasso") {   // closed selection, per touched page
      for (const ps of states) {
        const ctx = layer(ps, "ai").getContext("2d"), off = lay[ps.number - 1].offset;
        ctx.fillStyle = "#ff3b2f";
        ctx.beginPath(); stroke.points.forEach((p, i) => ctx[i ? "lineTo" : "moveTo"](p.x, p.y - off));
        ctx.closePath(); ctx.fill();
      }
    }
    const color = paintColor;
    runSpan(states, async () => {
      try {
        for (const ps of states) await saveRepairs(ps);   // keep pending repairs underneath
        const body = { strokes: toWireStrokes([stroke]), ...(kind === "paint" ? { color } : {}) };
        const res = await api.spanEdit(getBatchId(), op, body);
        pushServerEdit(res.pages);
        await Promise.all(res.pages.map(n => figureOf(n)).filter(Boolean).map(figure => reloadImage(pageState(figure))));
        toast(`Stroke applied across pages ${res.pages.join(", ")}. Ctrl+Z undoes it on all of them.`);
      } catch (error) {
        if (error?.status !== 422) throw error;
        toast("This stroke crosses pages of different widths; draw it on each page.");
      } finally {
        for (const ps of states) clearLayer(ps, "repair");
      }
    });
  }
  ["pointerup", "pointercancel", "lostpointercapture"].forEach(type => view.addEventListener(type, finish));

  // ---- palette events ----------------------------------------------------------------------
  palette.addEventListener("click", event => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.dataset.rtTool) setTool(button.dataset.rtTool);
    else if (button.dataset.rt === "undo") undo();
    else if (button.dataset.rt === "redo") redo();
    else if (button.dataset.rt === "save") saveAll();
    else if (button.dataset.rt === "lock") { locked = !locked; paintLock(); savePlace(); }
  });
  $("chip").addEventListener("click", async () => {
    const hex = $("chip").dataset.hex;
    if (hex && await copyText(hex)) toast(`Colour ${hex} copied.`);
  });
  $("color").addEventListener("input", event => { paintColor = event.target.value; });
  $("size").addEventListener("input", event => {
    size = Number(event.target.value);
    $("size-value").textContent = `${size} px`;
  });
  // Mouse wheel over the palette changes the brush size; elsewhere the page scrolls normally.
  palette.addEventListener("wheel", event => {
    if (!event.target.closest('[data-rt="size"]')) return;
    event.preventDefault();
    const input = $("size");
    input.value = String(Number(input.value) + (event.deltaY < 0 ? 4 : -4));
    input.dispatchEvent(new Event("input"));
  }, { passive: false });

  // Capture phase so these shortcuts win over the single-page editor's while reading.
  window.addEventListener("keydown", event => {
    if (!enabled || palette.hidden || event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement
        || event.target instanceof HTMLTextAreaElement || event.target?.isContentEditable) return;
    const key = event.key.toLowerCase();
    let handled = true;
    if ((event.ctrlKey || event.metaKey) && ((key === "z" && event.shiftKey) || key === "y")) redo();
    else if ((event.ctrlKey || event.metaKey) && key === "z") undo();
    else if (event.ctrlKey || event.metaKey || event.altKey) handled = false;
    else if (key === "r") setTool("repair");
    else if (key === "h") setTool("hand");
    else if (key === "a") setTool("ai");
    else if (key === "i") setTool("picker");
    else if (key === "d") setTool("paint");
    else if (key === "l") setTool("lasso");
    else if (key === "escape" && tool) setTool(tool);   // no tool: Esc goes on to the editor (leaves Read chapter)
    else handled = false;
    if (handled) { event.preventDefault(); event.stopImmediatePropagation(); }
  }, true);

  // ---- memory: drop per-page canvases and decoded originals when they are not needed -------
  function releasePage(page) {
    page.repairLayer?.remove();
    page.aiLayer?.remove();
    page.originalBitmap?.close?.();
    page.repairLayer = page.aiLayer = page.originalBitmap = page.original = null;
  }

  function releaseAll() {
    for (const page of pages.values()) releasePage(page);
    pages.clear();
    scratch.width = scratch.height = 1;   // give the scratch canvas memory back
  }

  /** Save pending repairs, then free everything tied to the pages currently on screen
   *  (call before the shown page changes, e.g. Previous/Next in side by side). */
  const flushHooks = [];
  async function flush() {
    for (const hook of flushHooks) {
      try { await hook(); } catch (error) { onError(error, "Could not save the page"); }
    }
    if (pendingCount()) await saveAll({ quiet: true });
    await Promise.all([...pages.values()].map(page => page.queue));
    drawing = null;
    releaseAll();
  }

  // ---- show in Read Chapter and in Side by side ----------------------------------------------
  const isReviewLayout = () => (layout.classList.contains("review-reading-mode")
    || layout.classList.contains("review-side-by-side")) && Boolean(getBatchId())
    && !layout.classList.contains("review-readonly");      // original pages shown next to a plugin: view only
  function sync() {
    const reading = isReviewLayout();
    if (reading === enabled) return;
    enabled = reading;
    showPalette();
    if (!reading) {
      // Leaving the review: keep the user's work, then free the page canvases/bitmaps.
      drawing = null;
      pan = null;
      cursor.hide();
      if (tool) setTool(tool);
      const pending = pendingCount();
      flush().then(() => { if (pending) toast("Unsaved repairs were saved automatically."); });
    } else {
      getLayout().catch(() => {});   // warm the layout cache for the first stroke
      releaseAll();
      actions.length = 0;
      redoStack.length = 0;
      lastPoint = null;
    }
    refreshButtons();
    place();
  }
  // The palette stays inside the page area (top aligned, never taller): it must not cover the review bar or the
  // chapter card on short windows. The page area keeps a free strip for it (index.html, padding-right).
  const area = view.closest(".canvas-viewport") || view.parentElement;
  // Movable (F3): unlocked, the title row drags the palette; its place is kept relative to the page area (so it stays
  // inside it in Cleaner and Side by side, and after a resize) for this work session. Locked = the default place.
  const PLACE_KEY = "toonix-rt-palette";
  let moved = null, locked = true;          // moved = { x, y } from the page area's top-left corner
  try { const saved = JSON.parse(sessionStorage.getItem(PLACE_KEY) || "null"); moved = saved?.moved || null; locked = saved?.locked !== false; } catch { /* storage blocked */ }
  const savePlace = () => { try { sessionStorage.setItem(PLACE_KEY, JSON.stringify({ moved, locked })); } catch { /* storage blocked */ } };
  const LOCK_ICON = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="1.5"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>';
  const UNLOCK_ICON = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="1.5"/><path d="M8 11V8a4 4 0 0 1 7.7-1.5"/></svg>';
  function paintLock() {
    const button = $("lock");
    button.innerHTML = locked ? LOCK_ICON : UNLOCK_ICON;
    button.setAttribute("aria-pressed", String(locked));
    button.title = locked ? "Unlock: drag the title to move the panel (double-click puts it back)" : "Lock the tools panel in place";
    button.setAttribute("aria-label", button.title);
    palette.classList.toggle("rt-movable", !locked);
  }
  paintLock();
  const zoomOf = () => parseFloat(getComputedStyle(palette).zoom) || 1;   // interface zoom also scales left/top
  function place() {
    if (!enabled || !area) return;
    const r = area.getBoundingClientRect();
    if (!r.height) return;
    const z = zoomOf();
    palette.style.transform = "none";
    palette.style.maxHeight = `${Math.max(120, Math.round((r.height - 16) / z))}px`;
    if (!moved) {
      palette.style.left = palette.style.right = "";
      palette.style.top = `${Math.round((r.top + 8) / z)}px`;
      return;
    }
    const w = palette.offsetWidth * z, h = palette.offsetHeight * z;   // never outside the page area
    const x = Math.min(Math.max(0, moved.x), Math.max(0, r.width - w)), y = Math.min(Math.max(0, moved.y), Math.max(0, r.height - h));
    palette.style.right = "auto";
    palette.style.left = `${Math.round((r.left + x) / z)}px`;
    palette.style.top = `${Math.round((r.top + y) / z)}px`;
  }
  let drag = null;
  palette.addEventListener("pointerdown", event => {
    if (locked || event.button !== 0 || !event.target.closest(".rt-head") || event.target.closest("button")) return;
    const p = palette.getBoundingClientRect(), r = area.getBoundingClientRect();
    drag = { id: event.pointerId, dx: event.clientX - (p.left - r.left), dy: event.clientY - (p.top - r.top) };
    palette.setPointerCapture(event.pointerId);
    palette.classList.add("rt-dragging");
    event.preventDefault();
  });
  palette.addEventListener("pointermove", event => {
    if (!drag || event.pointerId !== drag.id) return;
    moved = { x: event.clientX - drag.dx, y: event.clientY - drag.dy };
    place();
  });
  const endDrag = event => {
    if (!drag || event.pointerId !== drag.id) return;
    drag = null;
    palette.classList.remove("rt-dragging");
    const p = palette.getBoundingClientRect(), r = area.getBoundingClientRect();
    if (moved) moved = { x: p.left - r.left, y: p.top - r.top };   // keep the clamped place, not the pointer's
    savePlace();
  };
  ["pointerup", "pointercancel"].forEach(type => palette.addEventListener(type, endDrag));
  palette.addEventListener("dblclick", event => {
    if (locked || !event.target.closest(".rt-head") || event.target.closest("button")) return;
    moved = null; place(); savePlace();
  });
  // The palette belongs to the page area (F4): it is shown, and its keys work, only while that area is on screen. Store,
  // Settings, Projects, Tasks and Plugins hide the editor (display: none) without leaving the review, so the review
  // classes alone are not enough. Hiding keeps everything: tool, place, lock, undo history.
  const onScreen = () => Boolean(area?.getClientRects().length);
  function showPalette() {
    const on = enabled && onScreen();
    if (palette.hidden === !on) return;
    palette.hidden = !on;
    if (!on) { cursor.hide(); drawing = null; pan = null; }
  }
  if (area) new ResizeObserver(() => { showPalette(); place(); }).observe(area);   // also fires when the area is hidden/shown
  new MutationObserver(sync).observe(layout, { attributes: true, attributeFilter: ["class"] });
  window.addEventListener("resize", () => { place(); pages.forEach(page => {
    if (page.repairLayer) layer(page, "repair");
    if (page.aiLayer) layer(page, "ai");
  }); });

  return {
    hasUnsaved: () => pendingCount() > 0,
    saveAll,
    flush,
    /** Run `fn` (async) before the shown page changes or the review closes. */
    addFlushHook: fn => flushHooks.push(fn),
    setTool: next => { if (next !== tool) setTool(next); },
    get tool() { return tool; },
  };
}
