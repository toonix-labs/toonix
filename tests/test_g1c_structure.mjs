// G1c (2026-11-24): three bands. Top bar 48 px, a 56 px rail with the page tools (the same buttons, moved, never
// duplicated), the page, one panel on the right, a 28 px status line. Review screens keep the page alone.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const read = path => fs.readFileSync(new URL(path, import.meta.url), "utf8");
const html = read("../client/index.html");
const workspace = read("../client/modules/workspace-app.js");
const appPage = read("../client/modules/app-page.js");

test("the six page tools live once, in the rail, with their keys and names", () => {
  assert.equal((html.match(/class="tool-grid"/g) || []).length, 1, "one tool grid: moved, not copied");
  const rail = html.slice(html.indexOf('<nav class="tool-rail"'), html.indexOf("</nav>", html.indexOf('<nav class="tool-rail"')));
  for (const tool of ["hand", "brush", "eraser", "repair", "ai", "picker"]) assert.ok(rail.includes(`data-tool="${tool}"`), tool);
  assert.match(html, /\.tool-rail \.tool-card > span \{ position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset\(50%\);/, "names kept for screen readers");
});

test("every cleaner layout places the rail; review screens hide it", () => {
  assert.match(html, /grid-template-areas: "rail stage left" "rail stage right";/, "Classic");
  assert.match(html, /grid-template-areas: "rail stage tabs" "rail stage dock";/, "Text editor style");
  assert.match(workspace, /grid-template-areas: "rail left stage" "rail right stage";/, "Side by side");
  assert.match(html, /grid-template-areas: "rail right stage" "rail right stage";/, "Side by side, panels hidden (F5)");
  assert.match(html, /\.layout:is\(\.review-side-by-side, \.review-reading-mode\) > \.tool-rail \{ display: none; \}/);
});

test("one bar height and a 28 px status line; the panel keeps its main action in view", () => {
  assert.match(workspace, /box-sizing: border-box; min-height: 48px; padding-block: 7px;/);
  assert.match(html, /\.stage-toolbar \{ height: 48px; flex: 0 0 48px;/);
  assert.match(appPage, /grid-template-rows: 48px minmax\(0, 1fr\)/);
  assert.match(html, /\.canvas-footer \{ height: 28px; overflow: hidden; white-space: nowrap;/);
  assert.match(html, /\.canvas-footer > button \{ flex: none; \}/);
  assert.match(html, /> \.left-sidebar #cleanButton \{ position: sticky; bottom: 0;/);
  assert.match(html, /> \.left-sidebar #cleanButton:disabled \{\s+opacity: 1;/, "sticky button stays opaque when disabled");
});

test("narrow side by side keeps the vertical rail in its 56 px column", () => {
  const narrow = html.slice(html.indexOf("@media (max-width: 850px)"));
  assert.match(narrow, /\.app\.ws-split \.tool-rail \{ grid-area: rail; display: flex; flex-direction: column;/);
  assert.match(narrow, /\.app\.ws-split \.tool-rail \.tool-grid \{ display: flex; flex-direction: column;/);
});
