/* Wires the three workspaces (Cleaner / Plugins / Side by side) to the cleaning AI and the plugin host.
 * Owns the workspace layout CSS. index.html only calls setupWorkspaces({...}) once.
 *
 *   view      | cleaning AI          | plugins (e.g. Translation)
 *   ----------+----------------------+---------------------------
 *   main      | runs                 | hidden, stopped
 *   plugins   | PAUSED (server gate) | selected plugin runs
 *   split     | runs                 | selected plugin runs
 *   store     | runs (job continues) | stopped
 *   settings  | runs (job continues) | stopped
 *   tasks     | runs (job continues) | stopped
 * Every non-cleaner screen has "← Cleaner tools" (also Esc on Store/Settings, Alt+1 anywhere). */
import { createWorkspace } from "./workspace.js";
import { createPluginHost } from "./plugin-host.js";
import { createStorePage } from "./store-page.js";
import { createSettingsPage } from "./settings-page.js";
import { createProjectsHome } from "./projects-home.js";
import { createTasksPage } from "./tasks-page.js";

const PAUSE_LEASE_S = 90;       // server auto-resumes if the browser stops renewing
const PAUSE_RENEW_MS = 30_000;

const CSS = `
/* Workspace switcher: flat segmented control, square corners, no glow. */
.ws-switcher { flex: 0 0 auto; display: inline-grid; grid-auto-flow: column; border: 1px solid var(--color-chrome-border); border-radius: 4px; overflow: hidden; }
.ws-switcher button { min-height: 30px; padding: 0 12px; border: 0; border-right: 1px solid var(--color-chrome-border); background: transparent; color: var(--color-chrome-muted);
  font-family: inherit; font-size: 11px; font-weight: 650; line-height: 1; letter-spacing: .02em; white-space: nowrap; cursor: pointer; }
.ws-switcher button:last-child { border-right: 0; }
.ws-switcher button:hover { background: var(--color-surface-hover); color: var(--color-chrome-text); }
.ws-switcher button[aria-selected="true"] { color: var(--color-chrome-text); box-shadow: inset 0 -2px 0 var(--color-accent-line); }   /* active tab: underline, no fill (DESIGN.md 7.3) */
.topbar { gap: 14px; }
.topbar .top-button { white-space: nowrap; flex: 0 0 auto; }
.topbar .project-name { min-width: 0; max-width: 220px; }
/* Settings: discreet icon-only gear at the far right, after a thin rule (not mixed with the theme toggle). */
.topbar .topbar-rule { flex: 0 0 1px; align-self: stretch; margin: 14px 0; background: var(--color-chrome-border); }
.topbar .settings-button { width: 36px; padding: 0; justify-content: center; border-color: transparent; background: transparent; color: var(--color-chrome-muted); }
.topbar .settings-button:hover { border-color: var(--color-chrome-border); color: var(--color-chrome-text); }
.topbar .settings-button .icon { width: 16px; height: 16px; }   /* one icon size (DESIGN.md 7.2) */
.ws-ai { flex: 0 0 auto; display: inline-flex; flex-direction: column; gap: 5px; font: 600 var(--font-size-meta)/1 var(--font-mono); color: var(--color-chrome-muted); white-space: nowrap; }
.ws-ai span { display: inline-flex; align-items: center; gap: 5px; }
.ws-ai span::before { content: ""; width: 7px; height: 7px; border-radius: 1px; background: var(--color-neutral); }
.ws-ai span[data-tone="run"]::before { background: var(--color-success-text); }   /* states: semantic palette */
.ws-ai span[data-tone="busy"]::before { background: var(--color-warning); }
.ws-ai span[data-tone="pause"]::before { background: var(--color-danger); }

/* Store / Settings: full-screen pages; the cleaner and the plugin area are hidden. */
.app.ws-store > .layout, .app.ws-settings > .layout, .app.ws-store > .plugin-area, .app.ws-settings > .plugin-area,
.app.ws-home > .layout, .app.ws-home > .plugin-area, .app.ws-tasks > .layout, .app.ws-tasks > .plugin-area { display: none; }
.app.ws-store, .app.ws-settings, .app.ws-home, .app.ws-tasks { height: 100vh; }
.topbar .top-button[aria-pressed="true"] { background: var(--color-accent-100); color: var(--color-accent-ink); border-color: var(--color-accent-line); }   /* open page: marked, not filled (one solid action per screen) */

/* Plugins only: the cleaner is hidden (its AI is paused). */
.app.ws-plugins > .layout { display: none; }
.app.ws-plugins > .plugin-area { flex: 1; min-height: 0; }

/* Side by side: two equal columns under the top bar, separated by a 1px rule. */
.app.ws-split { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); grid-template-rows: auto minmax(0, 1fr); }
.app.ws-split > .topbar { grid-column: 1 / -1; }
.app.ws-split > .layout { grid-column: 1; min-width: 0; min-height: 0; border-right: 1px solid var(--line); }
.app.ws-split > .plugin-area { grid-column: 2; }
/* Half-width cleaner: settings and editing panels share one column (each scrolls). */
.app.ws-split > .layout:not(.review-reading-mode):not(.review-side-by-side) {
  gap: 0; grid-template-columns: 56px minmax(190px, 230px) minmax(0, 1fr); grid-template-rows: minmax(0, 1fr) minmax(0, 1fr);
  grid-template-areas: "rail left stage" "rail right stage"; }
.app.ws-split > .layout:not(.review-reading-mode):not(.review-side-by-side) > .left-sidebar { grid-area: left; min-height: 0; overflow-y: auto; border-bottom: 1px solid var(--line); }
.app.ws-split > .layout:not(.review-reading-mode):not(.review-side-by-side) > .right-sidebar { grid-area: right; min-height: 0; overflow-y: auto; border-left: 0; }
.app.ws-split > .layout:not(.review-reading-mode):not(.review-side-by-side) > .stage { grid-area: stage; min-width: 0; }
.app.ws-split > .layout .panel-resizer { display: none; }
@media (min-width: 851px) { body:has(> .app.ws-split) .reader-tools { right: calc(50% + 14px); } }   /* the palette lives in <body>, outside .app; narrow: halves stack */
.app.ws-split .topbar .project-name, .app.ws-split .topbar .topbar-divider,
.app.ws-plugins .topbar .project-name, .app.ws-plugins .topbar .topbar-divider { display: none; }
@media (max-width: 1280px) { .topbar .project-name, .topbar .topbar-divider, .topbar .device-pill { display: none; } }

/* Top bar always fits its width (no horizontal scroll, no control cut off). The bands are container queries on the bar
   itself, so the interface zoom (--ui-zoom) counts: at 110% the bar reaches each band sooner. Order and buttons never
   change; secondary labels become icon-only (text stays for screen readers, title kept). Last resort: a second row. */
.topbar { container: topbar / inline-size; flex: 0 0 auto; height: auto; box-sizing: border-box; min-height: 48px; padding-block: 7px;
  flex-wrap: wrap; row-gap: 8px; }
/* With wrapping, line breaks use each item's base size: the elastic items start at 0 and grow into the free space
   (open project and file name share it; the spacer only gets what is left), so they shrink instead of wrapping. */
.topbar .ps-ind { flex: 100 1 0; max-width: max-content; min-width: 72px; }
.topbar .project-name { flex: 100 1 0; }
/* Same band as the short project indicator (project-session.js): no room for both, the open project wins. */
@media (min-width: 1441px) and (max-width: 1680px) {
  .topbar:has(> .ps-ind:not([hidden])) > .project-name, .topbar:has(> .ps-ind:not([hidden])) > .topbar-divider { display: none; }
}
@media (max-width: 1500px) { .topbar { gap: 10px; padding-inline: 18px; } }
@media (max-width: 560px) { .topbar { min-height: 48px; } }
@container topbar (max-width: 1500px) {
  .topbar .brand { min-width: auto; }
  .topbar #storeButton, .topbar #layoutButton { font-size: 0; gap: 0; width: 36px; padding: 0; justify-content: center; }
}
@container topbar (max-width: 1366px) {
  .topbar #openFileTop { font-size: 0; gap: 0; width: 36px; padding: 0; justify-content: center; }
}
@container topbar (max-width: 1280px) {
  .topbar .brand-sub { display: none; }
  .topbar .server-pill { font-size: 0; gap: 0; }
}
@container topbar (max-width: 1024px) {
  .topbar .ws-ai { font-size: 0; gap: 9px; }
  .topbar .ws-switcher button { padding: 0 8px; }
}
@container topbar (max-width: 900px) {
  .topbar .brand-word { display: none; }
}

/* Narrow screens: side by side stacks the two screens vertically (50% / 50% height). */
@media (max-width: 850px) {
  .app.ws-split { grid-template-columns: minmax(0, 1fr); grid-template-rows: auto minmax(0, 1fr) minmax(0, 1fr); height: 100vh; }
  .app.ws-split > .layout { grid-column: 1; grid-row: 2; border-right: 0; border-bottom: 1px solid var(--line); overflow: auto; }
  .app.ws-split > .plugin-area { grid-column: 1; grid-row: 3; }
  .tr-body, .app.ws-split .tr-body { grid-template-columns: minmax(0, 1fr); grid-template-rows: minmax(0, 1fr) 45%; }
  .tr-dock { border-top: 1px solid var(--line); overflow: auto; }
  .app.ws-plugins { height: 100vh; }
}
`;

export function setupWorkspaces({ api, root, insertBefore, settingsButton, storeButton, projectsButton = null, tasksButton = null, projectSession = null,
                                  pendingWork = null,
                                  initialView = null, settings, performanceSelect, cleaner = null,
                                  getBatchId, getPages, getChapterName,
                                  toast, onError, exportBlob, readerTools, onViewChange = () => {} }) {
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);

  // ---- top bar: switcher + live state of the cleaning AI and the open plugin --------------------
  const switcherHost = document.createElement("div");
  switcherHost.style.display = "contents";
  const aiState = document.createElement("div");
  aiState.className = "ws-ai";
  aiState.innerHTML = '<span data-ai="clean" title="Cleaning AI">clean · —</span><span data-ai="plugin" title="Open plugin">plugin · off</span>';
  insertBefore.before(switcherHost, aiState);
  const setAi = (name, text, tone) => {
    const el = aiState.querySelector(`[data-ai="${name}"]`);
    el.textContent = text;
    el.dataset.tone = tone;
  };

  let workspace = null;
  const host = createPluginHost({
    api, container: root, getBatchId, getPages, getChapterName, toast, onError, download: exportBlob,
    openCleaner: () => workspace.setView("main"),
    setView: view => workspace.setView(view),
    openStore: () => workspace.setView("store"),
    settings, cleaner,
    onStatus: ({ plugin, text, tone }) => setAi("plugin", `${plugin.toLowerCase()} · ${text}`, tone),
  });

  // ---- Store + Settings pages (built once, opened on demand; nothing runs while closed) -----------
  const backToCleaner = () => workspace.setView("main");
  const pluginsChanged = () => host.refresh();
  const store = createStorePage({
    root, api, toast, onError, onBack: backToCleaner, onPluginsChanged: pluginsChanged,
    openPlugin: async id => { await workspace.setView("plugins"); host.select(id); },
  });
  const settingsPage = createSettingsPage({
    root, api, settings, performanceSelect, toast, onError, onBack: backToCleaner, onPluginsChanged: pluginsChanged,
    pluginHost: host, getBatchId,
  });
  const home = projectSession ? createProjectsHome({
    root, api, session: projectSession, toast, onError, onBack: backToCleaner, openCleaner: backToCleaner, pending: pendingWork,
  }) : null;
  const tasks = createTasksPage({ root, api, button: tasksButton, pending: pendingWork, getBatchId, toast, onError, onBack: backToCleaner });
  const pageService = (name, page) => ({ name, activeIn: [name], uiOnly: true, start: () => page.open(), stop: () => page.close() });
  // A second click on Store/Settings goes back to the cleaner tools.
  const toggleView = view => workspace.setView(workspace.view === view ? "main" : view);
  settingsButton?.addEventListener("click", () => toggleView("settings"));
  storeButton?.addEventListener("click", () => toggleView("store"));
  projectsButton?.addEventListener("click", () => toggleView("home"));
  tasksButton?.addEventListener("click", () => toggleView("tasks"));

  const pluginService = {
    name: "plugins",
    activeIn: ["plugins", "split"],
    start: () => host.show(),
    async stop() {
      await host.hide();
      setAi("plugin", "plugin · off", "idle");
    },
  };

  // ---- cleaning AI: paused (server-side gate, renewable lease) on the Plugins screen -----------
  let renewTimer = 0;
  const cleaningService = {
    name: "cleaning-ai",
    activeIn: ["main", "split", "store", "settings", "home", "tasks"],
    async start() {
      clearInterval(renewTimer);
      renewTimer = 0;
      await api.resumeCleaning();
      setAi("clean", "clean · on", "run");
    },
    async stop() {
      await readerTools?.flush?.();            // keep the user's repairs before leaving
      await api.pauseCleaning(PAUSE_LEASE_S);  // automatic cleaning waits at its next checkpoint
      setAi("clean", "clean · paused", "pause");
      clearInterval(renewTimer);
      renewTimer = setInterval(() => api.pauseCleaning(PAUSE_LEASE_S).catch(() => {}), PAUSE_RENEW_MS);
    },
  };

  workspace = createWorkspace({
    root, switcherHost, onError, initial: initialView,
    labels: { main: "Cleaner", plugins: "Plugins", split: "Side by side" },
    onChange: ({ view, previous }) => {
      settingsButton?.setAttribute("aria-pressed", String(view === "settings"));
      storeButton?.setAttribute("aria-pressed", String(view === "store"));
      projectsButton?.setAttribute("aria-pressed", String(view === "home"));
      tasksButton?.setAttribute("aria-pressed", String(view === "tasks"));
      onViewChange(view, previous);
      const pages = ["store", "settings", "home", "tasks"];
      if (!previous || pages.includes(view) || pages.includes(previous)) return;
      toast(view === "plugins" ? "Plugins: the cleaning AI is paused."
        : view === "split" ? "Side by side: cleaner and plugin both run." : "Cleaner: plugins are stopped.");
    },
  });
  workspace.register(cleaningService);
  workspace.register(pluginService);
  workspace.register(pageService("store", store));
  workspace.register(pageService("settings", settingsPage));
  if (home) workspace.register(pageService("home", home));
  workspace.register(pageService("tasks", tasks));
  window.addEventListener("pagehide", () => {
    if (!workspace.isRunning("cleaning-ai")) navigator.sendBeacon?.("/api/cleaning/resume");
  });
  workspace.start().then(() => home?.checkRecovery());

  return {
    workspace,
    plugins: host,
    home,
    tasks,
    settingsPage,
    get view() { return workspace.view; },
    chapterChanged() { host.chapterChanged(); },
  };
}
