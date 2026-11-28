/* Layout controls: interface size (zoom of panels/toolbars, not of the page being edited),
 * resizable side panels (drag the edges, double-click to reset) and a small "Layout" menu.
 * Settings persist in localStorage. Independent module: the editor only calls
 *   createLayoutControls({ layout, leftPanel, rightPanel, menuButton, onChange })            */

const KEY = "toonix-layout";
const DEFAULTS = { ui: 100, left: 246, right: 268 };
const LIMITS = { ui: [80, 140], left: [180, 420], right: [200, 460] };

const CSS = `
.layout { grid-template-columns: var(--left-w, 246px) minmax(360px, 1fr) var(--right-w, 268px); }
@media (max-width: 1100px) { .layout { grid-template-columns: var(--left-w, 220px) minmax(330px, 1fr) var(--right-w, 240px); } }
@media (max-width: 850px) { .layout { grid-template-columns: minmax(0, 1fr); } .panel-resizer { display: none; } }
/* Interface size scales panels and toolbars only, so brush/pixel maths on the page stay exact. */
.topbar, .sidebar, .stage-toolbar, .canvas-footer, .batch-review-toolbar, .reader-tools, .batch-panel, .progress-panel, .pa-bar { zoom: var(--ui-zoom, 1); }
/* Full pages (Settings, Store, Tasks, Projects) follow the same interface size: their header and their content. */
.ap-head, .ap-inner { zoom: var(--ui-zoom, 1); }
@media (max-width: 700px) { .ap-head, .ap-inner { zoom: 1; } }   /* phone: a bigger size would push the page past the screen */
.sidebar { position: relative; }
.panel-resizer { position: absolute; top: 0; bottom: 0; width: 8px; z-index: 6; cursor: col-resize; touch-action: none; }
.panel-resizer::after { content: ""; position: absolute; top: 0; bottom: 0; left: 3px; width: 2px; background: transparent; transition: background .15s ease; }
.panel-resizer:hover::after, .panel-resizer.dragging::after { background: var(--color-accent-strong); }
.left-sidebar > .panel-resizer { right: 0; }
.right-sidebar > .panel-resizer { left: 0; }
body.resizing-panels, body.resizing-panels * { cursor: col-resize !important; user-select: none !important; }
.layout-menu { position: fixed; z-index: 60; width: 250px; padding: 12px; border: 1px solid #3a3e35; border-radius: 12px;
  background: #191b17; color: #e8eae3; box-shadow: 0 14px 40px #0007; font-size: 11px; }
.layout-menu[hidden] { display: none; }
.layout-menu h3 { margin: 0 0 8px; color: #a2a69c; font-size: var(--font-size-meta); }
.layout-menu label { display: flex; justify-content: space-between; margin: 10px 0 5px; }
.layout-menu input[type=range] { width: 100%; }
.layout-menu .lm-row { display: flex; gap: 6px; margin-top: 12px; }
.layout-menu button { flex: 1; min-height: 30px; border: 1px solid #3a3e35; border-radius: 8px; background: #20231e; color: #e3e6dc; cursor: pointer; font: inherit; font-weight: 650; }
.layout-menu button:hover { border-color: var(--color-accent-muted); }
.layout-menu p { margin: 10px 0 0; color: #8d9286; font-size: var(--font-size-meta); line-height: 1.4; }
`;

const clamp = (value, [min, max]) => Math.min(max, Math.max(min, Math.round(value)));

function load() {
  try { return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { return { ...DEFAULTS }; }
}

export function createLayoutControls({ layout, leftPanel, rightPanel, menuButton, onChange = () => {} }) {
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);
  const root = document.documentElement;
  let prefs = load();

  function apply(save = true) {
    prefs.ui = clamp(prefs.ui, LIMITS.ui);
    prefs.left = clamp(prefs.left, LIMITS.left);
    prefs.right = clamp(prefs.right, LIMITS.right);
    root.style.setProperty("--ui-zoom", String(prefs.ui / 100));
    // Panel widths are in unscaled pixels; the zoomed panel content needs the scaled width.
    root.style.setProperty("--left-w", `${Math.round(prefs.left * prefs.ui / 100)}px`);
    root.style.setProperty("--right-w", `${Math.round(prefs.right * prefs.ui / 100)}px`);
    if (save) { try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch { /* storage blocked */ } }
    syncMenu();
    onChange({ ...prefs });
  }

  // ---- drag handles on the panel edges ---------------------------------------------------
  function addResizer(panel, side) {
    const handle = document.createElement("div");
    handle.className = "panel-resizer";
    handle.title = "Drag to resize this panel · double-click to reset";
    handle.setAttribute("role", "separator");
    handle.setAttribute("aria-orientation", "vertical");
    panel.append(handle);
    handle.addEventListener("pointerdown", event => {
      if (event.button !== 0) return;
      event.preventDefault();
      handle.setPointerCapture(event.pointerId);
      handle.classList.add("dragging");
      document.body.classList.add("resizing-panels");
      const startX = event.clientX;
      const start = prefs[side];
      const move = moveEvent => {
        const delta = (moveEvent.clientX - startX) / (prefs.ui / 100);
        prefs[side] = start + (side === "left" ? delta : -delta);
        apply(false);
      };
      const up = () => {
        handle.removeEventListener("pointermove", move);
        handle.classList.remove("dragging");
        document.body.classList.remove("resizing-panels");
        apply(true);
      };
      handle.addEventListener("pointermove", move);
      handle.addEventListener("pointerup", up, { once: true });
      handle.addEventListener("pointercancel", up, { once: true });
    });
    handle.addEventListener("dblclick", () => { prefs[side] = DEFAULTS[side]; apply(); });
  }
  addResizer(leftPanel, "left");
  addResizer(rightPanel, "right");

  // ---- Layout menu --------------------------------------------------------------------------
  const menu = document.createElement("div");
  menu.className = "layout-menu";
  menu.hidden = true;
  menu.setAttribute("role", "dialog");
  menu.setAttribute("aria-label", "Layout settings");
  menu.innerHTML = `
    <h3>Layout</h3>
    <label>Interface size <b data-lm="ui-v"></b></label>
    <input data-lm="ui" type="range" min="${LIMITS.ui[0]}" max="${LIMITS.ui[1]}" step="5" aria-label="Interface size">
    <label>Left panel <b data-lm="left-v"></b></label>
    <input data-lm="left" type="range" min="${LIMITS.left[0]}" max="${LIMITS.left[1]}" step="2" aria-label="Left panel width">
    <label>Right panel <b data-lm="right-v"></b></label>
    <input data-lm="right" type="range" min="${LIMITS.right[0]}" max="${LIMITS.right[1]}" step="2" aria-label="Right panel width">
    <div class="lm-row"><button type="button" data-lm="reset">Reset</button><button type="button" data-lm="close">Done</button></div>
    <p>Tip: drag the panel edges directly. Ctrl + / Ctrl − also zoom the whole window.</p>`;
  document.body.append(menu);
  const q = name => menu.querySelector(`[data-lm="${name}"]`);

  function syncMenu() {
    for (const name of ["ui", "left", "right"]) {
      q(name).value = String(prefs[name]);
      q(`${name}-v`).textContent = name === "ui" ? `${prefs.ui}%` : `${prefs[name]} px`;
    }
  }
  for (const name of ["ui", "left", "right"]) {
    q(name).addEventListener("input", event => { prefs[name] = Number(event.target.value); apply(); });
  }
  q("reset").addEventListener("click", () => { prefs = { ...DEFAULTS }; apply(); });
  q("close").addEventListener("click", () => { menu.hidden = true; });

  function toggleMenu() {
    menu.hidden = !menu.hidden;
    if (menu.hidden) return;
    const rect = menuButton.getBoundingClientRect();
    menu.style.top = `${rect.bottom + 8}px`;
    menu.style.left = `${Math.max(8, Math.min(window.innerWidth - 258, rect.right - 250))}px`;
  }
  menuButton.addEventListener("click", toggleMenu);
  document.addEventListener("pointerdown", event => {
    if (!menu.hidden && !menu.contains(event.target) && !menuButton.contains(event.target)) menu.hidden = true;
  });
  document.addEventListener("keydown", event => { if (event.key === "Escape") menu.hidden = true; });

  apply(false);
  return { get prefs() { return { ...prefs }; }, reset() { prefs = { ...DEFAULTS }; apply(); } };
}
