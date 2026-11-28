/* Translation workspace: a screen of its own with the chapter pages (continuous) on the left and
 * the translation panel docked on the right. Used alone ("Translation") or as the right half of
 * "Side by side". Pages are only loaded while the pane is visible and released when it is hidden.
 *
 *   const pane = createTranslationPane({ host, api, getBatchId, getPages, getChapterName });
 *   pane.view       -> element passed to createTypesetter({ view: pane.view, panelHost: pane.panelHost })
 *   pane.show() / pane.hide() / pane.reload() / pane.setStatus(text, tone)                        */

// Absolute: the plugin is installed under /user-plugins/translation/, the app modules stay at /modules/.
import { createSizeSlider } from "/modules/size-controls.js";

// lazy-images swaps far pages for a 1px placeholder: not a real size.
const isLoaded = img => Boolean(img && !img.dataset.lazySrc && img.naturalWidth > 1);

const CSS = `
.tr-pane { display: grid; grid-template-rows: auto minmax(0, 1fr); height: 100%; min-width: 0; min-height: 0; background: var(--paper); }
/* Buttons that do not fit go to a second row (F4): with overflow hidden they were cut off and unreachable (half width,
   1280 px, larger interface size). */
.tr-head { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; box-sizing: border-box; min-height: 48px; padding: 8px 12px; border-bottom: 1px solid var(--line);
  background: var(--panel); font-size: 11px; min-width: 0; }   /* G1d: 48 px, the app's one bar height (G1c) */
.tr-head .tr-title { font-weight: 700; font-size: var(--font-size-label, 12px); color: var(--muted); }   /* no all-caps (G1a) */
.tr-head .tr-chapter { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 650; }
.tr-head .tr-spacer { flex: 1; }
.tr-state { display: inline-flex; align-items: center; gap: 6px; padding: 2px 8px; border: 1px solid var(--line); border-radius: 2px;
  font: 600 var(--font-size-meta, 11px)/18px var(--font-mono, ui-monospace, Consolas, monospace); white-space: nowrap; }
.tr-state::before { content: ""; width: 6px; height: 6px; border-radius: 50%; background: var(--color-neutral, #8d9286); }   /* dot + word (DESIGN.md 7.5) */
.tr-state[data-tone="run"]::before { background: var(--color-success, #4e9b69); }
.tr-state[data-tone="busy"]::before { background: var(--color-warning, #d9a62b); }
.tr-state[data-tone="pause"]::before { background: var(--color-danger, #c8553d); }
.tr-head button { flex: 0 0 auto; white-space: nowrap; min-height: 26px; padding: 0 10px; border: 1px solid var(--line); border-radius: 4px; background: transparent;
  color: inherit; font: inherit; font-weight: 650; cursor: pointer; }
.tr-head button:hover { border-color: var(--color-accent-line, #9bb943); }
.tr-head .tr-quick { background: var(--color-accent-100, var(--lime)); border-color: var(--color-accent-line, var(--lime)); color: var(--color-accent-ink, var(--lime-ink)); font-weight: 700; }   /* a switched-on toggle is marked, not filled */
.tr-head .tr-quick[aria-pressed="false"] { background: transparent; color: inherit; border-color: var(--line); font-weight: 500; }
/* G1d: "Translate" menu = the bar's one solid action; the three translate buttons inside are plain rows. */
.tr-translate { position: relative; flex: 0 0 auto; }
.tr-translate > summary { display: inline-flex; align-items: center; gap: 8px; min-height: 26px; padding: 0 10px; border: 1px solid var(--color-accent-line, var(--lime));
  border-radius: var(--radius-xs, 4px); background: var(--color-accent, var(--lime)); color: var(--color-accent-on, var(--lime-ink)); font-weight: 700; white-space: nowrap; cursor: pointer; list-style: none; user-select: none; }
.tr-translate > summary::-webkit-details-marker { display: none; }
.tr-translate > summary::after { content: ""; width: 5px; height: 5px; margin-top: -3px; border-right: 1.5px solid currentColor; border-bottom: 1.5px solid currentColor; transform: rotate(45deg); }
.tr-translate[open] > summary::after { margin-top: 3px; transform: rotate(225deg); }
.tr-translate > summary:hover { background: var(--color-accent-hover, var(--lime)); }
.tr-menu { position: absolute; z-index: 30; top: calc(100% + 4px); left: 0; display: grid; min-width: 190px; padding: 4px; border: 1px solid var(--line);
  border-radius: var(--radius-sm, 6px); background: var(--panel); box-shadow: var(--shadow-float, none); }
.tr-head .tr-menu button { justify-content: flex-start; min-height: 30px; border: 0; border-radius: var(--radius-xs, 4px); background: transparent; color: var(--ink); font-weight: 600; text-align: left; }
.tr-head .tr-menu button:hover, .tr-head .tr-menu button:focus-visible { background: var(--color-surface-hover, var(--paper)); }
.tr-head .tr-downloads { display: inline-flex; gap: 6px; padding-left: 10px; border-left: 1px solid var(--line); }
.app.ws-split .tr-head .tr-downloads button:last-child { display: none; }
/* The app's Layout menu (layout-controls.js) drives the pane too: "Right panel" = the dock width, "Interface size" = the
   bar and dock zoom (never the pages, so boxes and text stay at their pixel places). Old apps: the former 264px, 100%. */
.tr-body { display: grid; grid-template-columns: minmax(0, 1fr) min(var(--right-w, 264px), 50%); min-height: 0; }   /* never more than half: the pages stay usable */
.tr-head, .tr-dock { zoom: var(--ui-zoom, 1); }
.tr-pages { overflow: auto; min-height: 0; background: var(--paper, #e9eae4); overscroll-behavior: contain; }
html[data-theme="dark"] .tr-pages { background: var(--color-bg, #0f110e); }
.tr-strip { width: calc(var(--tr-scale, 1) * min(100%, 860px)); margin: 0 auto; }
.tr-head .tr-read[aria-pressed="true"] { background: var(--color-accent-100, var(--lime)); border-color: var(--color-accent-line, var(--lime)); color: var(--color-accent-ink, var(--lime-ink)); }
/* Read Chapter: final pages only, full width, no editing panel. */
.tr-pane.tr-reading .tr-body { grid-template-columns: minmax(0, 1fr) !important; }
.tr-pane.tr-reading .tr-dock { display: none; }
.tr-pane.tr-reading figure[data-page] figcaption { display: none; }
@media (max-width: 1100px) { .tr-head .size-slider label { display: none; } .tr-head .size-slider input { width: 80px; } }
/* Half-width (Side by side): compact header. */
.app.ws-split .tr-head .tr-chapter, .app.ws-split .tr-head .size-slider label, .app.ws-split .tr-head .size-slider button { display: none; }
.app.ws-split .tr-head .size-slider input { width: 84px; }
.app.ws-split .tr-head .tr-state { max-width: 150px; overflow: hidden; text-overflow: ellipsis; }
.tr-strip figure[data-page] { position: relative; margin: 0; line-height: 0; }
.tr-strip figure[data-page] img { display: block; width: 100%; height: auto; user-select: none; -webkit-user-drag: none; }
.tr-strip figure[data-page] img:not(.loaded) { min-height: 60vh; background: repeating-linear-gradient(45deg, var(--line, #dfe0d9) 0 10px, var(--paper, #e6e7e0) 10px 20px); }
.tr-strip figure[data-page] figcaption { position: absolute; z-index: 2; left: 0; top: 0; padding: 2px 6px; background: #171916d9; color: #fff;
  font: 600 var(--font-size-meta, 11px)/16px var(--font-mono, ui-monospace, Consolas, monospace); pointer-events: none; }
.tr-empty { display: grid; place-items: center; height: 100%; padding: 24px; color: var(--muted); text-align: center; font-size: 12px; line-height: 1.6; }
.tr-empty strong { display: block; color: var(--ink); font-size: 13px; }
.tr-dock { min-height: 0; overflow: hidden; display: grid; grid-template-rows: 30px minmax(0, 1fr); border-left: 1px solid var(--line); background: var(--panel, #171916); }
.tr-tabs { display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; border-bottom: 1px solid var(--line, #30332c); }
.tr-tabs button { border: 0; border-right: 1px solid var(--line, #30332c); background: transparent; color: var(--muted, #a9ada2); font: 650 11px/1 inherit; cursor: pointer; }
.tr-tabs button:last-child { border-right: 0; }
.tr-tabs button[aria-selected="true"] { background: transparent; color: var(--ink, #eef0e8); box-shadow: inset 0 -2px 0 var(--color-accent-line, var(--lime)); }
.tr-tab-body { min-height: 0; overflow: hidden; }
.tr-tab-body[hidden] { display: none; }
.tr-strip figure[data-page] { overflow: visible; }
.tr-highlight { position: absolute; z-index: 7; border: 2px solid #e0b13a; background: #e0b13a1f; pointer-events: none; }
`;

export function createTranslationPane({ host, api, getBatchId, getPages, getChapterName = () => "",
                                        onLayout = () => {}, onReadingChange = () => {} }) {
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);

  const pane = document.createElement("section");
  pane.className = "tr-pane";
  pane.setAttribute("aria-label", "Translation workspace");
  pane.innerHTML = `
    <header class="tr-head">
      <span class="tr-title">Translation</span>
      <span class="tr-chapter" data-tr="chapter">No chapter</span>
      <span class="tr-spacer"></span>
      <span data-tr="size"></span>
      <span class="tr-state" data-tr="state" data-tone="idle">translation AI · idle</span>
      <button type="button" class="tr-read" data-tr="read" aria-pressed="false" title="Read the translated chapter as the reader will see it (no editing outlines)">Read Chapter</button>
      <button type="button" data-tr="reload" title="Reload the pages (after repairs in the cleaner)">Reload</button>
    </header>
    <div class="tr-body">
      <div class="tr-pages rt-text" data-rt-content data-tr="pages"></div>
      <div class="tr-dock">
        <div class="tr-tabs" role="tablist">
          <button type="button" role="tab" data-tab="editor" aria-selected="true" title="Text editor (typesetting)">Editor</button>
          <button type="button" role="tab" data-tab="ocr" aria-selected="false" title="Detected regions: OCR, translation and cleaning per balloon">Regions</button>
        </div>
        <div class="tr-tab-body" data-tr="dock"></div>
        <div class="tr-tab-body" data-tr="ocr" hidden></div>
      </div>
    </div>`;
  host.append(pane);
  const q = name => pane.querySelector(`[data-tr="${name}"]`);
  const pages = q("pages");
  let shownBatch = null;
  let visible = false;

  function emptyState() {
    pages.innerHTML = `<div class="tr-empty"><div><strong>No cleaned chapter yet</strong>
      Clean a chapter in the Cleaner (or in Side by side), then translate it here.<br>
      Load a script or click a balloon to type.</div></div>`;
  }

  function build() {
    const batchId = getBatchId();
    const list = getPages() || [];
    q("chapter").textContent = batchId ? `${getChapterName() || "Chapter"} · ${list.length} pages` : "No chapter";
    if (!batchId || !list.length) { shownBatch = null; emptyState(); return; }
    const strip = document.createElement("div");
    strip.className = "tr-strip";
    const stamp = Date.now();
    list.forEach((page, index) => {
      const figure = document.createElement("figure");
      figure.dataset.page = String(index + 1);
      const img = document.createElement("img");
      img.loading = "lazy";
      img.decoding = "async";
      img.draggable = false;
      img.alt = `Page ${index + 1}: ${page.file}`;
      img.addEventListener("load", () => img.classList.add("loaded"), { once: true });
      img.src = `${api.batchPageUrl(batchId, index + 1)}?v=${stamp}`;
      const caption = document.createElement("figcaption");
      caption.textContent = String(index + 1).padStart(2, "0");
      figure.append(img, caption);
      strip.append(figure);
    });
    pages.replaceChildren(strip);
    shownBatch = batchId;
  }

  function release() {             // hidden: drop decoded images so they do not hold memory
    pages.querySelectorAll("img").forEach(img => { img.removeAttribute("src"); });
    pages.replaceChildren();
    shownBatch = null;
  }

  q("reload").addEventListener("click", () => { const top = pages.scrollTop; build(); pages.scrollTop = top; });

  // Page size: scales the strip; the scroll position stays on the same page.
  const size = createSizeSlider({
    host: q("size"), key: "toonix-tr-page-size", label: "Page size", min: 40, max: 200, value: 100,
    title: "Display size of the pages on the translation screen",
    onChange: value => {
      const ratio = pages.scrollHeight > pages.clientHeight ? pages.scrollTop / (pages.scrollHeight - pages.clientHeight) : 0;
      pane.style.setProperty("--tr-scale", String(value / 100));
      requestAnimationFrame(() => {
        if (pages.scrollHeight > pages.clientHeight) pages.scrollTop = ratio * (pages.scrollHeight - pages.clientHeight);
        onLayout();
      });
    },
  });

  // Dock tabs: text editor / OCR of the original page.
  const tabListeners = [];
  function selectTab(name) {
    pane.querySelectorAll(".tr-tabs [data-tab]").forEach(button => button.setAttribute("aria-selected", String(button.dataset.tab === name)));
    q("dock").hidden = name !== "editor";
    q("ocr").hidden = name !== "ocr";
    tabListeners.forEach(fn => fn(name));
  }
  pane.querySelector(".tr-tabs").addEventListener("click", event => {
    const button = event.target.closest("[data-tab]");
    if (button) selectTab(button.dataset.tab);
  });

  // Pane width changes (Side by side, window resize, layout panels): re-place the text layers, and keep the same page
  // (and place in it) in the middle: the pages scale with the width, so the same scrollTop would show another page
  // (Translation -> Side by side jumped from page 34 to 39).
  let anchor = null, lastWidth = 0;
  pages.addEventListener("scroll", () => { if (visible) anchor = self.position(); }, { passive: true });
  new ResizeObserver(() => {
    if (!visible) return;
    const width = pages.clientWidth, changed = lastWidth && width !== lastWidth;
    lastWidth = width;
    if (changed && anchor) self.goTo(anchor.page, anchor.at);
    onLayout();
  }).observe(pages);

  // Read Chapter: final result, no box outlines, panel hidden. Toggle again to keep editing.
  function setReading(on) {
    pane.classList.toggle("tr-reading", on);
    q("read").setAttribute("aria-pressed", String(on));
    q("read").textContent = on ? "Back to editing" : "Read Chapter";
    onReadingChange(on);
    requestAnimationFrame(onLayout);
  }
  q("read").addEventListener("click", () => setReading(!pane.classList.contains("tr-reading")));

  const self = {
    element: pane,
    view: pages,
    panelHost: q("dock"),
    ocrHost: q("ocr"),
    selectTab,
    onTab: fn => tabListeners.push(fn),
    /** Outline a box (page pixels) on a page, e.g. the balloon of an OCR line. null clears. */
    highlight(number, box) {
      pages.querySelectorAll(".tr-highlight").forEach(el => el.remove());
      if (!number || !box || !box.every(Number.isFinite)) return;   // y may be outside the page (balloon across the seam)
      const figure = pages.querySelector(`figure[data-page="${number}"]`);
      const img = figure?.querySelector("img");
      if (!isLoaded(img)) return;
      const s = img.getBoundingClientRect().width / img.naturalWidth;
      const el = document.createElement("div");
      el.className = "tr-highlight";
      el.style.left = `${img.offsetLeft + box[0] * s}px`;
      el.style.top = `${img.offsetTop + box[1] * s}px`;
      el.style.width = `${(box[2] - box[0]) * s}px`;
      el.style.height = `${(box[3] - box[1]) * s}px`;
      figure.append(el);
    },
    scrollToPage(number, y = 0) {
      const img = pages.querySelector(`figure[data-page="${number}"] img`);
      if (!img) return;
      const s = isLoaded(img) ? img.getBoundingClientRect().width / img.naturalWidth : 1;
      const top = img.getBoundingClientRect().top - pages.getBoundingClientRect().top + pages.scrollTop + y * s - 80;
      pages.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
    },
    /** Scroll so the center of a box (page pixels) sits in the middle of the pane, both axes. */
    centerBox(number, box) {
      const img = pages.querySelector(`figure[data-page="${number}"] img`);
      if (!img || !box || !box.every(Number.isFinite)) return;
      const s = isLoaded(img) ? img.getBoundingClientRect().width / img.naturalWidth : 1;
      const at = img.getBoundingClientRect(), view = pages.getBoundingClientRect();
      pages.scrollTo({
        top: Math.max(0, at.top - view.top + pages.scrollTop + (box[1] + box[3]) / 2 * s - pages.clientHeight / 2),
        left: Math.max(0, at.left - view.left + pages.scrollLeft + (box[0] + box[2]) / 2 * s - pages.clientWidth / 2),
        behavior: "smooth",
      });
    },
    /** Side by side: {page, at} = the page at the middle of the pane and how far down it (0..1). */
    position() {
      const page = this.visiblePage();
      const img = page && pages.querySelector(`figure[data-page="${page}"] img`);
      const r = img?.getBoundingClientRect();
      if (!r?.height) return null;
      const middle = pages.getBoundingClientRect().top + pages.clientHeight / 2;
      return { page, at: Math.min(1, Math.max(0, (middle - r.top) / r.height)) };
    },
    /** Put `at` (0..1) of `page` in the middle of the pane, at once (following the other pane). */
    goTo(page, at = 0) {
      const img = pages.querySelector(`figure[data-page="${page}"] img`);
      const r = img?.getBoundingClientRect();
      if (!r?.height) return;
      pages.scrollTop += r.top + at * r.height - (pages.getBoundingClientRect().top + pages.clientHeight / 2);
    },
    onScroll: fn => pages.addEventListener("scroll", fn, { passive: true }),
    /** Page number closest to the middle of the pane. */
    visiblePage() {
      const middle = pages.getBoundingClientRect().top + pages.clientHeight / 2;
      let best = null, bestDistance = Infinity;
      for (const figure of pages.querySelectorAll("figure[data-page]")) {
        const r = figure.getBoundingClientRect();
        const d = r.top <= middle && r.bottom >= middle ? 0 : Math.min(Math.abs(r.top - middle), Math.abs(r.bottom - middle));
        if (d < bestDistance) { bestDistance = d; best = Number(figure.dataset.page); }
      }
      return best;
    },
    show() {
      visible = true;
      if (shownBatch !== getBatchId() || !pages.children.length) build();
    },
    hide() { visible = false; anchor = null; lastWidth = 0; release(); if (pane.classList.contains("tr-reading")) setReading(false); },
    size,
    setReading,
    get reading() { return pane.classList.contains("tr-reading"); },
    /** Rebuild (e.g. a new chapter was cleaned) if visible. */
    chapterChanged() { if (visible) build(); else shownBatch = null; },
    reload() { if (visible) build(); },
    setStatus(text, tone = "idle") {
      q("state").textContent = text;
      q("state").dataset.tone = tone;
    },
    get visible() { return visible; },
  };
  return self;
}
