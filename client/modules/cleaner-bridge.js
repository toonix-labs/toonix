/* Bridge between the cleaner and plugins (permission "cleaner:read").
 *
 * The cleaner (index.html) tells the bridge when its page may have changed (`notify()`); plugins
 * read the current page, subscribe to changes and can point at a box on the cleaner's image
 * (`highlight`). Read-only on purpose: plugins never get the cleaner's internal state.
 *
 *   const bridge = createCleanerBridge({ getBatchId, getPage, findImages });
 *   bridge.notify();                       // cleaner: page/layout changed
 *   bridge.currentPage()                   // -> { batchId, page } | null
 *   const off = bridge.onPageChange(fn)    // fn({ batchId, page })
 *   bridge.highlight(page, [x1, y1, x2, y2] | null)   // box in image pixels
 * Side by side (follow the same place in both panes):
 *   bridge.viewChanged()                   // cleaner: the user scrolled (rAF-throttled here)
 *   const off = bridge.onViewChange(fn)    // fn({ batchId, page, at }) at = 0..1 down the page, at the pane's middle
 *   bridge.showPage(page, at)              // move the cleaner there; its own echo is not reported back
 *   bridge.visible()                       // is the cleaner on screen next to the plugin?
 *   (cleaner hidden, e.g. Translation screen: showPage only records the page via followHidden, so Side by side
 *    opens where the plugin is; nothing is drawn)
 * Edits made in the cleaner (repair, AI, paint, undo/redo, clean again):
 *   bridge.imageEdited(batchId, [pages])   // cleaner: these cleaned pages (and their text-free copy) changed
 *   const off = bridge.onImageEdited(fn)   // fn({ batchId, pages }) */

const CSS = `
.cb-highlight { position: fixed; z-index: 30; border: 2px solid #e0b13a; background: #e0b13a1f; pointer-events: none;
  transition: opacity .15s ease; }
`;

export function createCleanerBridge({ getBatchId, getPage, findImages, onPageEdited = () => {}, onChapterUpdated = () => {},
                                     getPosition = () => null, showPage = null, isVisible = () => false,
                                     followHidden = () => {} }) {
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);

  // ---- side by side: where the cleaner is, and moving it (no echo loops) -------------------------
  const viewListeners = new Set();
  let viewFrame = 0, lastView = "", quietUntil = 0;
  function viewChanged() {
    cancelAnimationFrame(viewFrame);
    viewFrame = requestAnimationFrame(() => {
      const now = currentPage();
      if (!now || !viewListeners.size) return;
      const at = getPosition(now.page);
      const key = `${now.batchId}:${now.page}:${at === null ? "" : at.toFixed(3)}`;
      if (key === lastView) return;
      lastView = key;
      if (performance.now() < quietUntil) return;    // the scroll WE made (showPage): never sent back
      for (const fn of viewListeners) {
        try { fn({ ...now, at }); } catch (error) { console.error("cleaner bridge view listener", error); }
      }
    });
  }

  const listeners = new Set();
  const editListeners = new Set();
  let last = "";
  let mark = null;          // { page, box }
  let marks = [];
  let frame = 0;

  function currentPage() {
    const batchId = getBatchId();
    const page = batchId ? getPage() : null;
    return batchId && page ? { batchId, page } : null;
  }

  function notify() {
    const now = currentPage();
    const key = now ? `${now.batchId}:${now.page}` : "";
    if (key === last) { if (mark) place(); return; }
    last = key;
    clear();
    for (const fn of listeners) {
      try { fn(now); } catch (error) { console.error("cleaner bridge listener", error); }
    }
  }

  function clear() {
    marks.forEach(el => el.remove());
    marks = [];
    mark = null;
    cancelAnimationFrame(frame);
  }

  function place() {
    if (!mark) return;
    const images = findImages(mark.page).filter(img => (img.naturalWidth || img.width) && img.isConnected);
    while (marks.length < images.length) {
      const el = document.createElement("div");
      el.className = "cb-highlight";
      document.body.append(el);
      marks.push(el);
    }
    marks.splice(images.length).forEach(el => el.remove());
    images.forEach((img, i) => {
      const rect = img.getBoundingClientRect();
      const natural = img.naturalWidth || Number(img.dataset.naturalWidth) || img.width;
      const s = rect.width / natural;
      const [x1, y1, x2, y2] = mark.box;
      Object.assign(marks[i].style, {
        left: `${rect.left + x1 * s}px`, top: `${rect.top + y1 * s}px`,
        width: `${(x2 - x1) * s}px`, height: `${(y2 - y1) * s}px`,
      });
    });
  }

  // Follow scrolling/resizing only while a highlight is shown.
  const follow = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(place); };
  window.addEventListener("scroll", () => { if (mark) follow(); }, { capture: true, passive: true });
  window.addEventListener("resize", () => { if (mark) follow(); });

  return {
    notify,
    currentPage,
    /** A page was changed on the server (cleaned regions): the cleaner shows the new version. */
    pageEdited: page => onPageEdited(page),
    /** The page list changed on the server (a page was deleted). */
    chapterUpdated: batch => onChapterUpdated(batch),
    onPageChange(fn) { listeners.add(fn); return () => listeners.delete(fn); },
    imageEdited(batchId, pages) {
      for (const fn of editListeners) {
        try { fn({ batchId, pages: [...pages] }); } catch (error) { console.error("cleaner bridge edit listener", error); }
      }
    },
    onImageEdited(fn) { editListeners.add(fn); return () => editListeners.delete(fn); },
    viewChanged,
    onViewChange(fn) { viewListeners.add(fn); return () => viewListeners.delete(fn); },
    visible: () => Boolean(isVisible()),
    async showPage(page, at = 0) {
      if (!showPage) return false;
      if (!isVisible()) { followHidden(page, at); return false; }
      quietUntil = performance.now() + 400;
      try { await showPage(page, at); } finally { quietUntil = performance.now() + 250; }   // its scroll events settle first
      return true;
    },
    highlight(page, box) {
      clear();
      if (!page || !box) return;
      mark = { page, box };
      place();
    },
    /** Scroll the cleaner so the box is visible (reading view / large pages). */
    reveal(page, box) {
      const img = findImages(page)[0];
      if (!img) return;
      const rect = img.getBoundingClientRect();
      const s = rect.width / (img.naturalWidth || img.width || 1);
      const scroller = img.closest("#canvasViewport") || document.scrollingElement;
      scroller.scrollBy({ top: rect.top + (box?.[1] || 0) * s - window.innerHeight / 3, behavior: "smooth" });
    },
  };
}
