// G2 (2026-11-25): the app's own tooltip on every button. Text from the tool registry (G4) or the button's title /
// aria-label, through t() (PT). Behaviour never changes: no click, focus or key is taken; Esc is not stopped.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const read = path => fs.readFileSync(new URL(path, import.meta.url), "utf8");
const html = read("../client/index.html");
const tips = read("../client/modules/tooltips.js");

test("started once at boot with the registry, right after the interface language", () => {
  // \s+ between lines: a Windows clone (autocrlf) has CRLF line ends
  assert.match(html, /startI18n\(\);[^\n]*\s+import \{ TOOLS \} from "\.\/modules\/tool-registry\.js";\s+import \{ createTooltips \} from "\.\/modules\/tooltips\.js";\s+createTooltips\(\{ tools: TOOLS \}\);/);
});

test("timing and input: ~500 ms on hover, at once between buttons and on keyboard focus, never on touch", () => {
  assert.match(tips, /const DELAY = 500;/);
  assert.match(tips, /if \(event\.pointerType !== "mouse" && event\.pointerType !== "pen"\) return;/);
  assert.match(tips, /performance\.now\(\) - lastHidden < 300 \? 0 : DELAY/);
  assert.match(tips, /el\.matches\(":focus-visible"\)/);
});

test("no double tooltip, nothing taken from the page", () => {
  assert.match(tips, /stashed = \{ el, title: el\.getAttribute\("title"\) \}; el\.removeAttribute\("title"\);/, "native title set aside while hovered");
  assert.match(tips, /if \(stashed && !stashed\.el\.hasAttribute\("title"\)\) stashed\.el\.setAttribute\("title", stashed\.title\);/, "put back, unless the code set a new one");
  assert.match(tips, /document\.addEventListener\("keydown", event => \{ if \(event\.key === "Escape"\) hide\(\); \}, true\);/);
  assert.doesNotMatch(tips, /stopPropagation|stopImmediatePropagation|preventDefault/, "never takes a key or a click");
  assert.match(tips, /body\.textContent = data\.text;/, "text, never HTML (plugin titles too)");
  assert.doesNotMatch(tips.slice(tips.indexOf("function show")), /innerHTML/);
  assert.match(tips, /\(el\.closest\("dialog\[open\]"\) \|\| document\.body\)\.append\(tip\);/, "above modal dialogs");
  assert.match(tips, /setAttribute\("role", "tooltip"\)/);
});

test("minimalist look from the theme tokens (5 colours x 2 themes), rail tips beside the rail", () => {
  const css = tips.slice(tips.indexOf("const CSS = `"), tips.indexOf("`;"));
  assert.doesNotMatch(css, /#[0-9a-f]{3,8}\b/i, "no fixed colour");
  assert.match(css, /background: var\(--panel\); color: var\(--ink\); box-shadow: var\(--shadow-float\);/);
  assert.match(tips, /el\.closest\("\.tool-rail"\)/);
});
