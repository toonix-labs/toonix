// G1d (2026-11-25): the Translation plugin wears the minimalist skin. The three translate buttons are the same elements
// and handlers, moved into one "Translate" menu (the bar's one solid action); the bar is 48 px; no all-caps labels.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const read = path => fs.readFileSync(new URL(path, import.meta.url), "utf8");
const index = read("../store/plugins/translation/index.js");
const pane = read("../store/plugins/translation/translation-pane.js");
const regions = read("../store/plugins/translation/regions-panel.js");

test("one Translate menu holds the same three buttons and handlers", () => {
  assert.match(index, /menu\.lastElementChild\.append\(whole, again, quick\);/, "moved, not recreated");
  assert.equal((index.match(/document\.createElement\("button"\)/g) || []).length, 4, "whole, again, quick, sync: no new buttons");
  assert.match(index, /whole\.addEventListener\("click", \(\) => \{ pane\.selectTab\("ocr"\); ocr\.translateChapter\(\); \}\);/);
  assert.match(index, /again\.addEventListener\("click", \(\) => \{ pane\.selectTab\("ocr"\); ocr\.retranslateChapter\(\); \}\);/);
  assert.match(index, /quick\.addEventListener\("click", \(\) => \{ pane\.selectTab\("ocr"\); ocr\.translateNow\(\); \}\);/);
  assert.match(index, /head\.insertBefore\(sync, menu\);/, "Sync stays before the menu");
  assert.match(index, /if \(event\.key !== "Escape" \|\| !menu\.open\) return;/, "Escape closes the menu");
  assert.match(index, /document\.addEventListener\("pointerdown", outside, true\);/, "capture: the cleaner canvas stops its pointer events");
  assert.match(index, /document\.addEventListener\("keydown", escape, true\);/, "even with the focus elsewhere");
  assert.match(index, /list\.getBoundingClientRect\(\)\.right > innerWidth\) \{ list\.style\.left = "auto"; list\.style\.right = "0"; \}/, "never off screen");
  assert.match(index, /document\.removeEventListener\("pointerdown", outside, true\); document\.removeEventListener\("keydown", escape, true\);/, "dispose drops both listeners");
});

test("menu look: solid summary, plain rows; bar 48 px; no all-caps", async () => {
  assert.match(pane, /\.tr-translate > summary \{[^}]*background: var\(--color-accent, var\(--lime\)\);/);
  assert.match(pane, /\.tr-head \.tr-menu button \{[^}]*background: transparent;/);
  assert.match(pane, /min-height: 48px;/);
  for (const [name, src] of [["translation-pane", pane], ["regions-panel", regions]]) assert.doesNotMatch(src, /text-transform: uppercase/, name);
  const { PT } = await import("../client/modules/i18n-pt.js");
  assert.equal(PT["Translate"], "Traduzir");
  assert.ok(PT["Translate the page in view or the whole chapter"]);
  // status heads of the Regions tab: plain case, every one in PT ("N REGIONS" was caps and untranslated)
  assert.doesNotMatch(regions, /setLang\("\w+", "[A-Z]{3,}"/);
  for (const head of ["Detection", "Cleaning", "Model", "Chapter", "Error", "1 region"]) assert.ok(PT[head], head);
  const { PT_PATTERNS } = await import("../client/modules/i18n-pt.js");
  const tr = s => { const p = PT_PATTERNS.find(([re]) => re.test(s)); return p && s.replace(p[0], p[1]); };
  assert.equal(tr("12 regions"), "12 regiões");
});
