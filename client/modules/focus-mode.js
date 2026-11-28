/* Focus mode: a click beside the page (empty area of the page viewer, not on the image and not on a
 * control) fades/slides out every control floating over the pages; the next click beside the page,
 * or Esc, brings them back. Turned on/off in Settings ("hideControlsOnOutsideClick").
 *
 *   const focus = createFocusMode({ viewport, layout, isEnabled, toast });
 *   focus.show()   // force the controls back (e.g. when the setting is turned off) */

const CSS = `
/* Controls that float over the pages. Always transitioned, so hiding and showing are smooth. (The chapter review bar
   is part of the stage, not over the pages: it always stays.) */
.reader-tools, #batchPanel, .canvas-hint, .batch-compare-column figcaption {
  transition: opacity .22s ease, transform .22s ease, visibility 0s linear 0s; }
.layout.focus-hidden .batch-compare-column figcaption, .layout.focus-hidden .canvas-hint {
  opacity: 0; transform: translateY(-10px); pointer-events: none; visibility: hidden;
  transition: opacity .22s ease, transform .22s ease, visibility 0s linear .22s; }
body.focus-hidden .reader-tools { opacity: 0; transform: translateX(16px); pointer-events: none; visibility: hidden;
  transition: opacity .22s ease, transform .22s ease, visibility 0s linear .22s; }
.layout.focus-hidden #batchPanel { opacity: 0; transform: translateY(12px); pointer-events: none; visibility: hidden;
  transition: opacity .22s ease, transform .22s ease, visibility 0s linear .22s; }
.focus-tip { position: fixed; z-index: 40; left: 50%; bottom: 18px; transform: translate(-50%, 6px); padding: 6px 10px;
  border: 1px solid #3a3e35; border-radius: 3px; background: #191b17; color: #d9dcd2; font-size: 11px; opacity: 0;
  pointer-events: none; transition: opacity .2s ease, transform .2s ease; }
.focus-tip.show { opacity: 1; transform: translate(-50%, 0); }
@media (prefers-reduced-motion: reduce) {
  .reader-tools, #batchPanel, .canvas-hint, .batch-compare-column figcaption,
  .focus-tip { transition: none !important; }
}
`;

// Things that are part of the page or interactive: a click on them never toggles focus mode.
const NOT_OUTSIDE = "img, canvas, figure[data-page], .batch-compare-column, button, input, select, textarea, a, label, "
  + "[contenteditable], .batch-review-toolbar, .reader-tools, #batchPanel, .ts-layer, .ts-box, .empty-state, .error-card";
const MOVE_TOLERANCE = 6;   // px: a drag (pan) is not a click

export function createFocusMode({ viewport, layout, isEnabled = () => true }) {
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);
  const tip = document.createElement("div");
  tip.className = "focus-tip";
  tip.textContent = "Controls hidden · click beside the page or press Esc to show them";
  document.body.append(tip);

  let hidden = false;
  let down = null;
  let tipTimer = 0;

  function set(next) {
    hidden = next;
    layout.classList.toggle("focus-hidden", next);
    document.body.classList.toggle("focus-hidden", next);   // the reader-tools palette lives in <body>
    clearTimeout(tipTimer);
    tip.classList.toggle("show", next);
    if (next) tipTimer = setTimeout(() => tip.classList.remove("show"), 2200);
  }

  const hasPages = () => !viewport.querySelector("#batchReview")?.classList.contains("hidden")
    || !viewport.querySelector("#canvasSurface")?.classList.contains("hidden");

  viewport.addEventListener("pointerdown", event => {
    down = event.button === 0 ? { x: event.clientX, y: event.clientY, target: event.target } : null;
  }, true);
  viewport.addEventListener("click", event => {
    const start = down;
    down = null;
    if (!isEnabled() || !start || !hasPages()) return;
    if (Math.hypot(event.clientX - start.x, event.clientY - start.y) > MOVE_TOLERANCE) return;
    if (start.target.closest?.(NOT_OUTSIDE) || event.target.closest?.(NOT_OUTSIDE)) return;
    if (window.getSelection()?.toString()) return;
    set(!hidden);
  });
  window.addEventListener("keydown", event => {
    if (event.key === "Escape" && hidden) set(false);
  });

  return {
    show: () => set(false),
    get hidden() { return hidden; },
  };
}
