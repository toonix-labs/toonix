/* G2: the app's own tooltip on every button (name, key, what it does). One element, events delegated on document.
 * Text comes from the tool registry (tool-registry.js, `target`) or else from the button's title / aria-label, so the
 * same words as before, in PT through t(). Nothing here changes a click, a focus or a shortcut:
 *   - mouse: shows after DELAY ms (at once when moving between buttons); keyboard focus: at once; touch: never
 *   - the native title is set aside only while the mouse is on the button (no double tooltip), then put back
 *   - Esc, a click, scrolling or leaving the button hide it; Esc still reaches the editor (never stopped)
 *   createTooltips({ tools })   once, at startup */
import { t } from "./i18n.js";

const DELAY = 500;
const TARGETS = 'button, summary, [role="button"], [role="tab"], [role="switch"]';
// "Paint areas to remove (B)", "Previous region ( [ )": a short shortcut at the end becomes the key chip
const TRAILING_KEY = /\s*\(\s*((?:Ctrl|Alt|Shift|Del|Esc|[A-Z0-9\[\]←→])[^()]{0,16}?)\s*\)$/;

const CSS = `
.tt { position: fixed; z-index: 2147483000; max-width: 280px; padding: 6px 8px; border: 1px solid var(--line);
  border-radius: var(--radius-sm, 6px); background: var(--panel); color: var(--ink); box-shadow: var(--shadow-float);
  font: 500 var(--font-size-label, 12px)/1.4 var(--font-sans, inherit); pointer-events: none; white-space: pre-line; }
.tt[hidden] { display: none; }
.tt-head { display: flex; align-items: center; gap: 8px; font-weight: 700; }
.tt-head:empty { display: none; }
.tt-key { margin-left: auto; padding: 0 4px; border: 1px solid var(--line); border-radius: var(--radius-xs, 4px); color: var(--muted);
  font-weight: 600; font-variant-numeric: tabular-nums; white-space: nowrap; }
.tt-text { color: var(--muted); }
.tt-head:not(:empty) + .tt-text { margin-top: 2px; }
.tt-text:empty { display: none; }
`;

export function createTooltips({ tools = [] } = {}) {
  if (!document.getElementById("tt-style")) {
    const style = document.createElement("style");
    style.id = "tt-style";
    style.textContent = CSS;
    document.head.append(style);
  }
  const tip = document.createElement("div");
  tip.className = "tt";
  tip.id = "app-tooltip";
  tip.setAttribute("role", "tooltip");
  tip.hidden = true;
  tip.innerHTML = '<div class="tt-head"></div><div class="tt-text"></div>';
  document.body.append(tip);
  const byTarget = tools.filter(tool => tool.target);
  let current = null, timer = 0, lastHidden = 0, stashed = null;

  function content(el) {
    const tool = byTarget.find(entry => { try { return el.matches(entry.target); } catch { return false; } });
    if (tool) {
      const use = tool.uses.find(u => u.text) || tool.uses[0];
      let text = use.text ? t(use.text) : "";
      const key = tool.uses.find(u => u.key)?.key || "";
      if (key) text = text.replace(TRAILING_KEY, "");   // the key is in its chip
      return { name: t(tool.name), key: key && t(key), text: text === t(tool.name) ? "" : text };
    }
    const label = el.getAttribute("aria-label") || "";
    let text = stashed?.el === el ? stashed.title : el.getAttribute("title") || "";
    const visible = el.textContent.replace(/\s+/g, " ").trim();
    let key = "";
    const m = text.match(TRAILING_KEY);
    if (m) { key = m[1]; text = text.slice(0, m.index); }
    const name = visible ? "" : label;              // icon-only button: its accessible name heads the tooltip
    if (text === name || text === visible) text = "";
    if (!name && !text) return null;                // a plain labelled button says nothing more
    return { name, key, text };
  }

  function place(el) {
    const r = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight, gap = 6;
    if (el.closest(".tool-rail") && r.right + gap + w < innerWidth) {   // vertical rail: beside it, never over the next tool
      tip.style.top = `${Math.round(Math.min(Math.max(4, r.top + r.height / 2 - h / 2), innerHeight - h - 4))}px`;
      tip.style.left = `${Math.round(r.right + gap)}px`;
      return;
    }
    let top = r.bottom + gap;
    if (top + h > innerHeight - 4) top = Math.max(4, r.top - gap - h);   // no room below: above
    const left = Math.min(Math.max(4, r.left + r.width / 2 - w / 2), innerWidth - w - 4);
    tip.style.top = `${Math.round(top)}px`;
    tip.style.left = `${Math.round(left)}px`;
  }

  function show(el) {
    const data = el.isConnected && content(el);
    if (!data) return hide();
    const [head, body] = tip.children;
    head.replaceChildren();
    if (data.name) head.append(data.name);
    if (data.key) { const k = document.createElement("span"); k.className = "tt-key"; k.textContent = data.key; head.append(k); }
    body.textContent = data.text;                   // always as text, never HTML (plugin titles included)
    (el.closest("dialog[open]") || document.body).append(tip);   // a modal dialog is on the top layer
    tip.hidden = false;
    place(el);
    current = el;
  }

  function restoreTitle() {
    if (stashed && !stashed.el.hasAttribute("title")) stashed.el.setAttribute("title", stashed.title);   // code may have set a new one
    stashed = null;
  }

  function hide() {
    clearTimeout(timer);
    if (current) lastHidden = performance.now();
    current = null;
    tip.hidden = true;
  }

  document.addEventListener("pointerover", event => {
    if (event.pointerType !== "mouse" && event.pointerType !== "pen") return;
    const el = event.target.closest?.(TARGETS);
    if (!el || el === current || el.disabled || tip.contains(el)) return;
    hide(); restoreTitle();
    if (el.hasAttribute("title")) { stashed = { el, title: el.getAttribute("title") }; el.removeAttribute("title"); }
    timer = setTimeout(() => show(el), performance.now() - lastHidden < 300 ? 0 : DELAY);
  });
  document.addEventListener("pointerout", event => {
    const el = event.target.closest?.(TARGETS);
    if (!el || (event.relatedTarget && el.contains(event.relatedTarget))) return;
    if (stashed?.el === el) { hide(); restoreTitle(); }
    else if (el === current) hide();
  });
  document.addEventListener("focusin", event => {
    const el = event.target.closest?.(TARGETS);
    if (el && el.matches(":focus-visible")) { clearTimeout(timer); show(el); }
  });
  document.addEventListener("focusout", event => { if (event.target === current) hide(); });
  document.addEventListener("pointerdown", hide, true);   // title comes back when the mouse leaves (none after a click)
  document.addEventListener("keydown", event => { if (event.key === "Escape") hide(); }, true);   // not stopped: Esc goes on
  addEventListener("scroll", hide, true);
  addEventListener("resize", hide);
  addEventListener("blur", () => { hide(); restoreTitle(); });
  return { hide, element: tip };
}
