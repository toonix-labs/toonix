/* Collapse / expand a panel with a small chevron button (F3: AI progress bars, page upload area).
 *
 *   const c = createCollapsible({ target, host, key, label, summary });
 *   target   element that shrinks (class .cl-collapsed; its CSS says how small: a strip or nothing)
 *   host     where the chevron button goes (default: target; it then stays visible as the strip's only content)
 *   key      remembered for this work session (sessionStorage "toonix-collapsed:<key>")
 *   summary  () => text shown next to the chevron while collapsed (e.g. "Chapter · 45%"); kept live
 * Collapsing only hides: the element stays in the DOM, so progress keeps updating and nothing is cancelled. */

const CSS = `
.cl-toggle { display: inline-flex; align-items: center; gap: 6px; min-height: 24px; padding: 0 6px; border: 1px solid transparent;
  border-radius: 4px; background: transparent; color: var(--muted); font: 600 var(--font-size-meta)/1 var(--font-mono, monospace);
  cursor: pointer; white-space: nowrap; }
.cl-toggle:hover { border-color: var(--line); color: var(--ink, inherit); background: var(--color-surface-hover, transparent); }
.cl-toggle:focus-visible { outline: 2px solid var(--color-accent-line); outline-offset: 1px; }
.cl-toggle .icon { width: 16px; height: 16px; transition: transform .18s ease-out; }
.cl-toggle[aria-expanded="false"] .icon { transform: rotate(180deg); }
.cl-toggle .cl-summary { max-width: min(46vw, 520px); overflow: hidden; text-overflow: ellipsis; }
.cl-toggle .cl-summary:empty { display: none; }
.cl-collapsed { overflow: hidden; }
@media (prefers-reduced-motion: reduce) { .cl-toggle .icon { transition: none; } }
`;
const CHEVRON = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 15l6-6 6 6"/></svg>';
let styled = false;

export function createCollapsible({ target, host = target, key, label, summary = () => "" }) {
  if (!styled) { const s = document.createElement("style"); s.textContent = CSS; document.head.append(s); styled = true; }
  const storeKey = `toonix-collapsed:${key}`;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "cl-toggle";
  button.innerHTML = `${CHEVRON}<span class="cl-summary"></span>`;
  if (!target.id) target.id = `cl-${key}`;
  button.setAttribute("aria-controls", target.id);
  host.append(button);
  const text = button.querySelector(".cl-summary");

  let collapsed = false;
  try { collapsed = sessionStorage.getItem(storeKey) === "1"; } catch { /* storage blocked: starts open */ }
  const paint = () => {
    target.classList.toggle("cl-collapsed", collapsed);
    button.setAttribute("aria-expanded", String(!collapsed));
    button.title = `${collapsed ? "Show" : "Hide"} ${label}`;
    button.setAttribute("aria-label", button.title);
    text.textContent = collapsed ? summary() : "";
  };

  function set(next) {
    if (next === collapsed) return;
    const from = target.getBoundingClientRect().height;
    collapsed = next;
    paint();
    try { sessionStorage.setItem(storeKey, collapsed ? "1" : "0"); } catch { /* storage blocked */ }
    const to = target.getBoundingClientRect().height;
    if (from && from !== to && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
      target.animate([{ height: `${from}px`, overflow: "hidden" }, { height: `${to}px`, overflow: "hidden" }],
        { duration: 180, easing: "ease-out" });
    }
  }
  button.addEventListener("click", event => { event.stopPropagation(); set(!collapsed); });
  // The summary follows the progress while collapsed (the panel keeps updating underneath).
  // Only on a real change: the summary lives inside `target` too, so writing it unconditionally would loop.
  new MutationObserver(() => { const t = collapsed ? summary() : ""; if (text.textContent !== t) text.textContent = t; })
    .observe(target, { subtree: true, childList: true, characterData: true });
  paint();
  return { button, get collapsed() { return collapsed; }, set };
}
