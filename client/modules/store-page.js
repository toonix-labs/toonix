/* Store tab: official plugins only (the server filters the catalog by publisher policy). */
import { createAppPage } from "./app-page.js";

const CSS = `
.store-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px; }
.store-card { display: grid; grid-template-rows: auto auto 1fr auto; gap: 10px; padding: 16px; border: 1px solid var(--line); background: var(--panel); }
.store-card header { display: grid; grid-template-columns: 40px minmax(0, 1fr); gap: 12px; align-items: center; }
.store-icon { width: 40px; height: 40px; display: grid; place-items: center; border: 1px solid var(--line); background: var(--paper); font-size: 20px; }
.store-card h4 { margin: 0; font-family: var(--font-display); font-size: var(--font-size-section); font-weight: 600; line-height: 1.3; }
.store-pub { display: inline-flex; align-items: center; gap: 5px; margin-top: 3px; color: var(--muted); font-size: 11px; }
.store-pub .badge { padding: 1px 5px; border: 1px solid var(--color-success); border-radius: 2px; color: var(--color-success-text); font: 700 var(--font-size-meta)/14px var(--font-mono); letter-spacing: .06em; }   /* seal: radius-mark + 1 px outline (DESIGN.md 7.5) */
html[data-theme="dark"] .store-pub .badge { color: var(--color-success-text); border-color: var(--color-success); }
.store-card p { margin: 0; color: var(--ink); font-size: 12px; line-height: 1.5; }
.store-meta { display: grid; gap: 8px; font-size: 11px; }
.store-meta ul { margin: 0; padding: 0; list-style: none; display: flex; flex-wrap: wrap; gap: 4px; }
.store-meta li { padding: 2px 6px; border: 1px solid var(--line); border-radius: 2px; background: var(--paper); }
.store-meta .perm li { border-style: dashed; }
.store-meta dt { color: var(--muted); font-size: var(--font-size-meta); margin-bottom: 4px; }
.store-meta dl { margin: 0; }
.store-actions { display: flex; align-items: center; gap: 8px; padding-top: 4px; border-top: 1px solid var(--line); padding-top: 12px; }
.store-actions .state { margin-left: auto; font: 600 var(--font-size-meta)/1 var(--font-mono); color: var(--muted); }
.store-empty { grid-column: 1 / -1; padding: 24px; border: 1px solid var(--line); color: var(--muted); }
`;

export function createStorePage({ root, api, toast, onError, onBack, onPluginsChanged, openPlugin }) {
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);
  const page = createAppPage({ root, id: "store", title: "Plugin store", subtitle: "Official plugins", onBack });
  page.body.innerHTML = `
    <div class="store-grid" data-s="grid"><div class="store-empty">Loading…</div></div>
    <p class="ap-note" data-s="note" style="margin-top:14px"></p>`;
  const $ = name => page.body.querySelector(`[data-s="${name}"]`);
  const escapeHtml = text => String(text ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  let busy = false;

  function card(plugin) {
    const installed = plugin.state === "installed";
    return `<article class="store-card" data-id="${escapeHtml(plugin.id)}">
      <header><div class="store-icon">${escapeHtml(plugin.icon || "◆")}</div>
        <div><h4>${escapeHtml(plugin.name)} <span class="ap-mono" style="font-weight:500;color:var(--muted)">${escapeHtml(plugin.version)}</span></h4>
          <span class="store-pub">${escapeHtml(plugin.publisher.name)} <span class="badge" title="Verified by: ${escapeHtml(plugin.publisher.verified_by)}">OFFICIAL</span></span></div></header>
      <p>${escapeHtml(plugin.description || plugin.summary)}</p>
      <div class="store-meta">
        ${plugin.features?.length ? `<dl><dt>Includes</dt><dd style="margin:0"><ul>${plugin.features.map(f => `<li>${escapeHtml(f)}</li>`).join("")}</ul></dd></dl>` : ""}
        ${plugin.permissions?.length ? `<dl><dt>Can</dt><dd style="margin:0"><ul class="perm">${plugin.permissions.map(p => `<li title="${escapeHtml(p.id)}">${escapeHtml(p.label)}</li>`).join("")}</ul></dd></dl>` : ""}
      </div>
      <div class="store-actions">
        ${installed
          ? `<button type="button" class="ap-btn primary" data-act="open">Open</button><button type="button" class="ap-btn" data-act="uninstall">${plugin.source === "builtin" ? "Disable" : "Remove"}</button>`
          : `<button type="button" class="ap-btn primary" data-act="install">${plugin.state === "update" ? "Update" : "Install"}</button>`}
        <span class="state">${installed ? "installed" : plugin.state === "update" ? "update available" : "not installed"}</span>
      </div>
    </article>`;
  }

  async function load() {
    try {
      const data = await api.store();
      $("grid").innerHTML = data.plugins.length ? data.plugins.map(card).join("")
        : '<div class="store-empty">No official plugins are available.</div>';
      $("note").textContent = `Only plugins released by the official publisher${data.publishers.length > 1 ? "s" : ""} `
        + `(${data.publishers.map(p => p.name).join(", ")}) are listed. Publisher check: ${data.policy}.`;
      page.setSubtitle(`${data.plugins.length} official plugin${data.plugins.length === 1 ? "" : "s"}`);
    } catch (error) {
      $("grid").innerHTML = `<div class="store-empty">${escapeHtml(error.message)}</div>`;
    }
  }

  page.body.addEventListener("click", async event => {
    const button = event.target.closest("[data-act]");
    if (!button || busy) return;
    const id = button.closest("[data-id]").dataset.id;
    const action = button.dataset.act;
    if (action === "open") { openPlugin(id); return; }
    busy = true;
    button.disabled = true;
    try {
      if (action === "install") await api.storeInstall(id); else await api.storeUninstall(id);
      await onPluginsChanged();
      await load();
      toast(action === "install" ? "Plugin installed. Open it from Plugins or Side by side." : "Plugin disabled.");
    } catch (error) { onError(error, "Store"); button.disabled = false; }
    finally { busy = false; }
  });

  return { open() { page.open(); load(); }, close: () => page.close(), element: page.element };
}
