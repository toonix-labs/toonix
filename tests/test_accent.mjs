// client/modules/accent.js: exactly five theme colours, purple by default, favicon follows the palette.
import test from "node:test";
import assert from "node:assert/strict";

const icon = { href: "favicon.svg" };
const root = { dataset: {} };
const palette = { purple: "#8b5cf6", blue: "#3b82f6", green: "#10b981", orange: "#f97316", pink: "#ec4899" };
globalThis.document = { documentElement: root, querySelector: sel => (sel.includes("image/svg+xml") ? icon : null) };
globalThis.getComputedStyle = el => ({ getPropertyValue: name => name === "--color-accent" ? palette[el.dataset.accent] : "#111111" });
const { ACCENTS, DEFAULT_ACCENT, applyAccent } = await import("../client/modules/accent.js");

test("exactly the five requested colours, purple first and default", () => {
  assert.deepEqual(Object.keys(ACCENTS), ["purple", "blue", "green", "orange", "pink"]);
  assert.equal(DEFAULT_ACCENT, "purple");
});

test("each colour sets <html data-accent> and recolours the tab logo", () => {
  for (const id of Object.keys(ACCENTS)) {
    assert.equal(applyAccent(id), id);
    assert.equal(root.dataset.accent, id);
    const svg = decodeURIComponent(icon.href.replace("data:image/svg+xml,", ""));
    assert.match(svg, new RegExp(`fill="${palette[id]}"`));
    assert.match(svg, />T\.</);                                  // same "T." mark as favicon.svg
  }
});

test("missing or unknown values fall back to purple", () => {
  for (const bad of [undefined, null, "", "red", "#ff0000", "__proto__", "toString"]) {
    assert.equal(applyAccent(bad), "purple");
    assert.equal(root.dataset.accent, "purple");
  }
});
