/* The open project: autosave, save now (Ctrl+S), save on close, crash recovery hooks.
 *
 * What a project keeps (server: toonix/core/project_store.py, file format .wcu):
 *   - the chapter: original pages, cleaned/edited pages, text-free bases, cleaning options
 *   - the editor state: every localStorage entry tied to the chapter (typeset text boxes, OCR and
 *     translations of the Translation plugin, plugin data). Keys contain the chapter id, which
 *     changes when a project is reopened, so they are stored with "{batch}" in its place.
 *   - where you were: page index and screen
 *
 *   const session = createProjectSession({ api, settings, ... });
 *   session.open(id) · session.create(name) · session.saveNow() · session.chapterCleaned(batchId, name)
 */

import { t } from "./i18n.js";

const CSS = `
.ps-ind { flex: 0 0 auto; min-width: 0; display: inline-flex; align-items: center; gap: 7px; height: 30px; padding: 0 10px;
  border: 1px solid var(--color-chrome-border); border-radius: 3px; background: transparent; color: var(--color-chrome-muted); font: 600 11px/1 inherit; cursor: pointer;
  white-space: nowrap; overflow: hidden; }
.ps-ind:hover { border-color: var(--color-accent-line); color: var(--color-chrome-text); }
.ps-ind[hidden] { display: none; }
.ps-ind .ps-name { max-width: 200px; overflow: hidden; text-overflow: ellipsis; color: var(--color-chrome-text); }
.ps-ind .ps-state { font: 600 var(--font-size-meta)/1 var(--font-mono); color: var(--color-chrome-muted); }
.ps-ind::before { content: ""; flex: 0 0 auto; width: 7px; height: 7px; border-radius: 1px; background: var(--color-success-text); }
.ps-ind[data-state="saving"]::before { background: var(--color-warning); animation: ps-blink .8s steps(2) infinite; }
.ps-ind[data-state="dirty"]::before { background: var(--color-warning); }
.ps-ind[data-state="error"]::before { background: var(--color-danger); }
.ps-ind[data-state="off"]::before { background: var(--color-neutral); }
@keyframes ps-blink { 50% { opacity: .25; } }
@media (prefers-reduced-motion: reduce) { .ps-ind[data-state="saving"]::before { animation: none; } }
.ps-ind .ps-short { display: none; }
@media (max-width: 1680px) { .ps-ind .ps-name, .ps-ind .ps-long { display: none; } .ps-ind .ps-short { display: inline; } .ps-ind { padding: 0 8px; } }
@media (max-width: 1440px) {
  .ps-ind { display: none !important; }
  #projectsButton { position: relative; }
  #projectsButton[data-save]::after { content: ""; position: absolute; right: 4px; top: 4px; width: 6px; height: 6px; border-radius: 1px; background: var(--color-success-text); }
  #projectsButton[data-save="saving"]::after, #projectsButton[data-save="dirty"]::after { background: var(--color-warning); }
  #projectsButton[data-save="error"]::after { background: var(--color-danger); }
  #projectsButton[data-save="off"]::after { background: var(--color-neutral); }
}
@media (max-width: 1680px) { #projectsButton .ps-label { display: none; } #projectsButton { padding: 0 9px; } }
`;

const LEAVE_CSS = `
.ps-leave-backdrop { position: fixed; inset: 0; z-index: 1000; display: grid; place-items: center; padding: 20px;
  background: rgb(0 0 0 / .58); }
.ps-leave-dialog { width: min(100%, 460px); border: 1px solid var(--line); background: var(--panel); color: var(--ink);
  box-shadow: 0 18px 60px rgb(0 0 0 / .35); padding: 20px; }
.ps-leave-dialog h2 { margin: 0 0 9px; font-family: var(--font-display); font-size: var(--font-size-section); }
.ps-leave-dialog p { margin: 0; color: var(--muted); font-size: 12px; line-height: 1.5; }
.ps-leave-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; margin-top: 18px; }
.ps-leave-actions button { min-height: 31px; padding: 0 12px; border: 1px solid var(--line); border-radius: 3px; background: var(--paper);
  color: var(--ink); font: 650 11px/1 inherit; cursor: pointer; }
.ps-leave-actions button:hover { border-color: var(--color-accent-strong); }
.ps-leave-actions button.primary { background: var(--lime); border-color: var(--lime); color: var(--lime-ink); }
.ps-leave-actions button.danger:hover { border-color: #c8553d; color: #c8553d; }
`;

const MAX_KEEPALIVE_BODY = 60_000;    // browsers cap keepalive requests at 64 KB

export function createProjectSession({ api, settings, toast, onError, insertBefore, getBatchId, getChapterName,
                                       isChapterBusy = () => false, getView = () => ({}), openChapter, closeChapter,
                                       onChange = () => {} }) {
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);
  const leaveStyle = document.createElement("style");
  leaveStyle.textContent = LEAVE_CSS;
  document.head.append(leaveStyle);
  const indicator = document.createElement("button");
  indicator.type = "button";
  indicator.className = "ps-ind";
  indicator.hidden = true;
  indicator.innerHTML = '<span class="ps-name" data-no-i18n></span><span class="ps-state"><span class="ps-long"></span><span class="ps-short"></span></span>';
  insertBefore.before(indicator);

  let project = null;
  let saving = null;               // promise of the running save (never two at once)
  let lastSaved = 0;
  let failed = null;
  let timer = 0;
  let savedLocalSnapshot = "{}";
  let leavePrompt = null;

  const clock = t => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  function render(state, text) {
    indicator.hidden = !project;
    if (!project) { delete insertBefore.dataset.save; return; }
    insertBefore.dataset.save = state;
    indicator.dataset.state = state;
    indicator.querySelector(".ps-name").textContent = project.name;
    const short = state === "saving" ? "saving" : state === "error" ? "not saved"
      : lastSaved ? clock(lastSaved) : "unsaved";
    indicator.querySelector(".ps-long").textContent = text;
    indicator.querySelector(".ps-short").textContent = short;
    indicator.title = `${project.name}\n${text}\nClick or Ctrl+S to save now. Versions: Projects gallery.`;
    insertBefore.title = `Projects · open: ${project.name} — ${text}`;
  }
  function renderIdle() {
    if (!project) return render("off", "");
    if (failed) return render("error", failed);
    const auto = settings.get("autosave") ? "" : " · autosave off";
    render(settings.get("autosave") ? "saved" : "off", lastSaved ? `Saved ${clock(lastSaved)}${auto}` : `Not saved yet${auto}`);
  }

  // ---- editor state <-> project ----------------------------------------------------------------
  // The project's own chapter. The cleaner may briefly show another one (presentChapter before chapterCleaned,
  // or a preview_unavailable error): that chapter is never collected, saved or discarded into this project.
  const projectBatchId = () => project?.batch_id || null;
  const chapterNameFor = batchId => (batchId && getBatchId() === batchId ? getChapterName() : "") || undefined;

  function collect() {
    const batchId = projectBatchId();
    const local = {};
    if (batchId) {
      for (let i = 0; i < localStorage.length; i++) {
        const key = localStorage.key(i);
        if (key && key.includes(batchId)) local[key.split(batchId).join("{batch}")] = localStorage.getItem(key);
      }
    }
    return { local, view: getView() };
  }

  function localSnapshot(local = collect().local) {
    return JSON.stringify(Object.fromEntries(Object.entries(local).sort(([a], [b]) => a.localeCompare(b))));
  }

  function hasUnsavedChanges() {
    return Boolean(project) && localSnapshot() !== savedLocalSnapshot;
  }

  function discardLocalChanges() {
    const batchId = projectBatchId();
    if (!batchId) return true;
    const original = new Map();
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (key && key.includes(batchId)) original.set(key, localStorage.getItem(key));
    }
    const restored = new Set();
    const saved = savedLocalSnapshot ? JSON.parse(savedLocalSnapshot) : {};
    try {
      for (const [pattern, value] of Object.entries(saved)) {
        const key = pattern.split("{batch}").join(batchId);
        localStorage.setItem(key, value);
        restored.add(key);
      }
      for (let i = localStorage.length - 1; i >= 0; i--) {
        const key = localStorage.key(i);
        if (key && key.includes(batchId) && !restored.has(key)) localStorage.removeItem(key);
      }
      if (localSnapshot() !== savedLocalSnapshot) {
        throw new Error("The saved project state could not be restored in local storage.");
      }
      return true;
    } catch (error) {
      try {
        for (const [key, value] of original) localStorage.setItem(key, value);
        for (let i = localStorage.length - 1; i >= 0; i--) {
          const key = localStorage.key(i);
          if (key && key.includes(batchId) && !original.has(key)) localStorage.removeItem(key);
        }
      } catch (rollbackError) {
        error.rollbackError = rollbackError;
      }
      throw error;
    }
  }

  function askBeforeLeave() {
    return new Promise(resolve => {
      const backdrop = document.createElement("div");
      backdrop.className = "ps-leave-backdrop";
      backdrop.innerHTML = `<div class="ps-leave-dialog" role="dialog" aria-modal="true" aria-labelledby="ps-leave-title">
        <h2 id="ps-leave-title">${t("Unsaved project changes")}</h2>
        <p>${t("This project has changes that are not saved yet. What do you want to do?")}</p>
        <div class="ps-leave-actions">
          <button type="button" data-leave="cancel">${t("Cancel")}</button>
          <button type="button" class="danger" data-leave="discard">${t("Discard changes")}</button>
          <button type="button" class="primary" data-leave="save">${t("Save and continue")}</button>
        </div>
      </div>`;
      const finish = choice => { backdrop.remove(); resolve(choice); };
      backdrop.addEventListener("click", event => {
        const choice = event.target.closest("[data-leave]")?.dataset.leave;
        if (choice) finish(choice);
      });
      backdrop.addEventListener("keydown", event => {
        if (event.key === "Escape") { event.preventDefault(); finish("cancel"); }
      });
      document.body.append(backdrop);
      backdrop.querySelector('[data-leave="cancel"]').focus();
    });
  }

  async function beforeLeave() {
    let dirty;
    try { dirty = hasUnsavedChanges(); }
    catch (error) { onError(error, "Project changes could not be checked"); return false; }
    if (!dirty) return true;
    if (leavePrompt) return leavePrompt;
    leavePrompt = (async () => {
      const choice = await askBeforeLeave();
      if (choice === "cancel") return false;
      if (choice === "discard") {
        // An autosave in flight may store these edits on the server: wait, then discard back to what it saved.
        const baseline = savedLocalSnapshot;
        if (saving) await saving;
        if (savedLocalSnapshot !== baseline) toast("An autosave finished first: those changes were already saved.");
        try {
          discardLocalChanges();
        } catch (error) {
          onError(error, "Project changes could not be discarded");
          return false;
        }
        failed = null;
        renderIdle();
        return true;
      }
      if (saving) await saving;                 // an autosave in flight may predate the latest edits
      const result = await save("leave", { quiet: false });
      return result !== null && !hasUnsavedChanges();
    })().finally(() => { leavePrompt = null; });
    return leavePrompt;
  }

  function restoreLocal(client, batchId, recoverFrom = null) {
    if (!batchId) return;
    for (const [pattern, value] of Object.entries(client?.local || {})) {
      const key = pattern.split("{batch}").join(batchId);
      // Same chapter still alive (browser crash while the server kept running): this browser's copy
      // is newer than the save, keep it.
      if (localStorage.getItem(key) === null) {
        try { localStorage.setItem(key, value); } catch { /* quota */ }
      }
    }
    // Recovery after the server stopped: text typed after the last autosave is still in this
    // browser under the old chapter id; carry it over to the reopened chapter.
    if (recoverFrom && recoverFrom !== batchId) {
      for (let i = 0; i < localStorage.length; i++) {
        const key = localStorage.key(i);
        if (key && key.includes(recoverFrom)) {
          try { localStorage.setItem(key.split(recoverFrom).join(batchId), localStorage.getItem(key)); } catch { /* quota */ }
        }
      }
    }
  }

  // ---- saving ----------------------------------------------------------------------------------
  async function save(reason = "manual", { quiet = true } = {}) {
    if (!project) return null;
    if (saving) return saving;                    // one save at a time
    if (isChapterBusy()) {                        // a cleanup is running: saved when it finishes
      if (!quiet) toast("The chapter is still being cleaned: the project is saved when it finishes.");
      return null;
    }
    const id = project.id;
    saving = (async () => {
      render("saving", "Saving…");
      try {
        const batchId = projectBatchId();
        const client = collect();                 // edits typed while the request runs stay unsaved
        const result = await api.saveProject(id, {
          batch_id: batchId || undefined, chapter_name: chapterNameFor(batchId), client, reason,
        });
        if (project?.id === id) {
          project = { ...result.project, batch_id: project.batch_id };
          failed = null;
          lastSaved = result.project.updated_at;
          savedLocalSnapshot = localSnapshot(client.local);
          if (!quiet) toast(result.saved ? `Project saved (version ${result.version}).` : "Already saved: nothing changed.");
          onChange(project);
        }
        return result;
      } catch (error) {
        if (error?.status === 409) {                         // another save running, or chapter not finished yet
          if (!quiet) toast(error.code === "save_in_progress"
            ? "Another save of this project is running: try again in a moment."
            : "The chapter is still being cleaned: the project is saved when it finishes.");
          return null;
        }
        failed = error?.status === 404
          ? "Not saved: the chapter was closed by a server restart. Reopen the project."
          : `Not saved: ${error?.message || "error"}`;
        if (!quiet) onError(error, "Project not saved");
        return null;
      } finally {
        saving = null;
        renderIdle();
      }
    })();
    return saving;
  }

  function schedule() {
    clearInterval(timer);
    timer = 0;
    if (project && settings.get("autosave")) {
      const seconds = Math.max(15, Number(settings.get("autosaveInterval")) || 60);
      timer = setInterval(() => save("autosave"), seconds * 1000);
    }
    renderIdle();
  }
  settings.onChange(key => { if (key === "autosave" || key === "autosaveInterval") schedule(); });

  // Closing the tab or the window: last save + mark the session as cleanly closed.
  window.addEventListener("pagehide", () => {
    if (!project) return;
    const batchId = projectBatchId();
    const body = { batch_id: batchId || undefined, chapter_name: chapterNameFor(batchId), client: collect(), reason: "closed" };
    let payload = JSON.stringify(body);
    if (payload.length > MAX_KEEPALIVE_BODY) { delete body.client; payload = JSON.stringify(body); }   // pages still saved
    try {
      fetch(`/api/projects/${project.id}/save?close_session=true`, {
        method: "POST", keepalive: true, headers: { "Content-Type": "application/json" }, body: payload,
      });
    } catch { /* the autosave copy is used instead */ }
  });

  window.addEventListener("keydown", event => {
    if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === "s" && project) {
      event.preventDefault();
      save("manual", { quiet: false });
    }
  });
  indicator.addEventListener("click", () => {
    if (failed?.includes("Reopen")) { open(project.id); return; }
    save("manual", { quiet: false });
  });

  // ---- open / create / chapters ------------------------------------------------------------------
  async function open(projectId, { recoverFrom = null } = {}) {
    if (project && project.id !== projectId && !(await beforeLeave())) return false;
    if (isChapterBusy()) { toast("Wait for the chapter cleanup to finish (or cancel it) before opening another project."); return false; }
    const result = await api.openProject(projectId);
    project = { ...result.project, batch_id: result.batch?.id || null };
    failed = null;
    lastSaved = project.current_version ? project.updated_at : 0;
    if (result.batch) {
      restoreLocal(result.client, result.batch.id, recoverFrom);
      await openChapter(result.batch, { name: result.chapter_name || project.name, view: result.client?.view || {} });
    } else {
      closeChapter();
    }
    savedLocalSnapshot = result.batch ? localSnapshot(result.client?.local || {}) : "{}";
    schedule();
    onChange(project);
    return true;
  }

  async function create(name) {
    if (project && !(await beforeLeave())) return null;
    if (isChapterBusy()) { toast("Wait for the chapter cleanup to finish first."); return null; }
    const created = await api.createProject(name);
    project = created;
    failed = null;
    lastSaved = 0;
    savedLocalSnapshot = "{}";
    closeChapter();
    await api.touchProjectSession(created.id, null).catch(() => {});
    schedule();
    onChange(project);
    return created;
  }

  /** A chapter finished cleaning. It joins the open project if that project is still empty;
   *  otherwise (or with no project open) it becomes a new project, so it is autosaved at once. */
  async function chapterCleaned(batchId, name) {
    try {
      if (!project || (project.pages && project.batch_id !== batchId)) {
        project = await api.createProject(name || t("Untitled project"));
        toast(`Project “${project.name}” created. It is saved automatically.`);
      }
      const chapterChanged = project.batch_id !== batchId;
      project.batch_id = batchId;
      // Another project or chapter: the baseline becomes this chapter's own local state, never the previous
      // project's, so Discard can neither write foreign text into it nor wipe text it already had.
      if (chapterChanged) savedLocalSnapshot = localSnapshot(collect().local);
      schedule();
      await save("chapter cleaned");
    } catch (error) { onError(error, "The project could not be created"); }
  }

  return {
    open, create, chapterCleaned,
    saveNow: () => save("manual", { quiet: false }),
    save,
    hasUnsavedChanges,
    beforeLeave,
    /** The open project was renamed/deleted from the gallery. */
    updated(meta) { if (project && meta && meta.id === project.id) { project = { ...project, ...meta, batch_id: project.batch_id }; renderIdle(); onChange(project); } },
    removed(id) { if (project?.id === id) { closeChapter(); project = null; savedLocalSnapshot = "{}"; clearInterval(timer); renderIdle(); onChange(null); } },
    get project() { return project; },
  };
}
