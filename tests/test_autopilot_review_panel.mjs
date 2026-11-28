import test from "node:test";
import assert from "node:assert/strict";

class El {
  constructor() { this.dataset = {}; this.listeners = {}; this.innerHTML = ""; this.children = []; }
  setAttribute() {}
  append(...els) { this.children.push(...els); }
  prepend() {}
  addEventListener(type, fn) { this.listeners[type] = fn; }
}
globalThis.document = { createElement: () => new El(), head: new El() };
const { createAutopilotPanel } = await import("../client/modules/autopilot-panel.js");

// a click on a button the panel rendered: the fake target answers closest("[data-ap]") with itself
const click = (box, data) => box.listeners.click({ target: { dataset: data, closest: () => ({ dataset: data }) } });
const tick = () => new Promise(resolve => setTimeout(resolve, 0));

function state(reviewed = []) {
  const pages = [1, 2, 3, 4].map(page => ({ page, level: page === 1 ? "approved" : "attention", issues: page === 1 ? [] : ["x"],
    ...(reviewed.includes(page) ? { reviewed: true } : {}) }));
  return { status: "done", pages: { 1: {}, 2: {}, 3: {}, 4: {} }, progress: { pages: 4 },
    inspection: { pages, counts: { approved: 1, critical: 0, attention: 3, warning: 0, reviewed: reviewed.length },
      to_review: [2, 3, 4].filter(n => !reviewed.includes(n)) } };
}

test("review mode: next page walks the pages to review, mark reviewed takes a page off the list", async () => {
  const opened = [], sent = [];
  const panel = new El();
  const api = {
    autopilot: async () => state(),
    reviewAutopilotPage: async (id, page, reviewed) => { sent.push([id, page, reviewed]); return state([page]); },
  };
  const ui = createAutopilotPanel({ api, panel, actions: new El(), openPage: index => opened.push(index + 1) });
  ui.chapterReady("b1");
  await tick();
  const box = panel.children[0];                        // the panel appends its box to the chapter panel
  assert.match(box.innerHTML, /Next page to review/);
  assert.match(box.innerHTML, /Mark reviewed/);

  click(box, { ap: "next" }); click(box, { ap: "next" }); click(box, { ap: "next" }); click(box, { ap: "next" });
  assert.deepEqual(opened, [2, 3, 4, 2]);               // wraps around after the last page
  click(box, { ap: "open", page: "3" }); click(box, { ap: "next" });
  assert.deepEqual(opened.slice(-2), [3, 4]);           // goes on from the page opened by hand

  click(box, { ap: "review", page: "3", reviewed: "1" });
  await tick();
  assert.deepEqual(sent, [["b1", 3, true]]);
  assert.match(box.innerHTML, /Reviewed: 1/);
  assert.match(box.innerHTML, /Undo review/);
  click(box, { ap: "next" }); click(box, { ap: "next" });
  assert.deepEqual(opened.slice(-2), [2, 4]);           // from page 4 it wraps to 2, then skips the reviewed page 3
});
