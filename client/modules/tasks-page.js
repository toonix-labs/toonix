/* Tasks screen (M8b): every background task of this run from GET /api/tasks (M8a), refreshed on its own.
 *   In progress · Needs attention (interrupted, failed) · Finished
 * Actions are the ones the API already has: cancel a chapter / page / AutoPilot; Resume, Open and Discard a
 * chapter through the same flow as the Projects screen (`pending`). Downloads have no action (no API for it).
 * Polling: every 1.5 s while open, every 5 s while closed (top-bar counter only), none while the window is hidden.
 * Stored chapters (M13b): every chapter on disk with size and date; pick one or several and discard them after a
 * confirmation that says how much space is freed. Chapters of a project, being processed or open in the cleaner
 * cannot be picked (the server refuses them too). Loaded on open and after changes, not polled (it walks the disk). */
import { createAppPage } from "./app-page.js";
import { confirmDialog } from "./dialog.js";

const STYLE = `
.tk-banner { margin-bottom: 14px; padding: 10px 14px; border: 1px solid var(--line); border-left: 4px solid var(--color-danger); background: var(--panel); font-size: 12px; }
.tk-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px 16px; align-items: center; padding: 12px 14px;
  border-bottom: 1px solid var(--line); font-size: 12px; }
.tk-row:last-child { border-bottom: 0; }
.tk-title { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; }
.tk-title b { font-size: 12px; }
.tk-meta { color: var(--muted); font-size: 11px; }
.tk-state { display: inline-flex; align-items: center; gap: 5px; padding: 0; border: 0; color: var(--muted); font: 700 var(--font-size-meta)/14px var(--font-sans);
  white-space: nowrap; }
.tk-state[data-tone="run"] { border-color: var(--color-info); color: var(--color-info); }   /* states: semantic palette, never the theme colour */
.tk-state[data-tone="busy"] { border-color: var(--color-warning); color: var(--color-warning); }
.tk-state[data-tone="ok"] { color: var(--color-success-text); }   /* completed = success (DESIGN.md 2.5); the tone only picks the colour */
.tk-state[data-tone="pause"], .tk-state[data-tone="error"] { border-color: var(--color-danger); color: var(--color-danger); }
.tk-msg { margin-top: 4px; color: var(--muted); font-size: 11px; line-height: 1.45; overflow-wrap: anywhere; }
.tk-msg.error { color: var(--color-danger); }
.tk-state::before { content: ""; flex: 0 0 auto; width: 6px; height: 6px; border-radius: 50%; background: currentColor; }   /* dot + word (DESIGN.md 7.5) */
.tk-bar { grid-column: 1 / -1; height: 4px; background: var(--paper); border: 1px solid var(--line); }
.tk-bar span { display: block; height: 100%; background: var(--color-accent-line); transition: width .3s; }
.tk-acts { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 6px; }
.tk-acts button.danger:hover { border-color: var(--color-danger); color: var(--color-danger); }
.tk-empty { padding: 14px; color: var(--muted); font-size: 12px; }
.st-row { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 10px; align-items: center; padding: 9px 14px;
  border-bottom: 1px solid var(--line); font-size: 12px; }
.st-row input { margin: 0; }
.st-row.blocked { opacity: .7; }
.st-size { font: 600 11px/1 var(--font-mono); white-space: nowrap; }
.st-foot { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; padding: 10px 14px; font-size: 12px; }
.st-foot .tk-meta { margin-right: auto; }
.topbar .tasks-button { position: relative; width: 36px; padding: 0; justify-content: center; }
.topbar .tasks-button .tk-count { position: absolute; top: -5px; right: -5px; min-width: 16px; height: 16px; padding: 0 4px; border-radius: 8px;
  background: var(--lime); color: var(--lime-ink); font: 700 var(--font-size-meta)/16px var(--font-mono); text-align: center; }
`;

const ACTIVE = new Set(["waiting", "preparing", "running", "paused"]);
const ATTENTION = new Set(["recovery_needed", "failed"]);
const KIND = { chapter_clean: "Chapter cleaning", page_clean: "Page cleaning", autopilot: "AutoPilot",
               model_download: "Model download", update_download: "Update download" };
const STATE = { waiting: ["Waiting", "idle"], preparing: ["Preparing", "busy"], running: ["Running", "run"], paused: ["Paused", "pause"],
                done: ["Completed", "ok"], cancelled: ["Cancelled", "idle"], failed: ["Failed", "error"],
                recovery_needed: ["Interrupted", "error"] };
const OPEN_MS = 1500;
const CLOSED_MS = 5000;

const escapeHtml = text => String(text ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const shortId = id => String(id).slice(0, 8);

export function createTasksPage({ root, api, button = null, pending = null, getBatchId = () => null, toast, onError, onBack }) {
  const style = document.createElement("style");
  style.textContent = STYLE;
  document.head.append(style);
  const page = createAppPage({ root, id: "tasks", title: "Tasks", subtitle: "Background work of this session", onBack });
  page.body.innerHTML = `<div data-k="banner"></div><div data-k="list"><div class="ap-section"><div class="tk-empty">Loading…</div></div></div>
    <p class="ap-note">Downloads cannot be cancelled here. A chapter cancelled now keeps the pages already cleaned.</p>
    <div data-k="storage"></div>`;
  const $ = name => page.body.querySelector(`[data-k="${name}"]`);
  let tasks = [];
  let isOpen = false;
  let timer = 0;
  let loading = null;
  let busy = false;
  let rendered = "";
  const inCleaner = id => id === getBatchId() || !!pending?.isOpen?.(id);    // chapter or single page in the cleaner

  function title(task) {
    if (task.kind === "chapter_clean") {
      const progress = `${task.processed ?? 0}/${task.total ?? 0} pages`;
      return task.name ? `${task.name} · ${shortId(task.id)} · ${progress}` : `${progress} · ${shortId(task.id)}`;
    }
    if (task.kind === "autopilot") return `Chapter ${shortId(task.chapter)}`;
    if (task.kind === "model_download") return task.model;
    if (task.kind === "update_download") return `Version ${task.version}`;
    return shortId(task.id);
  }

  function actions(task, chapterBusy) {
    const act = (name, label, cls = "", attrs = "") =>
      `<button type="button" class="ap-btn ${cls}" data-act="${name}" data-id="${escapeHtml(task.id)}" ${attrs}>${label}</button>`;
    if (ACTIVE.has(task.state)) return ["chapter_clean", "page_clean", "autopilot"].includes(task.kind) ? act("cancel", "Cancel") : "";
    if (task.kind !== "chapter_clean" || !pending) return "";
    if (task.project_id) return '<span class="tk-meta">In a project: open it from Projects</span>';
    if (inCleaner(task.id)) return '<span class="tk-meta">Open in the cleaner</span>';
    // The cleaner follows one chapter at a time (same rule as the Projects screen).
    const wait = chapterBusy ? 'disabled title="Wait for the chapter being cleaned to finish"' : "";
    const resume = act("resume", "Resume", "primary", wait), open = act("open", "Open", "primary", wait);
    const discard = act("discard", "Discard", "danger", wait);
    if (task.state === "recovery_needed") return resume + discard;
    if (task.state === "done") return open + discard;
    return discard;                                     // failed / cancelled: only throwing it away is possible
  }

  function row(task, chapterBusy) {
    const [label, tone] = STATE[task.state] || [task.state, "idle"];
    const active = ACTIVE.has(task.state);
    const message = task.message === label ? ""                 // "Cancelled" twice says nothing new
      : task.message || (task.state === "failed" ? "The task failed without a message." : "");
    const note = task.state === "paused" ? "Cleaning is paused while the Plugins screen is open." : "";
    return `<div class="tk-row" data-task="${escapeHtml(task.id)}">
      <div><div class="tk-title"><b>${KIND[task.kind] || escapeHtml(task.kind)}</b><span class="tk-state" data-tone="${tone}">${label}</span>
        <span class="tk-meta">${escapeHtml(title(task))}</span></div>
        ${message ? `<div class="tk-msg${task.state === "failed" ? " error" : ""}">${escapeHtml(message)}</div>` : ""}
        ${note ? `<div class="tk-msg">${note}</div>` : ""}</div>
      <div class="tk-acts">${actions(task, chapterBusy)}</div>
      ${active ? `<div class="tk-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(task.progress * 100)}"><span style="width:${(task.progress * 100).toFixed(1)}%"></span></div>` : ""}
    </div>`;
  }

  function section(name, list, chapterBusy) {
    if (!list.length) return "";
    return `<section class="ap-section"><h3>${name}</h3>${list.map(task => row(task, chapterBusy)).join("")}</section>`;
  }

  function render() {
    const active = tasks.filter(task => ACTIVE.has(task.state));
    const attention = tasks.filter(task => ATTENTION.has(task.state));
    const finished = tasks.filter(task => !ACTIVE.has(task.state) && !ATTENTION.has(task.state));
    const chapterBusy = active.some(task => task.kind === "chapter_clean");
    const focused = document.activeElement?.closest?.("[data-act]");
    const keep = focused && page.body.contains(focused) ? `[data-act="${focused.dataset.act}"][data-id="${CSS.escape(focused.dataset.id)}"]` : null;
    const html = tasks.length
      ? section("In progress", active, chapterBusy) + section("Needs attention", attention, chapterBusy) + section("Finished", finished, chapterBusy)
      : '<div class="ap-section"><div class="tk-empty">No background tasks. Cleaning a chapter or a page, AutoPilot and downloads show up here.</div></div>';
    if (html === rendered) return;                      // nothing changed: keep the DOM (and its translation) as it is
    rendered = html;
    $("list").innerHTML = html;
    // A refresh must not steal keyboard focus; if the focused button is gone (task discarded), keep Esc working.
    if (keep) (page.body.querySelector(keep) || page.element.querySelector(".ap-back"))?.focus({ preventScroll: true });
    page.setSubtitle(active.length ? `${active.length} running` : "Nothing running");
  }

  function updateButton() {
    if (!button) return;
    const count = tasks.filter(task => ACTIVE.has(task.state)).length;
    let badge = button.querySelector(".tk-count");
    if (count && !badge) { badge = document.createElement("span"); badge.className = "tk-count"; button.append(badge); }
    if (badge) { if (count) badge.textContent = String(count); else badge.remove(); }
    button.title = count ? `Tasks: ${count} running` : "Tasks";
  }

  async function refresh() {
    loading ??= (async () => {
      try {
        tasks = (await api.tasks()).tasks || [];
        $("banner").innerHTML = "";
        if (isOpen && !busy) render();
      } catch (error) {
        if (isOpen) $("banner").innerHTML = `<div class="tk-banner"><b>Tasks could not be updated.</b>
          <div class="tk-msg">${escapeHtml(error.message)}</div><div class="tk-msg">Trying again automatically.</div></div>`;
      } finally { updateButton(); loading = null; }
    })();
    return loading;
  }

  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (!document.hidden) await refresh();
      schedule();
    }, isOpen ? OPEN_MS : CLOSED_MS);
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh().then(schedule); });

  const CONFIRM = { chapter_clean: "Cancel this chapter? The pages already cleaned are kept." };

  page.body.addEventListener("click", async event => {
    const target = event.target.closest("[data-act]");
    if (!target || target.disabled || busy) return;
    const task = tasks.find(item => item.id === target.dataset.id);
    if (!task) return;
    const action = target.dataset.act;
    if (action === "cancel" && CONFIRM[task.kind]) {
      if (!await confirmDialog(CONFIRM[task.kind], { ok: "Cancel task", cancel: "Keep running", danger: true })) return;
      // The list refreshes while the question is open: act only if the task is still listed and nothing else started.
      if (busy || !tasks.some(item => item.id === task.id)) return;
    }
    busy = true;
    target.disabled = true;
    try {
      if (action === "cancel") {
        if (task.kind === "chapter_clean") await api.cancelBatch(task.id);
        else if (task.kind === "page_clean") await api.cancel(task.id);
        else if (task.kind === "autopilot") await api.cancelAutopilot(task.chapter);
        toast("Cancel requested: the task stops at its next step.");
      } else if (action === "discard") {
        await pending.discard(task.id);                 // asks for confirmation and shows its own errors
      } else {
        await pending[action](task.id);                 // resume / open: switch to the cleaner and run there
      }
    } catch (error) {
      onError(error, action === "cancel" ? "The task could not be cancelled" : "The chapter could not be changed");
    } finally {
      busy = false;
      await refresh();
      if (isOpen) render();
      loadStorage();
    }
  });

  // ---- stored chapters (M13b) -------------------------------------------------------------------------
  const STATUS = { done: "Completed", interrupted: "Interrupted", failed: "Failed", cancelled: "Cancelled", queued: "Waiting", running: "Running" };
  const BLOCKED = { project: "In a project", processing: "Being processed", open: "Open in the cleaner" };
  const size = bytes => bytes >= 1 << 30 ? `${(bytes / (1 << 30)).toFixed(2)} GB` : `${(bytes / (1 << 20)).toFixed(1)} MB`;
  const when = s => (s ? new Date(s * 1000).toLocaleString([], { dateStyle: "short", timeStyle: "short" }) : "");
  let stored = [];
  const picked = new Set();
  const blockOf = c => c.blocked || (inCleaner(c.id) ? "open" : null);

  function renderStorage() {
    for (const id of [...picked]) if (!stored.some(c => c.id === id && !blockOf(c))) picked.delete(id);
    const free = stored.filter(c => !blockOf(c));
    const total = stored.reduce((sum, c) => sum + c.size_bytes, 0);
    const chosen = stored.filter(c => picked.has(c.id)).reduce((sum, c) => sum + c.size_bytes, 0);
    const rows = stored.map(c => {
      const block = blockOf(c);
      const name = c.name || (c.single_page ? "Single page" : `Chapter ${shortId(c.id)}`);
      return `<label class="st-row${block ? " blocked" : ""}">
        <input type="checkbox" data-pick="${escapeHtml(c.id)}" ${picked.has(c.id) ? "checked" : ""} ${block ? "disabled" : ""}>
        <div><div class="tk-title"><b>${escapeHtml(name)}</b><span class="tk-state">${STATUS[c.status] || escapeHtml(c.status)}</span>
          ${block ? `<span class="tk-meta">${BLOCKED[block]}</span>` : ""}</div>
          <div class="tk-meta">${c.total} pages · ${when(c.created_at)}</div></div>
        <span class="st-size">${size(c.size_bytes)}</span></label>`;
    }).join("");
    $("storage").innerHTML = `<section class="ap-section"><h3>Stored chapters</h3>
      <p class="tk-msg" style="padding:0 14px">Nothing here is deleted automatically: you choose what to discard. Chapters in a project are deleted with their project.</p>
      ${stored.length ? rows : '<div class="tk-empty">No stored chapters.</div>'}
      <div class="st-foot"><span class="tk-meta">${size(total)} on disk · ${size(free.reduce((s, c) => s + c.size_bytes, 0))} can be freed</span>
        <label><input type="checkbox" data-pick-all ${free.length && picked.size === free.length ? "checked" : ""} ${free.length ? "" : "disabled"}> Select all</label>
        <span aria-live="polite">${picked.size ? `${picked.size} selected · frees ${size(chosen)}` : "Nothing selected"}</span>
        <button type="button" class="ap-btn" data-st="refresh">Refresh</button>
        <button type="button" class="ap-btn danger" data-st="discard" ${picked.size ? "" : "disabled"}>Discard selected</button></div></section>`;
  }

  async function loadStorage() {
    try {
      const data = await api.chapterStorage();
      stored = data.chapters || [];
      renderStorage();
    } catch (error) {
      $("storage").innerHTML = `<section class="ap-section"><h3>Stored chapters</h3><div class="tk-empty">Chapters could not be listed. ${escapeHtml(error.message)}</div></section>`;
    }
  }

  $("storage").addEventListener("change", event => {
    const box = event.target;
    if (box.dataset.pick) box.checked ? picked.add(box.dataset.pick) : picked.delete(box.dataset.pick);
    else if (box.hasAttribute("data-pick-all")) {
      picked.clear();
      if (box.checked) stored.filter(c => !blockOf(c)).forEach(c => picked.add(c.id));
    } else return;
    renderStorage();
  });

  $("storage").addEventListener("click", async event => {
    const button = event.target.closest("[data-st]");
    if (!button || button.disabled || busy) return;
    if (button.dataset.st === "refresh") { await loadStorage(); return; }
    const ids = [...picked];
    const freed = stored.filter(c => picked.has(c.id)).reduce((sum, c) => sum + c.size_bytes, 0);
    if (!ids.length || !await confirmDialog(`Discard ${ids.length} chapter(s)? ${size(freed)} will be freed.\n\nTheir pages, edits and undo history are deleted from Toonix. Projects are not affected. This cannot be undone.`,
      { ok: "Discard", danger: true })) return;
    // The storage list may have changed while the question was open: discard only chapters still listed.
    const still = ids.filter(id => stored.some(c => c.id === id));
    if (busy || !still.length) return;
    busy = true;
    button.disabled = true;
    try {
      const result = await api.discardBatches(still);
      toast(`${result.discarded.length} chapter(s) discarded · ${size(result.freed_bytes)} freed`);
      picked.clear();
      pending?.discarded?.(result.discarded);
    } catch (error) {
      onError(error, "The chapters could not be discarded");
      const gone = error.details?.discarded;
      if (gone?.length) pending?.discarded?.(gone);
    } finally {
      busy = false;
      await Promise.all([loadStorage(), refresh()]);
      if (isOpen) render();
    }
  });

  refresh().then(schedule);
  return {
    element: page.element,
    open() { isOpen = true; page.open(); render(); refresh().then(schedule); loadStorage(); },
    close() { isOpen = false; page.close(); schedule(); },
    refresh,
  };
}
