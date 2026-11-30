/* Settings tab: one place for everything that costs CPU/GPU/RAM or changes what the cleaner loads.
 * One category at a time (left list; a row of tabs on a phone): see CATEGORIES.
 * Nothing here polls: values are read when the tab opens. */
import { createAppPage, toggleHtml } from "./app-page.js";
import { CLIENT_SETTINGS } from "./settings.js";
import { createTranslationSettings } from "./translation-settings.js";
import { createTranslationProviders } from "./translation-providers.js";
import { createTranslationMemoryPage } from "./translation-memory-page.js";
import { createUpdateSettings } from "./update-settings.js";
import { createMobileSettings } from "./mobile-settings.js";
import { confirmDialog } from "./dialog.js";
import { ACCENTS, applyAccent } from "./accent.js";
import { createToolDictionary } from "./tool-dictionary.js";

const IDLE_LABELS = { 0: "Never", 60: "1 min", 120: "2 min", 300: "5 min", 600: "10 min", 1800: "30 min" };

const PERMISSION_LABELS = {
  "chapter:read": "Read the chapter pages",
  "pages:write": "Save edits into the pages",
  "ocr": "Read text (OCR)",
  "ai:detect": "Run balloon detection",
  "cleaner:read": "Integrate with the cleaner page",
  "app:navigate": "Switch screens",
  "storage": "Keep its own data",
};
const SCOPE_LABELS = { app: "All pages · Plugins area, integrates with the cleaner", settings: "Settings tab only" };
const SETTINGS_SCOPE = new Set(["storage"]);   // what a Settings-only plugin may still use (server enforces too)
const CATEGORIES = [["general", "General"], ["appearance", "Appearance"], ["translation", "Translation"], ["ai", "AI providers"],
  ["cleaning", "Cleaning · OCR"], ["performance", "Performance"], ["app", "Updates · phone"], ["plugins", "Plugins"], ["dictionary", "Tool dictionary"]];

export function createSettingsPage({ root, api, settings, performanceSelect, toast, onError, onBack, onPluginsChanged, getBatchId = () => null,
                                     pluginHost = null }) {
  const page = createAppPage({ root, id: "settings", title: "Settings", subtitle: "Cleaner · Translation · Resources", onBack });
  const client = key => {
    const def = CLIENT_SETTINGS[key];
    const control = def.choices
      ? `<select class="ap-select" data-client="${key}">${Object.entries(def.choices).map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select>`
      : toggleHtml(`data-client="${key}"`);
    return `<div class="ap-row"><div><b>${def.label}</b><small>${def.help}</small></div>${control}</div>`;
  };
  page.body.innerHTML = `
    <div class="ap-split">
    <nav class="ap-nav" aria-label="Settings categories">${CATEGORIES.map(([id, label]) =>
      `<button type="button" data-cat-tab="${id}">${label}</button>`).join("")}</nav>
    <div>
    <div data-cat="appearance">
    <section class="ap-section"><h3>Theme colour</h3>
      <div class="ap-row"><div><b>Theme colour</b><small>Colour of buttons, highlights, selections, focus and the Toonix logo.
        Works with the light and the dark theme.</small></div>
        <div class="ap-swatches" role="group" aria-label="Theme colour">${Object.entries(ACCENTS).map(([id, label]) =>
          `<button type="button" class="ap-swatch" data-accent="${id}" data-accent-pick="${id}" aria-pressed="false"><span></span>${label}</button>`).join("")}</div></div>
    </section>
    </div>

    <div data-cat="general">
    <section class="ap-section"><h3>Language</h3>${client("uiLanguage")}</section>
    <section class="ap-section"><h3>Interface</h3>${client("interfaceMode")}${client("cleanerLayout")}</section>
    <section class="ap-section"><h3>Viewer</h3>${client("hideControlsOnOutsideClick")}${client("chapterView")}${client("pageNavigation")}</section>
    <section class="ap-section"><h3>Projects · autosave</h3>${client("autosave")}${client("autosaveInterval")}</section>
    </div>

    <div data-cat="translation">
    <section class="ap-section"><h3>Translation</h3>${client("translateEngine")}${client("autoTranslate")}${client("translateContext")}
      ${client("translateSource")}${client("translateTarget")}</section>

    <section class="ap-section"><h3>Translation · fonts (main font)</h3>${client("typesetFont")}${client("typesetBold")}${client("typesetItalic")}${client("typesetAlign")}</section>

    <div data-mt></div>

    <div data-tm></div>
    </div>

    <div data-cat="ai"><div data-tp></div></div>

    <div data-cat="cleaning">
    <section class="ap-section"><h3>Cleaner images</h3>${client("cleanerOriginalsWithPlugins")}${client("cleanStrategy")}</section>

    <section class="ap-section"><h3>OCR (reading the text)</h3>
      <div class="ap-row"><div><b>OCR engine</b><small>Reads the text of the balloons for translation; its line boxes also
        help the cleaning mask. Changing it makes the next OCR/translation read the regions again with the new engine,
        so you can compare both on your own pages.</small></div><select class="ap-select" data-server="ocr_engine" data-kind="text"></select></div>
      <div class="ap-row"><div><b>EasyOCR</b><small data-ocr-status>—</small></div><button type="button" class="ap-btn" data-ocr-install hidden>Install EasyOCR</button></div>
      <div class="ap-row"><div><b>AI OCR (optional)</b><small>Re-reads only the regions the OCR read badly (nothing read or low
        confidence), from image CROPS sent to this provider with your own API key (Settings → AI providers). The
        readings come back as suggestions. Off: no image ever leaves this computer. Choose a model that accepts images.</small></div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center"><select class="ap-select" data-ai-ocr="provider" aria-label="AI OCR provider"></select>
          <input class="ap-select" data-ai-ocr="model" list="ai-ocr-models" placeholder="model with vision" aria-label="AI OCR model" spellcheck="false">
          <datalist id="ai-ocr-models"></datalist>
          <button type="button" class="ap-btn" data-ai-ocr="save">Save</button></div></div>
    </section>
    </div>

    <div data-cat="performance">
    <section class="ap-section"><h3>Performance</h3>
      <div class="ap-row"><div><b>Processing speed</b><small>Applies to automatic balloon cleaning. Eco uses ~1/4 of the CPU,
        Balanced is the default, Fast uses all cores but two.</small></div><select class="ap-select" data-perf></select></div>
      <div class="ap-row"><div><b>Free the AI models when idle</b><small>Unloads the detector, LaMa and OCR from RAM after this
        long without work. They reload automatically (a few seconds) the next time.</small></div><select class="ap-select" data-server="idle_unload_seconds"></select></div>
      <div class="ap-row"><div><b>AI models now</b><small data-mem>—</small></div><button type="button" class="ap-btn" data-free>Free memory now</button></div>
    </section>

    <section class="ap-section"><h3>Background work</h3>
      <p class="ap-note" style="margin:0;padding:10px 14px;border-bottom:1px solid var(--line)">Off by default. Only cleaning and
        translation work runs; these extras run in the background when turned on.</p>
      ${client("statusPolling")}
      ${client("balloonPrefetch")}
      <div class="ap-row"><div><b>Request log</b><small>Writes one line per server request to the log file (for debugging).
        Errors are always logged.</small></div>${toggleHtml('data-server="request_log"')}</div>
    </section>
    </div>

    <div data-cat="app"><div data-up></div><div data-mobile></div></div>

    <div data-cat="dictionary"><div data-dict></div></div>

    <div data-cat="plugins">
    <section class="ap-section"><h3>Plugins · scope and permissions</h3>
      <p class="ap-note" style="margin:0;padding:10px 14px;border-bottom:1px solid var(--line)">Choose where each plugin runs and
        what it may do. <b>All pages</b>: its own tab in Plugins / Side by side, and it may work with the cleaner (if allowed
        below). <b>Settings tab only</b>: it runs only here, without access to chapters, the cleaner or navigation.</p>
      <div data-access></div>
    </section>

    <div data-plugin-blocks hidden></div>

    <section class="ap-section"><h3>Plugins · developer</h3>
      <div class="ap-row"><div><b>Allow sideloaded plugins</b><small>Load plugins that did not come from the official Store
        (zip files or folders in <span class="ap-mono" data-dir>plugins/</span>). Only for plugin developers: sideloaded code is
        not verified.</small></div>${toggleHtml('data-server="allow_sideload"')}</div>
    </section>
    </div>
    </div>
    </div>`;
  const q = sel => page.body.querySelector(sel);
  let category = "general";   // kept while the app runs: reopening Settings returns to the last category
  function showCategory(id) {
    category = id;
    for (const pane of page.body.querySelectorAll("[data-cat]")) pane.hidden = pane.dataset.cat !== id;
    for (const tab of page.body.querySelectorAll("[data-cat-tab]")) tab.setAttribute("aria-current", String(tab.dataset.catTab === id));
    page.body.parentElement.scrollTop = 0;
    if (id === "dictionary") dictionary?.refresh();   // G3: plugins may have been installed or removed meanwhile
  }
  const dictionary = createToolDictionary({ host: q("[data-dict]"), api });
  q(".ap-nav").addEventListener("click", event => {
    const tab = event.target.closest("[data-cat-tab]");
    if (tab) showCategory(tab.dataset.catTab);
  });
  showCategory(category);
  // Theme colour: applied at once (palettes in theme.css) and kept with the other client settings.
  const markAccent = id => page.body.querySelectorAll("[data-accent-pick]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.accentPick === id)));
  q(".ap-swatches").addEventListener("click", event => {
    const pick = event.target.closest("[data-accent-pick]");
    if (!pick) return;
    const id = applyAccent(pick.dataset.accentPick);
    settings.set("accentColor", id);
    markAccent(id);
  });
  pluginHost?.attachSettings(q("[data-plugin-blocks]"));
  const mt = createTranslationSettings({ host: q("[data-mt]"), api, settings, toast, onError, getBatchId });
  createTranslationMemoryPage({ host: q("[data-tm]"), api, toast, onError });
  const updates = createUpdateSettings({ host: q("[data-up]"), api, toast, onError });
  createMobileSettings({ host: q("[data-mobile]"), api, toast, onError });
  const tp = createTranslationProviders({ host: q("[data-tp]"), api, settings, toast, onError,
                                          engineSelect: () => q('[data-client="translateEngine"]') });
  const escapeHtml = text => String(text ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

  function accessRow(p) {
    const settingsOnly = p.scope === "settings";
    const perms = p.permissions.length ? p.permissions.map(id => {
      const blocked = settingsOnly && !SETTINGS_SCOPE.has(id);
      const locked = id === "storage" && p.source !== "sideload";   // official plugins always keep their own storage
      return `<label class="ap-perm${blocked ? " off" : ""}" title="${escapeHtml(locked ? "Always on for official plugins" : id)}">
        <input type="checkbox" data-perm="${escapeHtml(id)}" ${p.granted.includes(id) ? "checked" : ""} ${blocked || locked ? "disabled" : ""}>
        ${escapeHtml(PERMISSION_LABELS[id] || id)}</label>`;
    }).join("") : '<span class="ap-note">Asks for no permissions.</span>';
    const scopes = p.scopes.map(s => `<option value="${s}" ${s === p.scope ? "selected" : ""}>${escapeHtml(SCOPE_LABELS[s] || s)}</option>`).join("");
    return `<div class="ap-row ap-access" data-plugin="${escapeHtml(p.id)}">
      <div><b>${escapeHtml(p.icon ? `${p.icon} ` : "")}${escapeHtml(p.name)}</b>
        <small>${p.source === "sideload" ? "Sideloaded: nothing is allowed until you tick it." : p.source === "builtin" ? "Official (built-in)." : "Official (Store)."}
          ${p.scopes.length === 1 ? ` Runs only in: ${escapeHtml(SCOPE_LABELS[p.scopes[0]] || p.scopes[0])}.` : ""}${p.enabled ? "" : " Disabled."}</small>
        <div class="ap-perms">${perms}</div></div>
      <select class="ap-select" data-scope ${p.scopes.length < 2 ? "disabled" : ""}>${scopes}</select>
    </div>`;
  }

  async function loadAccess() {
    try {
      const { plugins } = await api.plugins();
      const list = plugins.filter(p => !p.error);
      q("[data-access]").innerHTML = list.map(accessRow).join("") || '<div class="ap-row"><span class="ap-note">No plugins installed.</span></div>';
    } catch (error) { onError(error, "Plugins could not be listed"); }
  }

  q("[data-access]").addEventListener("change", async event => {
    const row = event.target.closest("[data-plugin]");
    if (!row) return;
    const scope = row.querySelector("[data-scope]").value;
    const granted = [...row.querySelectorAll("[data-perm]:checked")].filter(i => !i.closest(".off")).map(i => i.dataset.perm);
    try {
      await api.setPluginAccess(row.dataset.plugin, scope, granted);
      await onPluginsChanged();
      toast(event.target.matches("[data-scope]")
        ? (scope === "settings" ? "The plugin now runs only in this Settings tab." : "The plugin runs in the Plugins area again.")
        : "Permissions saved.");
    } catch (error) { onError(error, "Plugin access not saved"); }
    loadAccess();
  });

  // Performance: mirrors the cleaner's own selector so both stay in sync.
  if (performanceSelect) {
    q("[data-perf]").innerHTML = performanceSelect.innerHTML;
    q("[data-perf]").addEventListener("change", event => {
      performanceSelect.value = event.target.value;
      performanceSelect.dispatchEvent(new Event("change", { bubbles: true }));
    });
  } else q("[data-perf]").closest(".ap-row").remove();

  page.body.addEventListener("change", async event => {
    const input = event.target;
    if (input.dataset.client) {
      settings.set(input.dataset.client, input instanceof HTMLSelectElement ? input.value : input.checked);
      return;
    }
    const key = input.dataset.server;
    if (!key) return;
    const value = input.type === "checkbox" ? input.checked : input.dataset.kind === "text" ? input.value : Number(input.value);
    try {
      await api.setSettings({ [key]: value });
      if (key === "allow_sideload") await onPluginsChanged();
      toast("Setting saved.");
    } catch (error) {
      onError(error, "Setting not saved");
      load();
    }
  });
  q("[data-free]").addEventListener("click", async () => {
    try { await api.releaseModels(); toast("AI models freed from RAM."); }
    catch (error) { onError(error, "Could not free memory"); }
    refreshMemory();
  });

  async function refreshMemory() {
    try {
      const status = await api.status();
      const ram = status.memory_mb ? ` · app uses ${Math.round(status.memory_mb)} MB RAM` : "";
      q("[data-mem]").textContent = (status.models_loaded ? "Loaded in memory" : "Not loaded (freed)") + ram;
      q("[data-free]").disabled = !status.models_loaded;
    } catch { q("[data-mem]").textContent = "—"; }
  }

  async function load() {
    for (const input of page.body.querySelectorAll("[data-client]")) {
      if (input instanceof HTMLSelectElement) input.value = String(settings.get(input.dataset.client));
      else input.checked = Boolean(settings.get(input.dataset.client));
    }
    markAccent(document.documentElement.dataset.accent || settings.get("accentColor"));
    if (performanceSelect) q("[data-perf]").value = performanceSelect.value;
    try {
      const [{ settings: server, idle_choices: choices }, plugins] = await Promise.all([api.settings(), api.plugins()]);
      const idle = q('[data-server="idle_unload_seconds"]');
      idle.innerHTML = choices.map(s => `<option value="${s}">${IDLE_LABELS[s] || `${s} s`}</option>`).join("");
      idle.value = String(server.idle_unload_seconds);
      q('[data-server="request_log"]').checked = server.request_log;
      q('[data-server="allow_sideload"]').checked = server.allow_sideload;
      q("[data-dir]").textContent = plugins.plugins_dir;
    } catch (error) { onError(error, "Settings could not be read"); }
    refreshMemory();
    loadAccess();
    loadOcr();
  }

  // ---- OCR engines: RapidOCR (built in, default) and EasyOCR (optional install) --------------------
  let ocrPoll = 0;
  async function loadOcr() {
    clearTimeout(ocrPoll);
    let info;
    try { info = await api.ocrEngines(); } catch (error) { q("[data-ocr-status]").textContent = error.message; return; }
    const select = q('[data-server="ocr_engine"]');
    select.innerHTML = info.engines.map(e => `<option value="${e.id}" ${e.installed ? "" : "disabled"}>${e.name}${e.installed ? "" : " (not installed)"}</option>`).join("");
    select.value = info.selected;
    const easy = info.engines.find(e => e.id === "easyocr");
    const install = info.install || {};
    const button = q("[data-ocr-install]");
    button.hidden = easy.installed || install.state === "installing";
    q("[data-ocr-status]").textContent = easy.installed ? `Installed. ${easy.note}`
      : install.state === "installing" ? `Installing… ${install.log?.[install.log.length - 1] || ""}`
      : install.state === "error" ? `Install failed: ${install.error}` : `Not installed. ${easy.note}`;
    if (install.state === "installing" && page.element.isConnected) ocrPoll = setTimeout(loadOcr, 2000);
    loadAiOcr();
  }

  // ---- AI OCR: provider + vision model that may receive image crops ("" = off, the default) ------------------
  let aiProviders = [];
  async function loadAiOcr() {
    try {
      const [{ settings: server }, { providers }] = await Promise.all([api.settings(), api.translationProviders()]);
      aiProviders = providers.filter(p => p.has_key && p.id !== "gcloud");
      const select = q('[data-ai-ocr="provider"]');
      select.innerHTML = `<option value="">Off (nothing is sent)</option>`
        + aiProviders.map(p => `<option value="${p.id}">${p.label}</option>`).join("");
      select.value = aiProviders.some(p => p.id === server.ocr_assist_provider) ? server.ocr_assist_provider : "";
      q('[data-ai-ocr="model"]').value = server.ocr_assist_model || "";
      fillAiModels();
    } catch (error) { onError(error, "AI OCR settings"); }
  }
  function fillAiModels() {
    const chosen = aiProviders.find(p => p.id === q('[data-ai-ocr="provider"]').value);
    q("#ai-ocr-models").innerHTML = chosen?.model ? `<option value="${chosen.model}">` : "";
  }
  q('[data-ai-ocr="provider"]').addEventListener("change", fillAiModels);
  q('[data-ai-ocr="save"]').addEventListener("click", async () => {
    const provider = q('[data-ai-ocr="provider"]').value, model = q('[data-ai-ocr="model"]').value.trim();
    if (provider && !model) { toast("Type the model with vision first."); return; }
    const label = aiProviders.find(p => p.id === provider)?.label;
    if (provider && !await confirmDialog(`Allow Toonix to send image CROPS of badly read balloons to ${label} (${model})?\n\n`
      + "Only when you press AI OCR, after a cost estimate; never whole pages. The provider's own privacy terms apply to what it receives.",
      { ok: "Allow", focusCancel: true })) return;
    try {
      await api.setSettings({ ocr_assist_provider: provider, ocr_assist_model: provider ? model : "" });
      toast(provider ? "AI OCR on: use the AI OCR button in the Regions panel." : "AI OCR off: no image is sent.");
    } catch (error) { onError(error, "AI OCR settings"); }
  });
  q("[data-ocr-install]").addEventListener("click", async () => {
    if (!await confirmDialog("Install EasyOCR now?\n\nIt downloads PyTorch for the CPU (about 250 MB, more on disk) and EasyOCR; "
      + "its reading models are downloaded the first time it reads. The current OCR keeps working meanwhile.", { ok: "Install" })) return;
    try { await api.installEasyOcr(); } catch (error) { onError(error, "EasyOCR install"); }
    loadOcr();
  });

  return {
    open() { page.open(); load(); mt.open(); tp.open(); updates.open(); pluginHost?.showSettings(); },
    close() { page.close(); mt.close(); tp.close(); updates.close(); pluginHost?.hideSettings(); },
    showCategory,          // the guided tutorial opens a category (onboarding.js)
    element: page.element,
  };
}
