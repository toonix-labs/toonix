// client/modules/dialog.js (E5a): answers, Esc, focus, Enter in the text field, keys kept inside, text never as HTML.
import test from "node:test";
import assert from "node:assert/strict";

class El {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.listeners = {}; this.attrs = {}; this.className = ""; this.textContent = ""; this.value = ""; }
  set innerHTML(_) { throw new Error("innerHTML must not be used: messages carry user data"); }
  append(...els) { for (const e of els) { e.parent = this; this.children.push(e); } }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  dispatch(type, event = {}) { const e = { type, target: this, stopPropagation() { this.stopped = true; }, preventDefault() {}, ...event }; for (const fn of this.listeners[type] || []) fn(e); return e; }
  click() { this.dispatch("click"); }
  focus() { globalThis.document.activeElement = this; }
  select() {}
  get isConnected() { return !this.removed; }
  remove() { this.removed = true; }
  all() { return this.children.flatMap(c => [c, ...c.all()]); }
  querySelector(sel) {
    const want = sel.split(",").map(s => s.trim());
    return this.all().find(e => want.some(w => { const [tag, cls] = w.split("."); return e.tagName === tag.toUpperCase() && (!cls || e.className === cls); })) || null;
  }
  // <dialog>
  showModal() { this.open = true; }
  close() { if (!this.open) return; this.open = false; this.dispatch("close"); }
}
globalThis.document = { createElement: tag => new El(tag), head: new El("head"), body: new El("body"), activeElement: null };
const { confirmDialog, promptDialog, chooseDialog } = await import("../client/modules/dialog.js");

const current = () => document.body.children.at(-1);
const buttons = d => d.all().filter(e => e.tagName === "BUTTON");
const texts = d => d.all().filter(e => e.tagName === "P").map(p => p.textContent);

test("danger confirm starts on Cancel and resolves true only on the action button", async () => {
  const opener = new El("button"); opener.focus();
  const answer = confirmDialog("Delete “<img src=x onerror=alert(1)>”?\n\nThis cannot be undone.", { ok: "Delete", danger: true });
  const d = current();
  assert.equal(d.tagName, "DIALOG"); assert.ok(d.open); assert.equal(d.attrs["data-no-i18n"], "");
  assert.deepEqual(texts(d), ["Delete “<img src=x onerror=alert(1)>”?", "This cannot be undone."]);   // text, two paragraphs
  const [cancel, ok] = buttons(d);
  assert.equal(document.activeElement, cancel);
  assert.equal(ok.className, "danger"); assert.equal(ok.textContent, "Delete");
  ok.click();
  assert.equal(await answer, true);
  assert.ok(d.removed); assert.equal(document.activeElement, opener);       // focus goes back
});

test("Esc (close without a choice) and Cancel both resolve false", async () => {
  const esc = confirmDialog("Continue?"); current().close();
  assert.equal(await esc, false);
  const cancel = confirmDialog("Continue?"); buttons(current())[0].click();
  assert.equal(await cancel, false);
});

test("plain confirm starts on the primary button", async () => {
  const answer = confirmDialog("Continue?");
  const [, ok] = buttons(current());
  assert.equal(ok.className, "primary"); assert.equal(document.activeElement, ok);
  ok.click(); assert.equal(await answer, true);
});

test("focusCancel starts on Cancel without the red button (consent questions)", async () => {
  const answer = confirmDialog("Send crops?", { ok: "Allow", focusCancel: true });
  const [cancel, ok] = buttons(current());
  assert.equal(document.activeElement, cancel);
  assert.equal(ok.className, "primary");
  ok.click(); assert.equal(await answer, true);
});

test("prompt returns the typed text on Enter, null on Cancel", async () => {
  const typed = promptDialog("Project name", "Chapter 1");
  const d = current(); const field = d.all().find(e => e.tagName === "INPUT");
  assert.equal(field.value, "Chapter 1"); assert.equal(document.activeElement, field);
  field.value = "Renamed";
  d.dispatch("keydown", { key: "Enter", target: field });
  assert.equal(await typed, "Renamed");
  const cancelled = promptDialog("Project name", "x"); buttons(current())[0].click();
  assert.equal(await cancelled, null);
});

test("keys pressed in the dialog do not reach global shortcuts", async () => {
  const answer = chooseDialog("Pick", [{ value: "a", label: "A", primary: true }, { value: "b", label: "B" }]);
  const d = current();
  const event = d.dispatch("keydown", { key: "b" });
  assert.ok(event.stopped);
  buttons(d)[1].click();
  assert.equal(await answer, "b");
});
