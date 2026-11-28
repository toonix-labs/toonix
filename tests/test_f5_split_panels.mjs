// F5 (2026-11-24): Side by side only, one button hides "Current page" + "AI cleanup" (left sidebar) and keeps the manual
// tools (right sidebar), which then take the whole column; no other screen changes.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const html = fs.readFileSync(new URL("../client/index.html", import.meta.url), "utf8");
const pt = fs.readFileSync(new URL("../client/modules/i18n-pt.js", import.meta.url), "utf8");
const SPLIT = '.app.ws-split > .layout:not(.review-reading-mode):not(.review-side-by-side)';

test("the button exists once, in the editor bar, and is shown only in Side by side with the cleaner panels", () => {
  assert.equal(html.split('id="splitPanelsToggle"').length, 2);
  assert.match(html, /\.split-panels-toggle \{ display: none;/);
  assert.ok(html.includes(`${SPLIT} .split-panels-toggle { display: inline-flex; }`));
});

test("hiding touches only the left sidebar, only in Side by side; the tools take the column", () => {
  const rules = html.split("\n").filter(line => line.includes('body[data-split-panels="hidden"]'));
  assert.ok(rules.length >= 2);
  for (const rule of rules) assert.ok(rule.includes(SPLIT), `scoped to Side by side: ${rule.trim()}`);
  assert.ok(rules.some(rule => rule.includes("> .left-sidebar { display: none; }")), "AI cleanup + Current page hidden");
  assert.ok(!rules.some(rule => /right-sidebar[^{]*\{[^}]*display: none/.test(rule)), "manual tools never hidden");
  assert.match(html, /grid-template-columns: 56px 190px minmax\(0, 1fr\); grid-template-areas: "rail right stage" "rail right stage";/, "the tool rail (G1c) stays");
});

test("state is a body attribute kept for the session, with PT labels", () => {
  assert.match(html, /document\.body\.dataset\.splitPanels = hidden \? "hidden" : "shown";/);
  assert.match(html, /sessionStorage\.setItem\(KEY, hidden \? "1" : "0"\)/);
  for (const key of ["Hide AI cleanup and Current page", "Show AI cleanup and Current page"]) assert.ok(pt.includes(`"${key}"`), key);
});
