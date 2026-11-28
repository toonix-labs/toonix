/* Plugin host: loads plugins (built-in and user-installed) into the Plugins area of the cleaner.
 *
 * Contract for a plugin (folder with plugin.json + an ES module):
 *   export function activate(ctx) { ...; return { show(), hide(), chapterChanged(), dispose() } }
 *   - activate() runs once, the first time the plugin's tab is opened (lazy: costs nothing before)
 *   - show()/hide() are the lifecycle: heavy work (AI, timers, polling) only between them
 *   - every hook is optional and may be async; errors are contained to the plugin's own tab
 *
 * ctx (the only API a plugin gets):
 *   ctx.id, ctx.manifest, ctx.root (the plugin's element), ctx.baseUrl (for its own files)
 *   ctx.api                                  Toonix API client (toonix-api.js)
 *   ctx.chapter.id() / .pages() / .name()    current cleaned chapter (null/[] when none)
 *   ctx.chapter.pageUrl(n, {original})       URL of a page image
 *   ctx.ui.toast(msg) / .error(err, title) / .download(blob, name) / .status(text, tone)
 *   ctx.ui.sizeSlider(options)               shared page-size slider component
 *   ctx.storage.get(key, fallback) / .set(key, value)   per-plugin localStorage
 *   ctx.app.openCleaner() / .setView(view)    navigation (back to the cleaner tools)
 */
import { createSizeSlider } from "./size-controls.js";
import { confirmDialog } from "./dialog.js";

const CSS = `
.plugin-area { display: none; grid-template-rows: 34px minmax(0, 1fr); min-width: 0; min-height: 0; background: var(--paper); }
.app.ws-plugins .plugin-area, .app.ws-split .plugin-area { display: grid; }
.pa-bar { display: flex; align-items: stretch; min-width: 0; border-bottom: 1px solid var(--color-chrome-border); background: var(--color-chrome-bg); color: var(--color-chrome-muted); font-size: 11px; }   /* follows the theme (D9) */
.pa-bar button { border: 0; border-right: 1px solid var(--color-chrome-border); background: transparent; color: inherit; font: inherit; font-weight: 650;
  padding: 0 12px; cursor: pointer; white-space: nowrap; transition: background-color .14s ease-out, border-color .14s ease-out, color .14s ease-out; }
.pa-bar button:hover { background: var(--color-surface-hover); color: var(--color-chrome-text); }
.pa-back { display: inline-flex; align-items: center; gap: 6px; color: var(--color-chrome-text) !important; }
.pa-tabs { display: flex; min-width: 0; overflow-x: auto; scrollbar-width: none; }
.pa-tabs button[aria-selected="true"] { color: var(--color-chrome-text); box-shadow: inset 0 -2px 0 var(--color-accent-line); }   /* tab: underline, no fill (DESIGN.md 7.3) */
.pa-tabs button .pa-icon { display: inline-block; width: 16px; margin-right: 5px; text-align: center; }
.pa-tabs button .pa-state { margin-left: 7px; font: 600 var(--font-size-meta)/1 var(--font-mono); opacity: .7; }
.pa-spacer { flex: 1; }
.pa-manage { border-left: 1px solid var(--color-chrome-border) !important; }
.pa-body { position: relative; min-height: 0; min-width: 0; }
.pa-root { position: absolute; inset: 0; overflow: auto; }
.pa-root[hidden] { display: none; }
.pa-empty, .pa-error { padding: 24px; color: var(--muted); font-size: 12px; line-height: 1.6; }
.pa-error { color: var(--color-danger); white-space: pre-wrap; font-family: var(--font-mono); font-size: var(--font-size-meta); }
/* Manage plugins dialog */
.pm-dialog { position: fixed; z-index: 80; inset: 0; display: grid; place-items: center; background: #0008; }
.pm-dialog[hidden] { display: none; }
.pm-card { width: min(94vw, 620px); max-height: 86vh; display: grid; grid-template-rows: auto minmax(0, 1fr) auto; border: 1px solid var(--line);
  border-radius: 8px; background: var(--panel); color: var(--ink); font-size: 12px; box-shadow: var(--shadow-float); }   /* level 2 (DESIGN.md 6) */
.pm-card header, .pm-card footer { display: flex; align-items: center; gap: 8px; padding: 12px 14px; border-bottom: 1px solid var(--line); }
.pm-card footer { border-top: 1px solid var(--line); border-bottom: 0; flex-wrap: wrap; }
.pm-card h3 { margin: 0; font-family: var(--font-display); font-size: var(--font-size-section); font-weight: 600; }
.pm-list { overflow-y: auto; }
.pm-row { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; gap: 10px; align-items: center; padding: 10px 14px; border-bottom: 1px solid var(--line); }
.pm-row b { font-size: 12px; } .pm-row small { display: block; color: var(--muted); margin-top: 3px; font-size: var(--font-size-meta); line-height: 1.4; }
.pm-row code { color: var(--muted); font-size: var(--font-size-meta); }
.pm-card button { min-height: 28px; padding: 0 10px; border: 1px solid var(--line); border-radius: 4px; background: transparent; color: var(--ink); font: inherit; font-weight: 650; cursor: pointer; transition: background-color .14s ease-out, border-color .14s ease-out, color .14s ease-out; }
.pm-card button.primary { background: var(--color-accent); border-color: var(--color-accent); color: var(--color-accent-on); }
.pm-card button:hover:not(.primary) { border-color: var(--muted); background: var(--color-surface-hover); }
.pm-card button.primary:hover { background: var(--color-accent-hover); }
.pm-card label { display: inline-flex; align-items: center; gap: 6px; cursor: pointer; }
.pm-note { color: var(--muted); line-height: 1.5; flex-basis: 100%; }
.pa-root.pa-install { margin: 0 6px 0 0; min-height: 30px; padding: 0 12px; border: 1px solid var(--line); border-radius: 4px; background: transparent;
  color: inherit; font: inherit; font-weight: 650; cursor: pointer; }
.pa-install[data-pa-install] { background: var(--color-accent); color: var(--color-accent-on); border-color: var(--color-accent); }
.pa-settings-root { position: relative; inset: auto; min-height: 120px; max-height: 520px; overflow: auto; }
`;

// Which API methods each permission unlocks. Everything else (settings, plugins, store, models,
// cleaning control…) is never handed to a plugin.
const API_BY_PERMISSION = {
  "chapter:read": ["batchPage", "batchPageUrl", "textBase", "batchBlob", "chapterLayout"],
  "pages:write": ["typesetPage", "removeTypeset", "paintBatchPage", "restoreBatchPage", "reconstructBatchPage",
                  "undoBatchPage", "redoBatchPage", "cleanRegions", "skipPage", "deletePage",
                  "typesetDoc", "saveTypesetDoc", "fontList", "uploadFont", "deleteFont"],
  "ocr": ["pageOcr", "ocrBox", "translateTexts", "translationLanguages", "translationEngines", "installTranslationModel",
          "regions", "regionSummary", "addRegion", "updateRegion", "deleteRegion", "ocrRegions", "translateRegions",
          "translationEstimate", "cancelTranslation", "acceptProposal", "rejectProposal", "restoreHistory",
          "chapterState", "saveChapterState", "translationRouter", "saveTranslationRouter", "ocrAssist", "ocrProposal"],
  "ai:detect": ["textAreas", "scanPage", "scanChapter"],
};

export class PluginPermissionError extends Error {
  constructor(plugin, permission) {
    super(`${plugin} does not have the "${permission}" permission (Settings → Plugins).`);
    this.name = "PluginPermissionError";
  }
}

// Alternative permission names accepted in plugin.json (same table as toonix/api/plugins.py).
const PERMISSION_ALIASES = { "canvas:read": "chapter:read", "limpador:access": "cleaner:read", "cleaner:access": "cleaner:read" };
const ALL_PERMISSIONS = ["chapter:read", "pages:write", "ocr", "ai:detect", "cleaner:read", "app:navigate", "storage"];
const isOfficial = manifest => manifest.builtin || manifest.source === "builtin" || manifest.source === "store";

/** Permissions the host hands to a plugin. The server decides (`granted`); this only fills gaps:
 *  - an older server that sends no `granted`/`permissions`: official plugins get what they declare
 *    (everything if they declare nothing), other plugins get nothing;
 *  - official plugins always keep "storage" when they declare it (it is their own data only). */
export function effectiveGrants(manifest) {
  const normalize = list => [...new Set((list || []).map(p => PERMISSION_ALIASES[p] || p))];
  const declared = Array.isArray(manifest.permissions) ? normalize(manifest.permissions) : null;
  let granted = Array.isArray(manifest.granted) ? normalize(manifest.granted)
    : isOfficial(manifest) ? (declared || ALL_PERMISSIONS) : [];
  const declaresStorage = !declared || declared.includes("storage");
  if (isOfficial(manifest) && declaresStorage && !granted.includes("storage")) granted = [...granted, "storage"];
  return granted;
}

/** API client restricted to the granted permissions. */
function scopedApi(api, granted, name) {
  const allowed = new Map();
  for (const [permission, methods] of Object.entries(API_BY_PERMISSION)) {
    for (const method of methods) if (!allowed.has(method) || granted.includes(permission)) allowed.set(method, permission);
  }
  const out = {};
  for (const [method, permission] of allowed) {
    out[method] = granted.includes(permission) && typeof api[method] === "function"
      ? api[method].bind(api)
      : () => { throw new PluginPermissionError(name, permission); };
  }
  return Object.freeze(out);
}

export function createPluginHost({ api, container, getBatchId, getPages, getChapterName, toast, onError, download,
                                   openCleaner, setView, openStore = () => setView("store"), settings = null,
                                   cleaner = null, onStatus = () => {} }) {
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);

  const area = document.createElement("section");
  area.className = "plugin-area";
  area.setAttribute("aria-label", "Plugins");
  area.innerHTML = `
    <nav class="pa-bar" aria-label="Plugins">
      <button type="button" class="pa-back" data-pa="back" title="Back to the cleaner tools (Alt+1)"><svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5m0 0 6-6m-6 6 6 6"/></svg><span>Cleaner tools</span></button>
      <div class="pa-tabs" role="tablist" data-pa="tabs"></div>
      <span class="pa-spacer"></span>
      <button type="button" class="pa-manage" data-pa="store" title="Official plugins">Store</button>
      <button type="button" class="pa-manage" data-pa="manage" title="Enable, disable or remove installed plugins">Manage plugins</button>
    </nav>
    <div class="pa-body" data-pa="body"></div>`;
  container.append(area);
  const $ = name => area.querySelector(`[data-pa="${name}"]`);

  const plugins = new Map();     // id -> {manifest, root, tab, instance, loading, error, shown}
  let activeId = null;
  let visible = false;
  let lifecycle = Promise.resolve();
  const queue = fn => (lifecycle = lifecycle.then(fn, fn));

  // ---- loading ------------------------------------------------------------------------------------
  function contextFor(entry) {
    const { manifest } = entry;
    const prefix = `toonix-plugin:${manifest.id}:`;
    const granted = effectiveGrants(manifest);
    const has = permission => granted.includes(permission);
    const deny = permission => () => { throw new PluginPermissionError(manifest.name, permission); };
    const chapterRead = has("chapter:read");
    const subscriptions = new Set();
    entry.cleanup = () => { subscriptions.forEach(off => off()); subscriptions.clear(); cleaner?.highlight(null); };
    return {
      id: manifest.id,
      manifest,
      scope: manifest.scope || "app",                 // "app" (Plugins area) | "settings" (Settings tab only)
      permissions: Object.freeze([...granted]),
      can: has,
      root: entry.root,
      baseUrl: new URL(manifest.base_url, location.href).href,
      api: scopedApi(api, granted, manifest.name),
      chapter: {
        id: () => (chapterRead ? getBatchId() : null),
        pages: () => (chapterRead ? getPages() || [] : []),
        name: () => (chapterRead ? getChapterName() : ""),
        pageUrl: chapterRead ? (n, { original = false } = {}) => api.batchPageUrl(getBatchId(), n, { original }) : deny("chapter:read"),
      },
      /** Integration with the cleaner page (permission "cleaner:read"). */
      cleaner: has("cleaner:read") && cleaner ? {
        currentPage: () => cleaner.currentPage(),
        onPageChange(fn) { const off = cleaner.onPageChange(fn); subscriptions.add(off); return () => { off(); subscriptions.delete(off); }; },
        highlight: (page, box) => cleaner.highlight(page, box),
        reveal: (page, box) => cleaner.reveal(page, box),
        pageEdited: page => cleaner.pageEdited?.(page),
        chapterUpdated: batch => cleaner.chapterUpdated?.(batch),
        /** Side by side: follow the same place in both panes (see cleaner-bridge.js). */
        onViewChange(fn) {
          if (!cleaner.onViewChange) return () => {};
          const off = cleaner.onViewChange(fn); subscriptions.add(off); return () => { off(); subscriptions.delete(off); };
        },
        showPage: (page, at) => cleaner.showPage?.(page, at) ?? false,
        visible: () => Boolean(cleaner.visible?.()),
        /** The cleaner saved an edit of these pages ({ batchId, pages }): refresh their images. */
        onImageEdited(fn) {
          if (!cleaner.onImageEdited) return () => {};
          const off = cleaner.onImageEdited(fn); subscriptions.add(off); return () => { off(); subscriptions.delete(off); };
        },
      } : null,
      ui: {
        toast,
        error: (error, title) => onError(error, title || `${entry.manifest.name} plugin`),
        download,
        status: (text, tone = "idle") => {
          entry.state = text;
          const state = entry.tab.querySelector(".pa-state");
          state.textContent = text || "";
          onStatus({ plugin: entry.manifest.name, text, tone });
        },
        sizeSlider: options => createSizeSlider({ ...options, key: `${prefix}${options.key || "size"}` }),
      },
      storage: has("storage") ? {
        get(key, fallback = null) { try { const v = localStorage.getItem(prefix + key); return v === null ? fallback : JSON.parse(v); } catch { return fallback; } },
        set(key, value) { try { localStorage.setItem(prefix + key, JSON.stringify(value)); } catch { /* quota */ } },
      } : { get: (key, fallback = null) => fallback, set: deny("storage") },
      // "Back to the cleaner" is always allowed; switching to other screens needs app:navigate.
      app: { openCleaner, setView: has("app:navigate") ? setView : deny("app:navigate") },
      /** Read-only app settings (e.g. "balloonPrefetch"). */
      settings: settings ? { get: key => settings.get(key), onChange: fn => settings.onChange?.(fn) } : { get: () => undefined, onChange: () => {} },
    };
  }

  async function instantiate(entry) {
    if (entry.instance || entry.error) return entry.instance;
    if (!entry.loading) {
      entry.loading = (async () => {
        entry.root.innerHTML = '<div class="pa-empty">Loading plugin…</div>';
        const module = await import(`${entry.manifest.entry_url}?v=${encodeURIComponent(entry.manifest.version)}-${entry.stamp}`);
        if (typeof module.activate !== "function") throw new Error("The plugin does not export activate(ctx).");
        entry.root.replaceChildren();
        return (await module.activate(contextFor(entry))) || {};
      })().then(instance => { entry.instance = instance; return instance; }, error => {
        entry.error = error;
        entry.root.innerHTML = `<div class="pa-error">Plugin "${entry.manifest.name}" failed to load:\n${String(error?.stack || error)}</div>`;
        onError(error, `Plugin ${entry.manifest.name} failed to load`);
        return null;
      });
    }
    return entry.loading;
  }

  async function call(entry, hook) {
    const fn = entry.instance?.[hook];
    if (typeof fn !== "function") return;
    try { await fn.call(entry.instance); }
    catch (error) { onError(error, `${entry.manifest.name}: ${hook} failed`); }
  }

  // ---- lifecycle: only the selected plugin of a visible area runs -----------------------------------
  async function showActive() {
    const entry = plugins.get(activeId);
    if (!entry || !visible) return;
    entry.root.hidden = false;
    await instantiate(entry);
    if (!entry.shown && entry.instance && visible && activeId === entry.manifest.id) {
      entry.shown = true;
      await call(entry, "show");
    }
  }

  async function hideEntry(entry) {
    if (!entry) return;
    if (entry.shown) { entry.shown = false; await call(entry, "hide"); }
    entry.root.hidden = true;
    cleaner?.highlight(null);
  }

  function select(id) {
    return queue(async () => {
      if (!plugins.has(id) || id === activeId) return;
      await hideEntry(plugins.get(activeId));       // stop the old one before the new one starts
      activeId = id;
      try { localStorage.setItem("toonix-plugin-active", id); } catch { /* ignore */ }
      renderTabs();
      await showActive();
    });
  }

  function renderTabs() {
    $("tabs").replaceChildren(...[...plugins.values()].map(entry => {
      entry.tab.setAttribute("aria-selected", String(entry.manifest.id === activeId));
      return entry.tab;
    }));
    if (!plugins.size) {
      $("body").innerHTML = `<div class="pa-empty">No plugins installed yet.<br><br>
        <button type="button" class="pa-install" data-pa-install="translation">Install Translation (official)</button>
        <button type="button" class="pa-install" data-pa-open-store>Open the Store</button></div>`;
    }
  }

  async function refresh() {
    let list = [];
    try { list = (await api.plugins()).plugins; } catch (error) { onError(error, "Plugins could not be listed"); }
    // Sideloaded plugins load only with Settings → "Allow sideloaded plugins".
    const usable = list.filter(p => p.enabled && !p.error && p.allowed !== false);
    const wanted = usable.filter(p => (p.scope || "app") === "app");
    const accessKey = p => `${p.version}|${p.entry_url}|${p.scope}|${(p.granted || []).join(",")}`;
    // Remove plugins that were disabled, uninstalled, moved to Settings or whose permissions changed.
    for (const [id, entry] of plugins) {
      if (!wanted.some(p => p.id === id && accessKey(p) === accessKey(entry.manifest))) {
        await disposeEntry(entry);
        plugins.delete(id);
        if (activeId === id) activeId = null;
      }
    }
    await syncSettingsPlugins(usable.filter(p => p.scope === "settings"), accessKey);
    for (const manifest of wanted) {
      if (plugins.has(manifest.id)) continue;
      const root = document.createElement("div");
      root.className = "pa-root";
      root.hidden = true;
      root.dataset.plugin = manifest.id;
      $("body").querySelector(".pa-empty")?.remove();
      $("body").append(root);
      const tab = document.createElement("button");
      tab.type = "button";
      tab.setAttribute("role", "tab");
      tab.title = manifest.description || manifest.name;
      tab.innerHTML = `${manifest.icon ? `<span class="pa-icon">${escapeHtml(manifest.icon)}</span>` : ""}${escapeHtml(manifest.name)}<span class="pa-state"></span>`;
      tab.addEventListener("click", () => select(manifest.id));
      plugins.set(manifest.id, { manifest, root, tab, instance: null, loading: null, error: null, shown: false, stamp: Date.now() });
    }
    if (!activeId || !plugins.has(activeId)) {
      let saved = null;
      try { saved = localStorage.getItem("toonix-plugin-active"); } catch { /* ignore */ }
      activeId = plugins.has(saved) ? saved : plugins.keys().next().value || null;
    }
    renderTabs();
    await showActive();
    return list;
  }

  const escapeHtml = text => String(text).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

  async function disposeEntry(entry) {
    await hideEntry(entry);
    await call(entry, "dispose");
    entry.cleanup?.();
    entry.root.remove();
  }

  // ---- plugins restricted to the Settings tab --------------------------------------------------------
  // They get a block inside Settings (host element given by the settings page) and run only while
  // Settings is open. No tab, no cleaner access, no navigation (enforced by the granted list).
  const settingsPlugins = new Map();
  let settingsHost = null;
  let settingsVisible = false;

  async function syncSettingsPlugins(list, accessKey) {
    for (const [id, entry] of settingsPlugins) {
      if (!list.some(p => p.id === id && accessKey(p) === accessKey(entry.manifest))) {
        await disposeEntry(entry);
        entry.block?.remove();
        settingsPlugins.delete(id);
      }
    }
    for (const manifest of list) {
      if (settingsPlugins.has(manifest.id)) continue;
      const block = document.createElement("section");
      block.className = "ap-section";
      block.innerHTML = `<h3>${escapeHtml(manifest.icon ? `${manifest.icon} ` : "")}${escapeHtml(manifest.name)} · plugin</h3>`;
      const root = document.createElement("div");
      root.className = "pa-root pa-settings-root";
      root.dataset.plugin = manifest.id;
      block.append(root);
      const tab = document.createElement("span");
      tab.innerHTML = '<span class="pa-state"></span>';
      settingsPlugins.set(manifest.id, { manifest, root, tab, block, instance: null, loading: null, error: null, shown: false, stamp: Date.now() });
    }
    renderSettingsPlugins();
    if (settingsVisible) await showSettingsPlugins();
  }

  function renderSettingsPlugins() {
    if (!settingsHost) return;
    settingsHost.replaceChildren(...[...settingsPlugins.values()].map(entry => entry.block));
    settingsHost.hidden = !settingsPlugins.size;
  }

  async function showSettingsPlugins() {
    for (const entry of settingsPlugins.values()) {
      entry.root.hidden = false;
      await instantiate(entry);
      if (!entry.shown && entry.instance && settingsVisible) { entry.shown = true; await call(entry, "show"); }
    }
  }

  // ---- manage dialog ------------------------------------------------------------------------------------
  const dialog = document.createElement("div");
  dialog.className = "pm-dialog";
  dialog.hidden = true;
  dialog.innerHTML = `
    <div class="pm-card" role="dialog" aria-label="Manage plugins">
      <header><h3>Plugins</h3><span class="pa-spacer"></span><button type="button" data-pm="close">Close</button></header>
      <div class="pm-list" data-pm="list"></div>
      <footer>
        <button type="button" class="primary" data-pm="install">Install plugin (.zip)…</button>
        <input type="file" accept=".zip,application/zip" data-pm="file" hidden>
        <span class="pm-note" data-pm="note"></span>
      </footer>
    </div>`;
  document.body.append(dialog);
  const p$ = name => dialog.querySelector(`[data-pm="${name}"]`);

  async function openManager() {
    dialog.hidden = false;
    p$("list").innerHTML = '<div class="pa-empty">Loading…</div>';
    let data;
    try { data = await api.plugins(); } catch (error) { onError(error, "Plugins could not be listed"); return; }
    p$("install").hidden = !data.sideload_allowed;
    p$("note").innerHTML = data.sideload_allowed
      ? `Developer mode: sideloaded plugins are not verified, install only code you trust. Folder:
        <code>${escapeHtml(data.plugins_dir)}</code> (guide: <code>docs/plugins.md</code>).`
      : `New plugins come from the <b>Store</b> (official plugins only). Plugin developers can enable sideloading in Settings.`;
    p$("list").innerHTML = data.plugins.map(p => `
      <div class="pm-row" data-id="${escapeHtml(p.id)}">
        <div><b>${escapeHtml(p.name)}</b> <code>${escapeHtml(p.id)} ${escapeHtml(p.version || "")}</code> <code>${p.source === "sideload" ? (p.allowed ? "sideload" : "sideload · blocked") : p.builtin ? "official" : "store"}</code>
          <small><span>${escapeHtml(p.error || p.description || "")}</span>${p.author ? ` <span data-no-i18n>· ${escapeHtml(p.author)}</span>` : ""}</small></div>
        <label><input type="checkbox" data-pm-enable ${p.enabled ? "checked" : ""} ${p.error ? "disabled" : ""}> Enabled</label>
        ${p.builtin ? "<span></span>" : '<button type="button" data-pm-remove>Remove</button>'}
      </div>`).join("") || '<div class="pa-empty">No plugins found.</div>';
  }

  dialog.addEventListener("change", async event => {
    const box = event.target.closest("[data-pm-enable]");
    if (!box) return;
    const id = box.closest(".pm-row").dataset.id;
    try { await api.setPluginEnabled(id, box.checked); await refresh(); }
    catch (error) { onError(error, "Could not change the plugin"); box.checked = !box.checked; }
  });
  dialog.addEventListener("click", async event => {
    if (event.target === dialog || event.target.closest('[data-pm="close"]')) { dialog.hidden = true; return; }
    const remove = event.target.closest("[data-pm-remove]");
    if (remove) {
      const id = remove.closest(".pm-row").dataset.id;
      if (!await confirmDialog(`Remove the plugin "${id}"?`, { ok: "Remove", danger: true })) return;
      try { await api.removePlugin(id); await refresh(); await openManager(); toast(`Plugin ${id} removed.`); }
      catch (error) { onError(error, "Could not remove the plugin"); }
    }
    if (event.target.closest('[data-pm="install"]')) p$("file").click();
  });
  p$("file").addEventListener("change", async event => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (!await confirmDialog(`Install "${file.name}"?\n\nPlugins run inside Toonix with access to your chapters. Only install plugins from people you trust.`,
      { ok: "Install", focusCancel: true })) return;
    try {
      const { plugin } = await api.installPlugin(file);
      await refresh();
      await openManager();
      toast(`Plugin "${plugin.name}" ${plugin.version} installed.`);
      select(plugin.id);
    } catch (error) { onError(error, "Plugin could not be installed"); }
  });
  $("manage").addEventListener("click", openManager);
  $("body").addEventListener("click", async event => {
    if (event.target.closest("[data-pa-open-store]")) { openStore(); return; }
    const button = event.target.closest("[data-pa-install]");
    if (!button) return;
    button.disabled = true;
    button.textContent = "Downloading from the Store…";
    try {
      await api.storeInstall(button.dataset.paInstall);
      await refresh();
      toast("Translation installed from the official Store.");
    } catch (error) { onError(error, "Install failed"); button.disabled = false; button.textContent = "Try again"; }
  });
  $("store").addEventListener("click", () => openStore());
  $("back").addEventListener("click", () => openCleaner());

  const ready = refresh();

  return {
    element: area,
    ready,
    /** The Plugins area became visible / hidden (workspace lifecycle). */
    show: () => queue(async () => { visible = true; await ready; await showActive(); }),
    hide: () => queue(async () => { visible = false; await hideEntry(plugins.get(activeId)); }),
    chapterChanged() {
      for (const entry of plugins.values()) if (entry.instance) call(entry, "chapterChanged");
    },
    /** Before the chapter is exported: plugins write their pending work into the pages. A failure stops the
     *  export (it is thrown, not only shown), so no page goes out without its text. */
    async beforeExport() {
      for (const entry of plugins.values()) {
        if (typeof entry.instance?.beforeExport === "function") await entry.instance.beforeExport();
      }
    },
    activeName: () => plugins.get(activeId)?.manifest.name || null,
    /** Settings tab integration: where settings-scoped plugins live, and their lifecycle. */
    attachSettings(element) { settingsHost = element; renderSettingsPlugins(); },
    showSettings: () => queue(async () => { settingsVisible = true; await ready; await showSettingsPlugins(); }),
    hideSettings: () => queue(async () => {
      settingsVisible = false;
      for (const entry of settingsPlugins.values()) await hideEntry(entry);
    }),
    select,
    openManager,
    refresh,
  };
}
