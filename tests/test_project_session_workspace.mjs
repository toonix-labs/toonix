import test from "node:test";
import assert from "node:assert/strict";

class FakeElement {
  constructor(tagName = "div") {
    this.tagName = tagName.toUpperCase();
    this.dataset = {};
    this.listeners = new Map();
    this.children = [];
    this.queries = new Map();
    this.classList = {
      add() {}, remove() {}, toggle() {},
    };
  }
  setAttribute() {}
  append(...elements) { this.children.push(...elements); }
  before() {}
  addEventListener(type, listener) { this.listeners.set(type, listener); }
  focus() {}
  remove() { this.removed = true; }
  querySelector(selector) {
    if (!this.queries.has(selector)) this.queries.set(selector, new FakeElement());
    return this.queries.get(selector);
  }
  querySelectorAll() { return []; }
}

class FakeStorage {
  #values = new Map();
  failReads = false;
  failWrites = false;
  failAfterWrites = null;
  failDeletesAfter = null;
  get length() { return this.#values.size; }
  key(index) { return [...this.#values.keys()][index] ?? null; }
  getItem(key) {
    if (this.failReads) throw new Error("synthetic localStorage read blocked");
    return this.#values.get(String(key)) ?? null;
  }
  setItem(key, value) {
    if (this.failWrites) throw new Error("synthetic localStorage quota exceeded");
    if (this.failAfterWrites !== null) {
      if (this.failAfterWrites === 0) {
        this.failAfterWrites = null;
        throw new Error("synthetic localStorage write failed mid-discard");
      }
      this.failAfterWrites--;
    }
    this.#values.set(String(key), String(value));
  }
  removeItem(key) {
    if (this.failDeletesAfter !== null) {
      if (this.failDeletesAfter === 0) {
        this.failDeletesAfter = null;
        throw new Error("synthetic localStorage removal failed mid-discard");
      }
      this.failDeletesAfter--;
    }
    this.#values.delete(String(key));
  }
  clear() { this.#values.clear(); }
}

function installDom() {
  const body = new FakeElement("body");
  globalThis.document = { body, head: new FakeElement("head"), createElement: tag => new FakeElement(tag) };
  globalThis.window = { addEventListener() {} };
  globalThis.localStorage = new FakeStorage();
  return body;
}

const { createProjectSession } = await import("../client/modules/project-session.js");
const { createWorkspace } = await import("../client/modules/workspace.js");
const { createProjectsHome } = await import("../client/modules/projects-home.js");

function harness({ saveFailure = false } = {}) {
  const body = installDom();
  const calls = { saves: [], toasts: [], errors: [], closed: 0, creates: [], restores: [], deletes: [], confirms: 0, opens: 0 };
  const control = { busy: false, gate: null, saveError: null, cleanerBatch: null };   // regression hooks (audit M13d)
  const projects = new Map([[
    "project-1",
    { id: "project-1", name: "Synthetic", current_version: 1, updated_at: 100 },
  ]]);
  const persisted = new Map();
  const versions = new Map([["project-1", new Map([[1, { local: { "toonix-text-{batch}": "saved" }, view: { page: 1 } }]])]]);
  let activeBatchId = "batch-1";
  let version = 1;
  const api = {
    async createProject(name) {
      calls.creates.push(name);
      const project = { id: `project-created-${name}`, name, current_version: 0, updated_at: 0 };
      projects.set(project.id, project);
      return { ...project };
    },
    async touchProjectSession() {},
    async openProject(id) {
      calls.opens++;
      const project = projects.get(id);
      return {
        project: { ...project },
        batch: { id: activeBatchId },
        client: persisted.get(id) || { local: { "toonix-text-{batch}": "saved" }, view: { page: 1 } },
        chapter_name: "Synthetic",
      };
    },
    async saveProject(id, payload) {
      calls.saves.push({ id, payload });
      if (saveFailure) throw new Error("synthetic save failure");
      if (control.saveError) throw control.saveError;
      if (control.gate) await control.gate;
      version++;
      const project = { ...projects.get(id), current_version: version, updated_at: 100 + version };
      projects.set(id, project);
      persisted.set(id, structuredClone(payload.client));
      if (!versions.has(id)) versions.set(id, new Map());
      versions.get(id).set(version, structuredClone(payload.client));
      return { project, saved: true, version };
    },
    async projects() { return [...projects.values()].map(project => ({ ...project, versions: project.current_version, pages: 2 })); },
    async restoreProjectVersion(id, requestedVersion) {
      calls.restores.push({ id, requestedVersion });
      const oldState = versions.get(id)?.get(requestedVersion);
      if (!oldState) throw new Error("synthetic version not found");
      persisted.set(id, structuredClone(oldState));
      activeBatchId = `batch-restored-${calls.restores.length}`;
      version++;
      const project = { ...projects.get(id), current_version: version, updated_at: 100 + version };
      projects.set(id, project);
      versions.get(id).set(version, structuredClone(oldState));
      return { project };
    },
    async deleteProject(id) { calls.deletes.push(id); projects.delete(id); persisted.delete(id); versions.delete(id); },
    async projectVersions(id) { return [...(versions.get(id) || new Map()).keys()].map(v => ({ version: v, saved_at: 100 + v })); },
  };
  const settings = { get: key => key === "autosave" ? false : 60, onChange() {} };
  const insertBefore = new FakeElement("button");
  const session = createProjectSession({
    api, settings, toast: message => calls.toasts.push(message),
    onError: (...args) => calls.errors.push(args), insertBefore,
    getBatchId: () => control.cleanerBatch || session.project?.batch_id || null,   // cleanerBatch: chapter shown, not linked
    getChapterName: () => "Synthetic",
    getView: () => ({ page: 1 }),
    isChapterBusy: () => control.busy,
    openChapter: async () => {}, closeChapter: () => { calls.closed++; },
  });
  const root = new FakeElement("main");
  const workspace = createWorkspace({
    root, initial: "main", beforeViewChange: () => session.beforeLeave(),
  });
  workspace.register({ name: "screen", activeIn: ["main", "plugins"], start() {}, stop() {} });
  return { api, body, calls, control, persisted, projects, root, session, workspace };
}

function clickTarget({ g = null, restore = null, act = null, id = "project-1" } = {}) {
  const card = { dataset: { id } };
  const restoreButton = restore === null ? null : { dataset: { id, restore: String(restore) } };
  const actionButton = act === null ? null : { dataset: { id, act }, closest: selector => selector === "[data-id]" ? card : null };
  return {
    closest(selector) {
      if (selector === "[data-pend]") return null;
      if (selector === '[data-g="new"], [data-g="new2"]' && g) return { dataset: { g } };
      if (selector === '[data-g="import"]') return null;
      if (selector === "[data-restore]") return restoreButton;
      if (selector === "[data-act]") return actionButton;
      return null;
    },
  };
}

async function createHome(h, { promptValue = "Synthetic new", confirmValue = true } = {}) {
  let openedCleaner = 0;
  const home = createProjectsHome({
    root: h.root, api: h.api, session: h.session,
    toast: message => h.calls.toasts.push(message),
    onError: (...args) => h.calls.errors.push(args), onBack() {},
    openCleaner: () => { openedCleaner++; },
    dialogs: { prompt: async () => promptValue, confirm: async () => { h.calls.confirms++; return confirmValue; } },
  });
  home.open();
  await new Promise(resolve => setImmediate(resolve));
  return { home, openedCleaner: () => openedCleaner, click: target => h.root.children.at(-1).querySelector(".ap-inner").listeners.get("click")({ target }) };
}

async function openDirtyProject(h) {
  assert.equal(await h.session.open("project-1"), true);
  localStorage.setItem("toonix-text-batch-1", "unsaved edit");
  assert.equal(h.session.hasUnsavedChanges(), true);
}

async function startWorkspace(h) {
  await h.workspace.start();
  assert.equal(h.workspace.view, "main");
}

async function waitForWorkspaceGuard() {
  await new Promise(resolve => setImmediate(resolve));
}

function leaveDialogCount(body) {
  return body.children.filter(child => child.className === "ps-leave-backdrop" && !child.removed).length;
}

function choose(body, choice) {
  const backdrop = body.children.find(child => child.className === "ps-leave-backdrop" && !child.removed);
  assert.ok(backdrop, "unsaved changes dialog is present");
  backdrop.listeners.get("click")({ target: { closest: selector => selector === "[data-leave]" ? { dataset: { leave: choice } } : null } });
}

function pressEscape(body) {
  const backdrop = body.children.find(child => child.className === "ps-leave-backdrop" && !child.removed);
  assert.ok(backdrop, "unsaved changes dialog is present");
  backdrop.listeners.get("keydown")({ key: "Escape", preventDefault() {} });
}

test("createProjectSession creates a project and leaves no active project on a fresh create", async () => {
  const h = harness();
  const created = await h.session.create("Fresh");
  assert.equal(created.id, "project-created-Fresh");
  assert.equal(h.session.project.id, created.id);
  assert.equal(h.session.hasUnsavedChanges(), false);
  assert.equal(h.calls.closed, 1);
});

test("workspace save-before-navigation persists edits and switches view", async () => {
  const h = harness();
  await openDirtyProject(h);
  await startWorkspace(h);
  const transition = h.workspace.setView("plugins");
  await waitForWorkspaceGuard();
  assert.equal(leaveDialogCount(h.body), 1);
  choose(h.body, "save");
  await transition;
  assert.equal(h.workspace.view, "plugins");
  assert.equal(h.calls.saves.length, 1);
  assert.equal(h.persisted.get("project-1").local["toonix-text-{batch}"], "unsaved edit");
  assert.equal(h.session.hasUnsavedChanges(), false);
});

test("discard restores the persisted local state and permits navigation without saving", async () => {
  const h = harness();
  await openDirtyProject(h);
  await startWorkspace(h);
  const transition = h.workspace.setView("plugins");
  await waitForWorkspaceGuard();
  choose(h.body, "discard");
  await transition;
  assert.equal(h.workspace.view, "plugins");
  assert.equal(localStorage.getItem("toonix-text-batch-1"), "saved");
  assert.equal(h.calls.saves.length, 0);
  assert.equal(h.session.hasUnsavedChanges(), false);
});

test("cancel and Escape keep the current workspace view and dirty data", async () => {
  for (const dismiss of [body => choose(body, "cancel"), pressEscape]) {
    const h = harness();
    await openDirtyProject(h);
    await startWorkspace(h);
    const transition = h.workspace.setView("plugins");
    await waitForWorkspaceGuard();
    dismiss(h.body);
    await transition;
    assert.equal(h.workspace.view, "main");
    assert.equal(localStorage.getItem("toonix-text-batch-1"), "unsaved edit");
    assert.equal(h.session.hasUnsavedChanges(), true);
    assert.equal(h.calls.saves.length, 0);
  }
});

test("failed save prevents navigation and preserves pending edits", async () => {
  const h = harness({ saveFailure: true });
  await openDirtyProject(h);
  await startWorkspace(h);
  const transition = h.workspace.setView("plugins");
  await waitForWorkspaceGuard();
  choose(h.body, "save");
  await transition;
  assert.equal(h.workspace.view, "main");
  assert.equal(h.session.hasUnsavedChanges(), true);
  assert.equal(localStorage.getItem("toonix-text-batch-1"), "unsaved edit");
  assert.equal(h.calls.saves.length, 1);
  assert.equal(h.calls.errors.length, 1);
});

test("concurrent beforeLeave calls share a single confirmation dialog", async () => {
  const h = harness();
  await openDirtyProject(h);
  const first = h.session.beforeLeave();
  const second = h.session.beforeLeave();
  assert.equal(leaveDialogCount(h.body), 1);
  choose(h.body, "cancel");
  assert.deepEqual(await Promise.all([first, second]), [false, false]);
  assert.equal(leaveDialogCount(h.body), 0);
});

test("saved project data remains consistent when the project is reopened", async () => {
  const h = harness();
  await openDirtyProject(h);
  const leave = h.session.beforeLeave();
  choose(h.body, "save");
  assert.equal(await leave, true);
  assert.equal(await h.session.open("project-1"), true);
  assert.equal(localStorage.getItem("toonix-text-batch-1"), "unsaved edit");
  assert.equal(h.session.project.current_version, 2);
});

test("snapshot comparison is stable when persisted and local keys enumerate in different orders", async () => {
  const h = harness();
  h.persisted.set("project-1", {
    local: {
      "toonix-alpha-{batch}": "alpha",
      "toonix-zeta-{batch}": "zeta",
    },
    view: { page: 1 },
  });
  localStorage.setItem("toonix-zeta-batch-1", "zeta");
  localStorage.setItem("toonix-alpha-batch-1", "alpha");

  assert.equal(await h.session.open("project-1"), true);
  assert.equal(h.session.hasUnsavedChanges(), false);
  localStorage.setItem("toonix-alpha-batch-1", "changed");
  assert.equal(h.session.hasUnsavedChanges(), true);
});

test("cancelling new project with dirty active work creates nothing and shows one leave prompt", async () => {
  const h = harness();
  await openDirtyProject(h);
  const ui = await createHome(h);
  const previousToastCount = h.calls.toasts.length;
  const previousOpenCount = h.calls.opens;
  await ui.click(clickTarget({ g: "new" }));
  await waitForWorkspaceGuard();
  assert.equal(leaveDialogCount(h.body), 1);
  choose(h.body, "cancel");
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(leaveDialogCount(h.body), 0);
  assert.equal(h.calls.creates.length, 0);
  assert.equal(h.calls.opens, previousOpenCount);
  assert.equal(ui.openedCleaner(), 0);
  assert.equal(h.calls.toasts.length, previousToastCount);
  assert.equal(h.session.project.id, "project-1");
  assert.equal(h.session.hasUnsavedChanges(), true);
});

test("restoring the active project honors cancel and save choices while keeping it active", async () => {
  const h = harness();
  await openDirtyProject(h);
  const ui = await createHome(h);

  const cancelledRestore = ui.click(clickTarget({ restore: 1 }));
  await waitForWorkspaceGuard();
  assert.equal(leaveDialogCount(h.body), 1);
  choose(h.body, "cancel");
  await cancelledRestore;
  assert.equal(h.calls.confirms, 1);                 // the action is confirmed first, then the leave prompt
  assert.equal(h.calls.restores.length, 0);
  assert.equal(h.session.project.id, "project-1");
  assert.equal(h.session.hasUnsavedChanges(), true);

  const savedRestore = ui.click(clickTarget({ restore: 1 }));
  await waitForWorkspaceGuard();
  assert.equal(leaveDialogCount(h.body), 1);
  choose(h.body, "save");
  await savedRestore;
  assert.equal(h.calls.confirms, 2);
  assert.equal(h.calls.saves.length, 1);
  assert.deepEqual(h.calls.restores, [{ id: "project-1", requestedVersion: 1 }]);
  assert.equal(h.session.project.id, "project-1");
  assert.equal(h.session.project.current_version, 3);
  assert.equal(h.session.project.batch_id, "batch-restored-1");
  assert.equal(localStorage.getItem("toonix-text-batch-restored-1"), "saved");
  assert.equal(h.session.hasUnsavedChanges(), false);
  assert.deepEqual(h.calls.errors, []);
});

test("confirmed delete of the active project removes the session and closes its chapter", async () => {
  const h = harness();
  assert.equal(await h.session.open("project-1"), true);
  const ui = await createHome(h);
  await ui.click(clickTarget({ act: "delete" }));
  assert.equal(h.calls.confirms, 1);
  assert.deepEqual(h.calls.deletes, ["project-1"]);
  assert.equal(h.session.project, null);
  assert.equal(h.calls.closed, 1);
  assert.equal(h.projects.has("project-1"), false);
  assert.deepEqual(h.calls.errors, []);
});

test("blocked localStorage reads keep navigation safe and allow retry after recovery", async () => {
  const h = harness();
  await openDirtyProject(h);
  await startWorkspace(h);
  localStorage.failReads = true;

  await h.workspace.setView("plugins");
  assert.equal(h.workspace.view, "main");
  assert.equal(h.session.project.id, "project-1");
  assert.equal(h.calls.errors.length, 1);
  assert.match(h.calls.errors[0][1], /Project changes could not be checked/);

  localStorage.failReads = false;
  const retry = h.workspace.setView("plugins");
  await waitForWorkspaceGuard();
  assert.equal(leaveDialogCount(h.body), 1);
  choose(h.body, "discard");
  await retry;
  assert.equal(h.workspace.view, "plugins");
  assert.equal(h.session.project.id, "project-1");
});

test("storage write failure during discard must block departure and surface the failure", async () => {
  const h = harness();
  await openDirtyProject(h);
  await startWorkspace(h);
  const transition = h.workspace.setView("plugins");
  await waitForWorkspaceGuard();
  assert.equal(leaveDialogCount(h.body), 1);
  localStorage.failWrites = true;
  choose(h.body, "discard");
  await transition;

  assert.equal(h.workspace.view, "main");
  assert.equal(h.session.project.id, "project-1");
  assert.equal(localStorage.getItem("toonix-text-batch-1"), "unsaved edit");
  assert.equal(h.session.hasUnsavedChanges(), true);
  assert.equal(h.calls.errors.length, 1);
  assert.match(h.calls.errors[0][1], /Project changes could not be discarded/);
});

test("partial storage write failure rolls back local values before blocking departure", async () => {
  const h = harness();
  h.persisted.set("project-1", {
    local: { "toonix-a-{batch}": "saved-a", "toonix-b-{batch}": "saved-b" },
    view: { page: 1 },
  });
  assert.equal(await h.session.open("project-1"), true);
  localStorage.setItem("toonix-a-batch-1", "edited-a");
  localStorage.setItem("toonix-b-batch-1", "edited-b");
  await startWorkspace(h);
  const transition = h.workspace.setView("plugins");
  await waitForWorkspaceGuard();
  localStorage.failAfterWrites = 1;
  choose(h.body, "discard");
  await transition;

  assert.equal(h.workspace.view, "main");
  assert.equal(localStorage.getItem("toonix-a-batch-1"), "edited-a");
  assert.equal(localStorage.getItem("toonix-b-batch-1"), "edited-b");
  assert.equal(h.session.hasUnsavedChanges(), true);
  assert.equal(h.calls.errors.length, 1);
});

test("partial storage removal failure restores removed keys before blocking departure", async () => {
  const h = harness();
  assert.equal(await h.session.open("project-1"), true);
  localStorage.setItem("toonix-extra-a-batch-1", "edited-a");
  localStorage.setItem("toonix-extra-b-batch-1", "edited-b");
  await startWorkspace(h);
  const transition = h.workspace.setView("plugins");
  await waitForWorkspaceGuard();
  localStorage.failDeletesAfter = 1;
  choose(h.body, "discard");
  await transition;

  assert.equal(h.workspace.view, "main");
  assert.equal(localStorage.getItem("toonix-text-batch-1"), "saved");
  assert.equal(localStorage.getItem("toonix-extra-a-batch-1"), "edited-a");
  assert.equal(localStorage.getItem("toonix-extra-b-batch-1"), "edited-b");
  assert.equal(h.session.hasUnsavedChanges(), true);
  assert.equal(h.calls.errors.length, 1);
});

// ---- audit M13d regressions -------------------------------------------------------------------

function deferred() {
  let release;
  const promise = new Promise(resolve => { release = resolve; });
  return { promise, release };
}

test("an edit typed while a save is in flight stays unsaved (snapshot = payload sent)", async () => {
  const h = harness();
  await openDirtyProject(h);
  const gate = deferred();
  h.control.gate = gate.promise;
  const autosave = h.session.save("autosave");
  await waitForWorkspaceGuard();
  localStorage.setItem("toonix-text-batch-1", "typed during save");
  gate.release();
  await autosave;
  assert.equal(h.calls.saves[0].payload.client.local["toonix-text-{batch}"], "unsaved edit");
  assert.equal(h.session.hasUnsavedChanges(), true);
});

test("Save and continue waits for an in-flight autosave, then saves the latest edits", async () => {
  const h = harness();
  await openDirtyProject(h);
  const gate = deferred();
  h.control.gate = gate.promise;
  const autosave = h.session.save("autosave");
  await waitForWorkspaceGuard();
  localStorage.setItem("toonix-text-batch-1", "latest edit");
  const leave = h.session.beforeLeave();
  choose(h.body, "save");
  h.control.gate = null;
  gate.release();
  await autosave;
  assert.equal(await leave, true);
  assert.equal(h.calls.saves.length, 2);
  assert.equal(h.persisted.get("project-1").local["toonix-text-{batch}"], "latest edit");
  assert.equal(h.session.hasUnsavedChanges(), false);
});

test("Save and continue during a chapter cleanup blocks departure and says why", async () => {
  const h = harness();
  await openDirtyProject(h);
  h.control.busy = true;
  const leave = h.session.beforeLeave();
  choose(h.body, "save");
  assert.equal(await leave, false);
  assert.equal(h.calls.saves.length, 0);
  assert.match(h.calls.toasts.at(-1), /still being cleaned/);
  assert.equal(h.session.hasUnsavedChanges(), true);
});

test("Save and continue answered with HTTP 409 blocks departure and says why", async () => {
  for (const [code, message] of [["save_in_progress", /Another save/], ["job_not_ready", /still being cleaned/]]) {
    const h = harness();
    await openDirtyProject(h);
    h.control.saveError = Object.assign(new Error("synthetic 409"), { status: 409, code });
    const leave = h.session.beforeLeave();
    choose(h.body, "save");
    assert.equal(await leave, false);
    assert.match(h.calls.toasts.at(-1), message);
    assert.deepEqual(h.calls.errors, []);
    assert.equal(h.session.hasUnsavedChanges(), true);
  }
});

test("the app does not guard plain view switches with the leave-project prompt", async () => {
  const { readFile } = await import("node:fs/promises");
  const source = await readFile(new URL("../client/modules/workspace-app.js", import.meta.url), "utf8");
  // Cleaner / Plugins / Settings belong to the same project: only open/create/restore/delete leave it.
  assert.doesNotMatch(source, /beforeViewChange|beforeLeave/);
});

// ---- final audit M13d: stale snapshot and confirm-before-leave ---------------------------------

test("Discard after a new chapter's failed first save never writes the previous project's text into it", async () => {
  const h = harness();
  h.projects.get("project-1").pages = 2;                       // P already has a chapter: chapterCleaned makes Q
  h.persisted.set("project-1", { local: { "toonix-text-{batch}": "P text" }, view: { page: 1 } });
  assert.equal(await h.session.open("project-1"), true);       // P, chapter A (batch-1)
  assert.equal(localStorage.getItem("toonix-text-batch-1"), "P text");
  localStorage.setItem("toonix-text-batch-B", "B text");       // chapter B opened in the cleaner
  h.control.saveError = Object.assign(new Error("synthetic disk full"), { status: 500 });
  await h.session.chapterCleaned("batch-B", "B");              // project Q; its first save fails
  assert.notEqual(h.session.project.id, "project-1");
  assert.equal(h.session.hasUnsavedChanges(), false);           // baseline = B's own text, not P's and not "{}"
  localStorage.setItem("toonix-text-batch-B", "B edited after joining Q");
  const leave = h.session.beforeLeave();
  choose(h.body, "discard");
  await leave;
  assert.notEqual(localStorage.getItem("toonix-text-batch-B"), "P text");
  assert.equal(localStorage.getItem("toonix-text-batch-B"), "B text");   // B's own local text is preserved
  assert.equal(localStorage.getItem("toonix-text-batch-1"), "P text");   // P's own chapter untouched
});

test("chapterCleaned for the same project and chapter keeps the saved baseline", async () => {
  const h = harness();
  assert.equal(await h.session.open("project-1"), true);
  h.control.saveError = Object.assign(new Error("synthetic disk full"), { status: 500 });
  await h.session.chapterCleaned("batch-1", "Synthetic");
  assert.equal(h.session.project.id, "project-1");
  assert.equal(h.session.hasUnsavedChanges(), false);           // baseline not reset: nothing looks unsaved
});

test("cancelling the restore confirmation keeps edits and shows no leave prompt", async () => {
  const h = harness();
  await openDirtyProject(h);
  const ui = await createHome(h, { confirmValue: false });
  await ui.click(clickTarget({ restore: 1 }));
  await waitForWorkspaceGuard();
  assert.equal(h.calls.confirms, 1);
  assert.equal(leaveDialogCount(h.body), 0);
  assert.deepEqual(h.calls.restores, []);
  assert.equal(localStorage.getItem("toonix-text-batch-1"), "unsaved edit");
  assert.equal(h.session.hasUnsavedChanges(), true);
});

test("cancelling the delete confirmation keeps the project, its edits and shows no leave prompt", async () => {
  const h = harness();
  await openDirtyProject(h);
  const ui = await createHome(h, { confirmValue: false });
  await ui.click(clickTarget({ act: "delete" }));
  await waitForWorkspaceGuard();
  assert.equal(h.calls.confirms, 1);
  assert.equal(leaveDialogCount(h.body), 0);
  assert.deepEqual(h.calls.deletes, []);
  assert.equal(h.session.project.id, "project-1");
  assert.equal(localStorage.getItem("toonix-text-batch-1"), "unsaved edit");
  assert.equal(h.session.hasUnsavedChanges(), true);
});

test("confirmed delete with dirty edits asks before leaving; Cancel there keeps the project", async () => {
  const h = harness();
  await openDirtyProject(h);
  const ui = await createHome(h);
  const click = ui.click(clickTarget({ act: "delete" }));
  await waitForWorkspaceGuard();
  assert.equal(h.calls.confirms, 1);
  assert.equal(leaveDialogCount(h.body), 1);
  choose(h.body, "cancel");
  await click;
  assert.deepEqual(h.calls.deletes, []);
  assert.equal(h.session.project.id, "project-1");
  assert.equal(h.session.hasUnsavedChanges(), true);
});

// ---- final M13d fix: the project's own chapter (project.batch_id), never the chapter the cleaner shows ----

async function openProjectWithText(h, text = "P text") {
  h.projects.get("project-1").pages = 2;
  h.persisted.set("project-1", { local: { "toonix-text-{batch}": text }, view: { page: 1 } });
  assert.equal(await h.session.open("project-1"), true);       // P, chapter A = batch-1
}

test("a chapter shown without chapterCleaned (preview_unavailable) is never collected, saved or discarded into P", async () => {
  const h = harness();
  await openProjectWithText(h);
  h.control.cleanerBatch = "batch-C";                           // presentChapter(C) threw before chapterCleaned
  localStorage.setItem("toonix-text-batch-C", "C text");
  assert.equal(h.session.hasUnsavedChanges(), false);           // A is unchanged: no leave prompt
  assert.equal(await h.session.beforeLeave(), true);
  assert.equal(leaveDialogCount(h.body), 0);

  localStorage.setItem("toonix-text-batch-1", "A edited");      // a real edit of P's own chapter
  const leave = h.session.beforeLeave();
  choose(h.body, "discard");
  assert.equal(await leave, true);
  assert.equal(localStorage.getItem("toonix-text-batch-1"), "P text");   // A back to its saved text
  assert.equal(localStorage.getItem("toonix-text-batch-C"), "C text");   // C never receives P's text

  await h.session.save("manual");
  const { payload } = h.calls.saves.at(-1);
  assert.equal(payload.batch_id, "batch-1");                    // P is saved with its own chapter, never C
  assert.equal(payload.chapter_name, undefined);                // C's name never renames P's chapter
  assert.deepEqual(payload.client.local, { "toonix-text-{batch}": "P text" });
});

test("an autosave during presentChapter keeps P on its chapter; chapterCleaned then gives C its own project", async () => {
  const h = harness();
  await openProjectWithText(h);
  h.control.cleanerBatch = "batch-C";                           // presentChapter(C) is still awaiting
  localStorage.setItem("toonix-text-batch-C", "C text");
  await h.session.save("autosave");
  assert.equal(h.calls.saves.at(-1).id, "project-1");
  assert.equal(h.calls.saves.at(-1).payload.batch_id, "batch-1");
  assert.deepEqual(h.persisted.get("project-1").local, { "toonix-text-{batch}": "P text" });   // P never gets C data

  await h.session.chapterCleaned("batch-C", "C");               // presentChapter finished
  const q = h.calls.saves.at(-1);
  assert.notEqual(q.id, "project-1");
  assert.equal(q.payload.batch_id, "batch-C");
  assert.deepEqual(q.payload.client.local, { "toonix-text-{batch}": "C text" });
  assert.deepEqual(h.persisted.get("project-1").local, { "toonix-text-{batch}": "P text" });
});

test("normal save and discard in the same project still work after the fix", async () => {
  const h = harness();
  await openProjectWithText(h);
  localStorage.setItem("toonix-text-batch-1", "A edited");
  await h.session.save("manual");
  assert.equal(h.persisted.get("project-1").local["toonix-text-{batch}"], "A edited");
  assert.equal(h.calls.saves.at(-1).payload.chapter_name, "Synthetic");   // same chapter: name still sent
  assert.equal(h.session.hasUnsavedChanges(), false);
  localStorage.setItem("toonix-text-batch-1", "A edited twice");
  const leave = h.session.beforeLeave();
  choose(h.body, "discard");
  assert.equal(await leave, true);
  assert.equal(localStorage.getItem("toonix-text-batch-1"), "A edited");
});

// ---- Discard during an in-flight autosave (KNOWN_ISSUES, 2026-11-18) ------------------------------

test("Discard waits for an in-flight autosave: browser and server end with the same text", async () => {
  const h = harness();
  await openDirtyProject(h);
  const gate = deferred();
  h.control.gate = gate.promise;
  const autosave = h.session.save("autosave");
  await waitForWorkspaceGuard();
  const leave = h.session.beforeLeave();
  choose(h.body, "discard");
  gate.release();
  await autosave;
  assert.equal(await leave, true);
  const server = h.persisted.get("project-1").local["toonix-text-{batch}"];
  assert.equal(server, "unsaved edit");                     // the autosave reached the server first
  assert.equal(localStorage.getItem("toonix-text-batch-1"), server);
  assert.equal(h.session.hasUnsavedChanges(), false);
  assert.match(h.calls.toasts.at(-1), /already saved/i);
});

test("Discard after an in-flight autosave fails restores the last saved text", async () => {
  const h = harness();
  await openDirtyProject(h);
  const gate = deferred();
  h.control.gate = gate.promise;
  h.control.saveError = Object.assign(new Error("synthetic failure"), { status: 500 });
  const autosave = h.session.save("autosave");
  await waitForWorkspaceGuard();
  const leave = h.session.beforeLeave();
  choose(h.body, "discard");
  gate.release();
  await autosave;
  assert.equal(await leave, true);
  assert.equal(localStorage.getItem("toonix-text-batch-1"), "saved");
  assert.equal(h.persisted.has("project-1"), false);
  assert.equal(h.session.hasUnsavedChanges(), false);
});
