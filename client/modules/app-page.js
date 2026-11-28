/* Full-screen app pages (Store, Settings) with the same header everywhere:
 *   [← Cleaner tools]  TITLE  ·  subtitle                                   [extra actions]
 * Esc or the back button returns to the cleaner's main tools. */

const CSS = `
.app-page { display: none; grid-template-rows: 48px minmax(0, 1fr); min-width: 0; min-height: 0; background: var(--paper); }
.app-page.open { display: grid; flex: 1; }
.ap-head { display: flex; align-items: stretch; gap: 0; border-bottom: 1px solid var(--line); background: var(--panel); }
.ap-head .ap-back { display: inline-flex; align-items: center; gap: 6px; padding: 0 16px; border: 0; border-right: 1px solid var(--line); background: transparent; color: var(--ink);
  font-family: inherit; font-size: 13px; font-weight: 700; line-height: 1; cursor: pointer; }
.ap-head .ap-back:hover { background: var(--color-surface-hover); box-shadow: inset 0 -2px 0 var(--color-accent-line); }
.ap-head h2 { margin: 0; padding: 0 16px; display: flex; align-items: center; font-family: var(--font-display); font-size: var(--font-size-title); font-weight: 600; line-height: 1.2; }   /* type-title (DESIGN.md 3.2) */
.ap-head .ap-sub { display: flex; align-items: center; color: var(--muted); font-size: 12px; }
.ap-head .ap-actions { margin-left: auto; display: flex; align-items: center; gap: 8px; padding: 0 12px; }
.ap-body { overflow-y: auto; min-height: 0; }
.ap-inner { width: min(100% - 32px, 980px); margin: 0 auto; padding: 20px 0 40px; }
/* G1b: fewer boxes: sections are separated by space and a 1 px line, not framed panels. */
.ap-section { margin-bottom: 24px; }
.ap-section > h3 { margin: 0; padding: 0 0 8px; border-bottom: 1px solid var(--line); font-family: var(--font-display); font-size: var(--font-size-section);
  font-weight: 600; line-height: 1.3; color: var(--ink); }   /* type-section (DESIGN.md 3.2) */
/* Readable sizes on the full pages (they have room): 14 px labels, 13 px descriptions and controls. */
.ap-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 24px; align-items: center; padding: 14px 0;
  border-bottom: 1px solid var(--line); font-size: 14px; }
.ap-row:last-child { border-bottom: 0; }
.ap-row b { display: block; font-size: 14px; } .ap-row small { display: block; margin-top: 4px; color: var(--muted); font-size: 13px; line-height: 1.5; }
.app-page button.ap-btn, .app-page select.ap-select { min-height: 34px; padding: 0 14px; border: 1px solid var(--line); border-radius: 4px;
  background: transparent; color: var(--ink); font-family: inherit; font-size: 13px; font-weight: 650; line-height: 1; cursor: pointer; white-space: nowrap; transition: background-color .14s ease-out, border-color .14s ease-out, color .14s ease-out; }
.app-page select.ap-select { background: var(--panel); }
.app-page button.ap-btn:hover:not(:disabled) { border-color: var(--muted); background: var(--color-surface-hover); }
.app-page button.ap-btn.primary { background: var(--color-accent); border-color: var(--color-accent); color: var(--color-accent-on); }
.app-page button.ap-btn.primary:hover:not(:disabled) { background: var(--color-accent-hover); border-color: var(--color-accent-hover); }
/* One solid action per screen (DESIGN.md 7.1): inside a page's sections (rows of settings, tasks) the main action of each
   row is marked, not filled, as "Open" in the gallery (D6). Page-level actions outside sections stay solid. */
.app-page .ap-section button.ap-btn.primary { background: var(--color-accent-100); border-color: transparent; color: var(--color-accent-ink); }
.app-page .ap-section button.ap-btn.primary:hover:not(:disabled) { background: var(--color-accent-100); border-color: var(--color-accent-line); }
.app-page button.ap-btn:disabled { opacity: .45; cursor: not-allowed; }
/* G1b: the on/off control is drawn as a checkbox (it is one: same input, same events); 24 px target, 16 px box. */
.ap-toggle { position: relative; width: 24px; height: 24px; flex: 0 0 auto; }
.ap-toggle input { position: absolute; inset: 0; opacity: 0; margin: 0; cursor: pointer; }
.ap-toggle span { position: absolute; inset: 4px; box-sizing: border-box; border: 1.5px solid var(--color-control-off); border-radius: 3px; background: var(--panel); pointer-events: none; transition: background-color .14s ease-out, border-color .14s ease-out; }
.ap-toggle span::after { content: ""; position: absolute; left: 4.5px; top: 1px; width: 4px; height: 8px; border: solid var(--color-accent-on); border-width: 0 2px 2px 0; transform: rotate(45deg) scale(0); transition: transform .12s ease-out; }
.ap-toggle input:checked + span { background: var(--color-accent); border-color: var(--color-accent); }
.ap-toggle input:checked + span::after { transform: rotate(45deg) scale(1); }
.ap-toggle input:focus-visible + span { outline: 2px solid var(--color-focus-ring); outline-offset: 2px; }
.ap-perms { display: flex; flex-wrap: wrap; gap: 4px 12px; margin-top: 8px; }
.ap-perm { display: inline-flex; align-items: center; gap: 5px; font-size: 13px; cursor: pointer; }
.ap-perm input { margin: 0; accent-color: var(--color-accent-control); }
.ap-perm.off { opacity: .45; cursor: not-allowed; text-decoration: line-through; }
.ap-access { align-items: start; }
.ap-mono { font: 600 12px/1.4 var(--font-mono); }
.ap-note { color: var(--muted); font-size: 13px; line-height: 1.5; }
.ap-split { display: grid; grid-template-columns: 190px minmax(0, 1fr); gap: 20px; align-items: start; }
.ap-nav { position: sticky; top: 12px; display: flex; flex-direction: column; gap: 2px; }
.ap-nav button { padding: 10px 16px; border: 0; border-radius: 4px; background: transparent; color: var(--muted);
  font-family: inherit; font-size: 14px; font-weight: 650; line-height: 1.3; text-align: left; cursor: pointer; transition: background-color .14s ease-out, border-color .14s ease-out, color .14s ease-out; }
.ap-nav button:hover { background: var(--color-surface-hover); color: var(--ink); }
.ap-nav button[aria-current="true"] { color: var(--ink); box-shadow: inset 2px 0 0 var(--color-accent-line); }   /* current category: 2 px line, no fill (DESIGN.md 7.3) */
.ap-swatches { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
.ap-swatch { display: inline-flex; align-items: center; gap: 7px; min-height: 32px; padding: 0 12px 0 8px; border: 1px solid var(--line);
  border-radius: 4px; background: transparent; color: var(--ink); font-family: inherit; font-size: 13px; font-weight: 650; cursor: pointer; }
.ap-swatch span { width: 16px; height: 16px; border-radius: 50%; background: var(--color-accent); box-shadow: inset 0 0 0 1px rgba(0, 0, 0, .18); }
.ap-swatch:hover { border-color: var(--color-accent-line); background: var(--color-surface-hover); }
.ap-swatch[aria-pressed="true"] { border-color: var(--color-accent-line); box-shadow: inset 0 0 0 1px var(--color-accent-line); }
.ap-swatch[aria-pressed="true"]::after { content: "✓"; font-weight: 900; color: var(--color-accent-ink); }
/* Settings: the categories are a rail on the left edge of the page and the content sits beside it, aligned to the
   left (not a column centred in the middle of a wide screen). The rail background spans the whole height. */
.app-page[data-page="settings"] .ap-inner { display: grid; width: auto; margin: 0; padding: 0; min-height: 100%; }   /* grid: the rail stretches to the bottom */
.app-page[data-page="settings"] .ap-split { grid-template-columns: 240px minmax(0, 1080px); gap: 40px; min-height: 100%;
  background: linear-gradient(to right, var(--panel) 239px, var(--line) 239px 240px, transparent 240px); }
.app-page[data-page="settings"] .ap-nav { top: 0; padding: 20px 12px; }
.app-page[data-page="settings"] .ap-split > :not(.ap-nav) { padding: 24px 32px 48px 0; }
@media (max-width: 700px) {
  .app-page[data-page="settings"] .ap-split { grid-template-columns: minmax(0, 1fr); gap: 0; background: none; }
  .app-page[data-page="settings"] .ap-nav { padding: 8px 12px; border-bottom: 1px solid var(--line); background: var(--panel); }
  .app-page[data-page="settings"] .ap-split > :not(.ap-nav) { padding: 16px; }
  .ap-split { grid-template-columns: minmax(0, 1fr); gap: 12px; }
  .ap-nav { position: static; flex-direction: row; overflow-x: auto; }
  .ap-nav button { flex: 0 0 auto; border-bottom: 0; border-right: 1px solid var(--line); white-space: nowrap; }
  .ap-nav button[aria-current="true"] { box-shadow: inset 0 -2px 0 var(--color-accent-line); }
  /* phone: text above, control below, so descriptions do not break word by word next to a wide control (D7) */
  .ap-row { grid-template-columns: minmax(0, 1fr); gap: 10px; }
  .ap-swatches { justify-content: flex-start; }
}
`;
let styled = false;

export function createAppPage({ root, id, title, subtitle = "", onBack }) {
  if (!styled) {
    const style = document.createElement("style");
    style.textContent = CSS;
    document.head.append(style);
    styled = true;
  }
  const page = document.createElement("section");
  page.className = "app-page";
  page.dataset.page = id;
  page.setAttribute("aria-label", title);
  page.innerHTML = `
    <header class="ap-head">
      <button type="button" class="ap-back" title="Back to the cleaner tools (Esc · Alt+1)"><svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5m0 0 6-6m-6 6 6 6"/></svg><span>Cleaner tools</span></button>
      <h2>${title}</h2><span class="ap-sub"></span><div class="ap-actions"></div>
    </header>
    <div class="ap-body"><div class="ap-inner"></div></div>`;
  root.append(page);
  page.querySelector(".ap-sub").textContent = subtitle;
  page.querySelector(".ap-back").addEventListener("click", onBack);
  page.addEventListener("keydown", event => {
    if (event.key === "Escape" && !(event.target instanceof HTMLSelectElement)) { event.preventDefault(); onBack(); }
  });
  return {
    element: page,
    body: page.querySelector(".ap-inner"),
    actions: page.querySelector(".ap-actions"),
    setSubtitle: text => { page.querySelector(".ap-sub").textContent = text; },
    open() { page.classList.add("open"); page.querySelector(".ap-back").focus({ preventScroll: true }); },
    close() { page.classList.remove("open"); },
  };
}

export function toggleHtml(attrs) {
  return `<label class="ap-toggle"><input type="checkbox" ${attrs}><span></span></label>`;
}
