import test from "node:test";
import assert from "node:assert/strict";

// Minimal DOM surface used by createProjectsHome() and createAppPage(). This loads the
// production module and drives its actual delegated click listener without a browser.
class FakeElement {
  constructor(tagName = "div") {
    this.tagName = tagName.toUpperCase();
    this.dataset = {};
    this.listeners = new Map();
    this.children = [];
    this.classList = { add() {}, remove() {} };
  }

  setAttribute() {}
  append(...children) { this.children.push(...children); }
  addEventListener(type, listener) { this.listeners.set(type, listener); }
  focus() {}
  click() {}
  set innerHTML(value) { this._innerHTML = value; }
  get innerHTML() { return this._innerHTML || ""; }
  querySelector(selector) {
    if (!this._queries) this._queries = new Map();
    if (!this._queries.has(selector)) this._queries.set(selector, new FakeElement());
    return this._queries.get(selector);
  }
  closest(selector) {
    if (selector.includes("data-g=\"new\"") && this.dataset.g === "new") return this;
    if (selector.includes("data-g=\"new2\"") && this.dataset.g === "new2") return this;
    return null;
  }
}

function installDom() {
  const head = new FakeElement("head");
  globalThis.document = {
    head,
    createElement: tag => new FakeElement(tag),
  };
  globalThis.HTMLSelectElement = class HTMLSelectElement {};
  const root = new FakeElement("main");
  return { root };
}

async function clickNewProject({ createResult, promptResult = "Regression project" }) {
  const { root } = installDom();
  const { createProjectsHome } = await import("../client/modules/projects-home.js");
  const calls = { openCleaner: 0, toast: 0, errors: [] };
  createProjectsHome({
    root,
    api: {},
    session: { create: async () => createResult, project: null },
    toast: () => { calls.toast++; },
    onError: error => calls.errors.push(error),
    onBack() {},
    openCleaner: () => { calls.openCleaner++; },
    dialogs: { prompt: async () => promptResult, confirm: async () => true },
  });

  const page = root.children.at(-1);
  const body = page.querySelector(".ap-inner");
  const click = body.listeners.get("click");
  assert.equal(typeof click, "function", "projects page registered its click listener");
  await click({ target: Object.assign(new FakeElement("button"), { dataset: { g: "new" } }) });
  return calls;
}

test("cancelled project creation does not open cleaner or show success", async () => {
  const calls = await clickNewProject({ createResult: null });
  assert.equal(calls.openCleaner, 0);
  assert.equal(calls.toast, 0);
  assert.deepEqual(calls.errors, []);
});

test("successful project creation opens cleaner and shows success", async () => {
  const calls = await clickNewProject({ createResult: { id: "synthetic-project" } });
  assert.equal(calls.openCleaner, 1);
  assert.equal(calls.toast, 1);
  assert.deepEqual(calls.errors, []);
});
