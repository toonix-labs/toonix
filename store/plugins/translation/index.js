/* Built-in "Translation" plugin. Same contract as any external plugin (see docs/plugins.md):
 *
 *   export function activate(ctx) -> { show(), hide(), chapterChanged(), dispose() }
 *
 * show()/hide() are the lifecycle: the translation AI (balloon detection queue, OCR) runs only
 * between show() and hide(). Pending text is saved into the pages on hide(). */
import { createTranslationPane } from "./translation-pane.js";
import { createTypesetter } from "./typesetter.js";
import { createRegionsPanel } from "./regions-panel.js";

export function activate(ctx) {
  const { api, chapter, ui } = ctx;
  let typesetter = null;
  let ocr = null;
  const pane = createTranslationPane({
    host: ctx.root, api,
    getBatchId: chapter.id, getPages: chapter.pages, getChapterName: chapter.name,
    onLayout: () => { typesetter?.relayout(); ocr?.relayout(); },
    onReadingChange: reading => { if (reading) typesetter?.clearSelection(); },
  });
  typesetter = createTypesetter({
    api, view: pane.view, panelHost: pane.panelHost, settings: ctx.settings, cleaner: ctx.cleaner,
    getBatchId: chapter.id, getPages: chapter.pages,
    toast: ui.toast, onError: ui.error, exportBlob: ui.download,
    // Background detection of every page is an opt-in (Settings → Background work).
    shouldPrefetch: () => Boolean(ctx.settings?.get("balloonPrefetch")),
    onStatus: ({ state, done, total }) => {
      const text = state === "detecting" ? `balloons ${done}/${total}` : state === "ready" ? `ready · ${done}/${total} pages`
        : state === "on-demand" ? "ready" : "stopped";
      const tone = state === "detecting" ? "busy" : state === "ready" || state === "on-demand" ? "run" : "idle";
      pane.setStatus(`translation AI · ${text}`, tone);
      ui.status(state === "detecting" ? `${done}/${total}` : state === "ready" || state === "on-demand" ? "on" : "off", tone);
    },
  });
  // OCR + machine translation in one flow (Settings → Translation: source, target, automatic).
  // Regions of the shared scanner (same detection as the cleaner): OCR, translation, cleaning.
  ocr = createRegionsPanel({
    host: pane.ocrHost, api, getBatchId: chapter.id, getPages: chapter.pages, pane, typesetter, toast: ui.toast, onError: ui.error,
    cleaner: ctx.cleaner,                                  // null without "cleaner:read" (limpador:access)
    storage: ctx.can?.("storage") === false ? null : ctx.storage,
    settings: ctx.settings,
  });
  pane.selectTab("ocr");                                    // open on OCR + translation

  // Header: one button = read the page in view + translate it + place the text.
  const quick = document.createElement("button");
  quick.type = "button";
  quick.className = "tr-quick";
  quick.textContent = "Translate page";
  quick.title = "Read every region of the page in view (OCR), translate it and place it in its balloon";
  quick.addEventListener("click", () => { pane.selectTab("ocr"); ocr.translateNow(); });
  const whole = document.createElement("button");
  whole.type = "button";
  whole.className = "tr-quick";
  whole.textContent = "Translate chapter";
  whole.title = "Translate EVERY page of the chapter (skips pages already done) and place the text; shows progress and can be stopped";
  whole.addEventListener("click", () => { pane.selectTab("ocr"); ocr.translateChapter(); });

  // ---- direct download of the finished pages (cleaned + translated) ------------------------------
  const head = pane.element.querySelector(".tr-head");
  const downloads = document.createElement("span");
  downloads.className = "tr-downloads";
  downloads.innerHTML = `<button type="button" data-dl="page" title="Save the page in view (cleaned + your text) as a PNG on this computer">Download page</button>
    <button type="button" data-dl="all" title="Save every finished page in one ZIP">Download all</button>`;
  const again = document.createElement("button");
  again.type = "button";
  again.className = "tr-quick";
  again.textContent = "Retranslate chapter";
  again.title = "Translate every page again with the language and engine selected now. Original text is kept.";
  again.addEventListener("click", () => { pane.selectTab("ocr"); ocr.retranslateChapter(); });
  // G1d: the three translate buttons (the same elements and handlers) live in one "Translate" menu.
  const menu = document.createElement("details");
  menu.className = "tr-translate";
  menu.innerHTML = `<summary title="Translate the page in view or the whole chapter">Translate</summary><div class="tr-menu"></div>`;
  menu.lastElementChild.append(whole, again, quick);
  const closeMenu = () => { menu.open = false; };
  menu.addEventListener("click", event => { if (event.target.closest(".tr-menu button")) closeMenu(); });
  // Near the right edge the menu opens leftwards (half width, 1280 px: it went off screen).
  menu.addEventListener("toggle", () => {
    const list = menu.lastElementChild;
    list.style.left = list.style.right = "";
    if (menu.open && list.getBoundingClientRect().right > innerWidth) { list.style.left = "auto"; list.style.right = "0"; }
  });
  const outside = event => { if (menu.open && !menu.contains(event.target)) closeMenu(); };
  // Escape closes the open menu first (capture: the app's own Escape actions wait for the next press).
  const escape = event => {
    if (event.key !== "Escape" || !menu.open) return;
    event.stopPropagation();
    const inside = menu.contains(document.activeElement);
    closeMenu();
    if (inside) menu.querySelector("summary").focus();
  };
  document.addEventListener("pointerdown", outside, true);   // capture: the cleaner canvas stops its own pointer events
  document.addEventListener("keydown", escape, true);
  head.append(menu, downloads);
  // Changing the target language/engine in Settings takes effect at once in the open panel.
  ctx.settings?.onChange?.(key => { if (["translateTarget", "translateSource", "translateEngine"].includes(key)) ocr.settingsChanged(); });
  const baseName = () => (chapter.name() || "chapter").replace(/[\\/:*?"<>|]+/g, "_");

  /** Pending text goes into the pages; a page that could not be saved stops the download (never a page without its text). */
  async function writePendingText() {
    const { failed } = await typesetter.applyAll({ quiet: true });
    if (failed.length) throw new Error(`The text could not be saved on page(s) ${failed.join(", ")}. Nothing was exported: try again.`);
  }

  async function download(kind) {
    const batchId = chapter.id();
    if (!batchId) { ui.toast("Clean a chapter first."); return; }
    const buttons = downloads.querySelectorAll("button");
    buttons.forEach(b => { b.disabled = true; });
    try {
      await writePendingText();
      if (kind === "all") {
        ui.download(await api.batchBlob(batchId), `${baseName()}-translated.zip`);
        ui.toast("Chapter ZIP saved with every finished page.");
        return;
      }
      const number = pane.visiblePage() || 1;
      const file = chapter.pages()[number - 1]?.file || `${number}.png`;
      const stem = file.replace(/\.[^.]+$/, "");
      ui.download(await api.batchPage(batchId, number), `${baseName()}-${stem}.png`);
      ui.toast(`Page ${number} saved.`);
    } catch (error) { ui.error(error, "Download failed"); }
    finally { buttons.forEach(b => { b.disabled = false; }); }
  }
  downloads.addEventListener("click", event => {
    const button = event.target.closest("[data-dl]");
    if (button) download(button.dataset.dl);
  });

  // ---- side by side: the cleaner follows the page (and place) in view here, and the other way round ----
  // Only the view moves: nothing is saved or edited. Each side ignores the scroll the other one caused.
  if (ctx.cleaner?.onViewChange) {
    const syncOn = () => ctx.storage.get("splitSync", true) !== false;
    const sync = document.createElement("button");
    sync.type = "button";
    sync.className = "tr-quick";
    sync.textContent = "⇅ Sync cleaner";
    sync.title = "Side by side: the cleaner shows the same page and place as this pane, and the other way round. Off: move each pane on its own.";
    const paint = () => sync.setAttribute("aria-pressed", String(syncOn()));
    paint();
    head.insertBefore(sync, menu);                    // before the Translate menu: always visible, even side by side
    let quietUntil = 0, frame = 0;
    // Also with the cleaner hidden (Translation screen): the app then only records the page, so Side by side opens
    // on the page being translated instead of where the cleaner was left.
    const push = () => {
      const p = pane.position();
      if (p) ctx.cleaner.showPage(p.page, p.at);
    };
    sync.addEventListener("click", () => {
      try { ctx.storage.set("splitSync", !syncOn()); } catch { /* no storage permission: stays on */ }
      paint();
      if (syncOn()) push();
    });
    pane.onScroll(() => {
      if (!syncOn() || performance.now() < quietUntil) return;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(push);
    });
    ctx.cleaner.onViewChange(({ page, at }) => {
      if (!syncOn() || !pane.visible || !ctx.cleaner.visible()) return;
      quietUntil = performance.now() + 300;           // our own scroll below is not sent back
      pane.goTo(page, at ?? 0);
    });
  }

  function alignTo(page, tries = 20) {
    if (pane.position()?.page === page) return;
    pane.goTo(page, 0.5);                // middle of the page: never ambiguous with the end of the previous one
    if (pane.position()?.page !== page && tries > 0) setTimeout(() => alignTo(page, tries - 1), 100);   // images still sizing
  }

  // ---- the cleaner saved an edit (repair, AI, paint, undo/redo, clean again): refresh only those pages here ----
  ctx.cleaner?.onImageEdited?.(({ batchId, pages }) => {
    if (!pane.visible || batchId !== chapter.id()) return;      // hidden: the pages are rebuilt fresh on show()
    pages.forEach(number => typesetter.pageImageChanged(number));
  });

  return {
    async show() {
      pane.show();
      await typesetter.setActive(true);
      // Coming from the cleaner: open on its page (the pane is rebuilt from page 1 when shown).
      const now = ctx.cleaner?.currentPage?.();
      if (now && now.batchId === chapter.id()) alignTo(now.page);
      ocr.setActive(true);
      if (!chapter.id()) { pane.setStatus("translation AI · waiting for a chapter", "idle"); ui.status("waiting", "idle"); }
    },
    async hide() {
      ocr.setActive(false);
      await typesetter.setActive(false);   // saves pending text, stops the balloon queue
      pane.hide();                          // releases the page images
      ui.status("off", "idle");
    },
    chapterChanged() {
      pane.chapterChanged();
      typesetter.chapterChanged();
      ocr.chapterChanged();
    },
    beforeExport: () => writePendingText(),       // the app's top "Export" button
    dispose() { document.removeEventListener("pointerdown", outside, true); document.removeEventListener("keydown", escape, true); ocr.dispose(); pane.element.remove(); },
  };
}
