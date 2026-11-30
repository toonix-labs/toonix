/* Projects gallery (start screen): every project as a card with thumbnail, name and last edit.
 * New · Open · Rename · Series (shared Translation Memory) · Duplicate · Versions (restore a backup) · Export .wcu · Import .wcu · Delete.
 * On start it also offers to recover the last session when Toonix was not closed normally, and lists chapters
 * kept from earlier sessions (interrupted: Resume; finished in no project: Open) with Discard (M12b3d). */
import { createAppPage } from "./app-page.js";
import { t } from "./i18n.js";
import { confirmDialog, promptDialog } from "./dialog.js";

const CSS = `
.pg-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 14px; }
.pg-bar .pg-count { margin-left: auto; color: var(--muted); font-size: 11px; }
.pg-recover { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; gap: 10px; align-items: center; margin-bottom: 14px;
  padding: 12px 14px; border: 1px solid var(--line); border-left: 4px solid var(--color-warning); background: var(--panel); font-size: 12px; }
.pg-recover b { display: block; margin-bottom: 3px; }
.pg-pending { margin-bottom: 14px; padding: 12px 14px; border: 1px solid var(--line); border-left: 4px solid var(--color-info);
  background: var(--panel); font-size: 12px; }   /* states use the semantic palette, never the theme colour */
.pg-pending-head { display: flex; align-items: baseline; gap: 10px; margin-bottom: 4px; }
.pg-pending-head .pg-meta { margin-left: auto; }
.pg-pending-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 10px; align-items: center;
  padding: 8px 0 0; margin-top: 8px; border-top: 1px solid var(--line); }
.pg-pending-row b { display: block; font-size: 12px; }
/* Gallery (docs/DESIGN.md 8.7): every project is a sheet on the desk. The cover keeps a page proportion with radius 0;
   the open project gets crop marks around its cover (they replace the old "OPEN" badge). */
.pg-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 12px; }
.pg-card { display: grid; grid-template-rows: auto 1fr; border: 1px solid var(--line); background: var(--panel); min-width: 0; }
.pg-thumb { position: relative; display: block; width: 100%; padding: 16px; border: 0; border-bottom: 1px solid var(--line);
  background: var(--paper); cursor: pointer; }
.pg-thumb img, .pg-thumb .pg-empty { display: block; width: 100%; aspect-ratio: 3 / 4; border-radius: 0; box-shadow: 0 0 0 1px var(--color-sheet-line); }
.pg-thumb img { height: auto; object-fit: cover; object-position: top; background: #fff; }
.pg-thumb .pg-empty { display: grid; place-items: center; background: var(--panel); color: var(--muted); font-size: var(--font-size-meta); }
.pg-card.current .pg-thumb::after { content: ""; position: absolute; inset: 9px; pointer-events: none;
  --m: linear-gradient(var(--color-accent-line) 0 0);
  background: var(--m) left top / 12px 1px, var(--m) left top / 1px 12px, var(--m) right top / 12px 1px, var(--m) right top / 1px 12px,
    var(--m) left bottom / 12px 1px, var(--m) left bottom / 1px 12px, var(--m) right bottom / 12px 1px, var(--m) right bottom / 1px 12px;
  background-repeat: no-repeat; }
.pg-thumb:hover { background: var(--color-surface-hover); }
.pg-info { display: grid; align-content: start; gap: 6px; padding: 10px 12px 12px; min-width: 0; }
.pg-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-family: var(--font-display); font-size: var(--font-size-section); font-weight: 600; line-height: 1.3; }
.pg-meta { color: var(--muted); font-size: var(--font-size-meta); }
.pg-slug { display: flex; flex-wrap: wrap; gap: 2px 14px; font-family: var(--font-mono); }   /* production slug: real data, spaced, no dots */
.pg-acts { display: flex; flex-wrap: wrap; gap: 4px; }
.pg-acts button { min-height: 26px; padding: 0 8px; border: 1px solid var(--line); border-radius: 4px; background: transparent; color: var(--ink);
  font-family: inherit; font-size: var(--font-size-meta); font-weight: 650; cursor: pointer;
  transition: background-color .14s ease-out, border-color .14s ease-out, color .14s ease-out; }
.pg-acts button:hover:not(:disabled) { background: var(--color-surface-hover); border-color: var(--muted); }
.pg-acts button:disabled { opacity: .45; cursor: default; }
/* "Open" leads the card without being a second solid button on the screen ("+ New project" is the solid one). */
.pg-acts button.primary { background: var(--color-accent-100); border-color: transparent; color: var(--color-accent-ink); }
.pg-acts button.primary:hover:not(:disabled) { background: var(--color-accent-100); border-color: var(--color-accent-line); }
.pg-acts button.danger { color: var(--color-danger); }
.pg-acts button.danger:hover { background: color-mix(in srgb, var(--color-danger) 8%, transparent); border-color: var(--color-danger); }
.pg-card .pg-acts button.danger { margin-left: auto; }   /* Delete stands apart from the other actions */
.pg-new { display: grid; place-items: center; min-height: 230px; border: 1px dashed var(--color-control-off); background: transparent; color: var(--ink);
  font-family: inherit; font-size: 12px; font-weight: 700; cursor: pointer; transition: background-color .14s ease-out, border-color .14s ease-out; }
.pg-new:hover { border-color: var(--color-accent-line); background: var(--color-surface-hover); }
.pg-new span { display: block; margin-bottom: 6px; font-size: 26px; font-weight: 400; }
.pg-versions { margin-top: 14px; }
.pg-versions table { width: 100%; border-collapse: collapse; font-size: 11.5px; }
.pg-versions td { padding: 7px 10px; border-bottom: 1px solid var(--line); }
.pg-versions td:last-child { text-align: right; }
`;

// dialogs: injectable for the tests; the app uses the own dialogs of dialog.js (async: callers await them).
export function createProjectsHome({ root, api, session, toast, onError, onBack, openCleaner, pending = null,
                                     dialogs = { confirm: confirmDialog, prompt: promptDialog } }) {
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);
  const page = createAppPage({ root, id: "home", title: "Projects", subtitle: "Saved automatically", onBack });
  page.body.innerHTML = `
    <div data-g="learn"></div>
    <div data-g="recover"></div>
    <div data-g="pending"></div>
    <div class="pg-bar">
      <button type="button" class="ap-btn primary" data-g="new">+ New project</button>
      <button type="button" class="ap-btn" data-g="import" title="Open a .wcu project file">Import .wcu</button>
      <input type="file" accept=".wcu" data-g="file" hidden>
      <span class="pg-count" data-g="count"></span>
    </div>
    <div class="pg-grid" data-g="grid"></div>
    <section class="ap-section pg-versions" data-g="versions" hidden></section>`;
  const $ = name => page.body.querySelector(`[data-g="${name}"]`);
  const escapeHtml = text => String(text ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const when = t => new Date(t * 1000).toLocaleString([], { dateStyle: "short", timeStyle: "short" });
  let projects = [];
  let busy = false;

  function card(p) {
    const current = session.project?.id === p.id;
    return `<article class="pg-card ${current ? "current" : ""}" data-id="${p.id}"${current ? ' aria-current="true"' : ""}>
      <button type="button" class="pg-thumb" data-act="open" title="Open">
        ${p.thumb ? `<img src="${escapeHtml(p.thumb)}" alt="" loading="lazy">` : '<span class="pg-empty">No pages yet</span>'}
      </button>
      <div class="pg-info">
        <div class="pg-name" data-no-i18n title="${escapeHtml(p.name)}">${escapeHtml(p.name)}</div>
        <div class="pg-meta pg-slug"><span>${p.pages || 0} page${p.pages === 1 ? "" : "s"}</span><span>Edited ${when(p.updated_at)}</span></div>
        ${p.series ? `<div class="pg-meta"><span>Series:</span> <span data-no-i18n>${escapeHtml(p.series)}</span></div>` : ""}
        <div class="pg-acts">
          <button type="button" class="primary" data-act="open">${current ? "Continue" : "Open"}</button>
          <button type="button" data-act="rename">Rename</button>
          <button type="button" data-act="series" title="Chapters of the same series share the Translation Memory">Series</button>
          <button type="button" data-act="duplicate">Duplicate</button>
          <button type="button" data-act="versions" ${p.versions ? "" : "disabled"}>Versions</button>
          <button type="button" data-act="export" ${p.versions ? "" : "disabled"} title="Download as a .wcu file">.wcu</button>
          <button type="button" class="danger" data-act="delete">Delete</button>
        </div>
      </div>
    </article>`;
  }

  // ---- work kept from earlier sessions: takes no space when there is none --------------------------------
  async function loadPending() {
    let items = [];
    try { items = pending ? await pending.list() : []; } catch { items = []; }
    if (!items.length) { $("pending").innerHTML = ""; return; }
    const isOpen = id => !!pending?.isOpen?.(id);
    const pendingAction = id => isOpen(id)
      ? '<span class="pg-meta">Open in the cleaner</span>'
      : `<button type="button" class="danger" data-pend="discard" data-id="${escapeHtml(id)}">Discard</button>`;
    $("pending").innerHTML = `<section class="pg-pending" aria-live="polite">
      <div class="pg-pending-head"><b>Previous work found</b><span class="pg-meta">${items.length} available</span></div>
      <div class="pg-meta">Work from the previous session was found.</div>
      ${items.map(b => b.kind === "interrupted" ? `<div class="pg-pending-row">
          <div><b>Interrupted chapter</b><span class="pg-meta">${b.processed} of ${b.total} pages done · Recoverable</span></div>
          <div class="pg-acts"><button type="button" class="primary" data-pend="resume" data-id="${escapeHtml(b.id)}">Resume</button>
            ${pendingAction(b.id)}</div></div>`
        : `<div class="pg-pending-row">
          <div><b>${b.single_page ? "Single page" : "Finished chapter"}</b><span class="pg-meta">${b.single_page
            ? `${escapeHtml(b.name || "page")} · Kept` : `${b.total} pages · Kept`}</span></div>
          <div class="pg-acts"><button type="button" class="primary" data-pend="open" data-id="${escapeHtml(b.id)}">Open</button>
            ${pendingAction(b.id)}</div></div>`).join("")}
    </section>`;
  }

  async function load() {
    loadPending();
    try {
      projects = await api.projects();
    } catch (error) { onError(error, "Projects could not be listed"); projects = []; }
    $("grid").innerHTML = `<button type="button" class="pg-new" data-g="new2"><div><span>+</span>New project</div></button>`
      + projects.map(card).join("");
    $("count").textContent = `${projects.length} project${projects.length === 1 ? "" : "s"}`;
  }

  async function newProject() {
    const name = await dialogs.prompt("Project name", `${t("Chapter")} ${new Date().toLocaleDateString()}`, { ok: "Create" });
    if (name === null) return;
    try {
      const created = await session.create(name.trim() || "Untitled project");
      if (!created) return;
      openCleaner();
      toast("New project: drop a chapter folder or page images to start. It is saved automatically.");
    } catch (error) { onError(error, "The project could not be created"); }
  }

  async function openProject(id, options) {
    page.setSubtitle("Opening…");
    try {
      if (await session.open(id, options)) openCleaner();
    } catch (error) { onError(error, "The project could not be opened"); }
    finally { page.setSubtitle("Saved automatically"); }
  }

  async function showVersions(id) {
    const box = $("versions");
    const p = projects.find(item => item.id === id);
    try {
      const versions = await api.projectVersions(id);
      box.hidden = false;
      box.innerHTML = `<h3>Versions of “${escapeHtml(p?.name)}” · restoring creates a new version, nothing is lost</h3>
        <table>${versions.map(v => `<tr><td>#${v.version}</td><td>${v.damaged ? "damaged" : when(v.saved_at)}</td>
          <td>${escapeHtml(v.reason || "")}</td><td>${v.pages ?? "—"} pages</td>
          <td>${v.damaged ? "" : `<button type="button" class="ap-btn" data-restore="${v.version}" data-id="${id}">Restore</button>`}</td></tr>`).join("")}</table>`;
      box.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (error) { onError(error, "Versions could not be listed"); }
  }

  page.body.addEventListener("click", async event => {
    const target = event.target;
    const pend = target.closest("[data-pend]");
    if (pend && pending) {
      const { pend: action, id } = pend.dataset;
      if (action === "discard") {
        if (pending.isOpen?.(id)) return;
        if (await pending.discard(id)) loadPending();
        return;
      }
      await pending[action](id);                    // resume / open: switch to the cleaner and run there
      return;
    }
    if (target.closest('[data-g="new"], [data-g="new2"]')) { newProject(); return; }
    if (target.closest('[data-g="import"]')) { $("file").click(); return; }
    const restore = target.closest("[data-restore]");
    if (restore) {
      const id = restore.dataset.id;
      if (!await dialogs.confirm(`Restore version ${restore.dataset.restore}? The current state stays available as a version.`, { ok: "Restore" })) return;
      if (session.project?.id === id && !(await session.beforeLeave())) return;   // after confirm: Cancel keeps edits
      try {
        await api.restoreProjectVersion(id, Number(restore.dataset.restore));
        if (session.project?.id === id) await openProject(id);
        else { toast("Version restored."); await load(); showVersions(id); }
      } catch (error) { onError(error, "The version could not be restored"); }
      return;
    }
    const button = target.closest("[data-act]");
    if (!button || busy) return;
    const id = button.closest("[data-id]").dataset.id;
    const p = projects.find(item => item.id === id);
    busy = true;
    try {
      switch (button.dataset.act) {
        case "open": await openProject(id); break;
        case "rename": {
          const name = await dialogs.prompt("New name", p.name, { ok: "Rename" });
          if (name !== null && name.trim()) { session.updated(await api.renameProject(id, name.trim())); await load(); }
          break;
        }
        case "series": {
          const series = await dialogs.prompt("Series name (empty = none). Chapters of the same series reuse each other's approved translations.", p.series || "", { ok: "Save" });
          if (series !== null) { session.updated(await api.setProjectSeries(id, series.trim())); await load(); }
          break;
        }
        case "duplicate": await api.duplicateProject(id); toast("Project duplicated."); await load(); break;
        case "versions": await showVersions(id); break;
        case "export": {
          if (session.project?.id === id) await session.save("export");
          const link = document.createElement("a");
          link.href = api.projectExportUrl(id);
          link.download = `${p.name}.wcu`;
          link.click();
          break;
        }
        case "delete":
          if (!await dialogs.confirm(`Delete “${p.name}” and all its versions? This cannot be undone.`, { ok: "Delete", danger: true })) break;
          if (session.project?.id === id && !(await session.beforeLeave())) break;   // after confirm: Cancel keeps edits
          await api.deleteProject(id);
          session.removed(id);
          $("versions").hidden = true;
          toast("Project deleted.");
          await load();
          break;
      }
    } catch (error) { onError(error, "Project action failed"); }
    finally { busy = false; }
  });

  $("file").addEventListener("change", async event => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    page.setSubtitle("Importing…");
    try {
      const project = await api.importProject(file);
      toast(`“${project.name}” imported.`);
      await load();
    } catch (error) { onError(error, "The .wcu file could not be imported"); }
    finally { page.setSubtitle("Saved automatically"); }
  });

  // ---- crash recovery ---------------------------------------------------------------------------------
  async function checkRecovery() {
    let info;
    try { info = await api.projectSession(); } catch { return; }
    if (!info.recover || !info.project || session.project) return;
    const p = info.project;
    const old = info.session?.batch_id;
    $("recover").innerHTML = `<div class="pg-recover">
      <div><b>Toonix was not closed normally.</b>Recover “${escapeHtml(p.name)}” — last saved ${p.current_version ? when(p.updated_at) : "never"}${info.batch_alive ? " (the open chapter is still in memory: nothing is lost)" : ""}.</div>
      <button type="button" class="ap-btn primary" data-rec="yes">Recover session</button>
      <button type="button" class="ap-btn" data-rec="no">Not now</button></div>`;
    $("recover").onclick = async event => {
      const choice = event.target.closest("[data-rec]")?.dataset.rec;
      if (!choice) return;
      $("recover").innerHTML = "";
      if (choice === "yes") await openProject(p.id, { recoverFrom: old });
      else api.closeProjectSession().catch(() => {});
    };
  }

  return {
    open() { page.open(); load(); },
    close: () => page.close(),
    checkRecovery,
    reload: load,
    learnSlot: page.body.querySelector('[data-g="learn"]'),   // "Learn to use Toonix" (onboarding.js)
    element: page.element,
  };
}
