// Chapter review layout (2026-11-23): review bar outside the page, stage zoom drives the review (Fit = whole page),
// clear exit from Read chapter, Side by side works on cleaned pages, chapter report never spills over the panel foot.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const read = path => fs.readFileSync(new URL(path, import.meta.url), "utf8");
const html = read("../client/index.html");
const focus = read("../client/modules/focus-mode.js");
const workspace = read("../client/modules/workspace-app.js");
const reader = read("../client/modules/reader-tools.js");
const regions = read("../store/plugins/translation/regions-panel.js");
const pt = read("../client/modules/i18n-pt.js");

test("review bar is a stage bar, not floating over the page", () => {
  const bar = html.indexOf('class="batch-review-bar"'), viewport = html.indexOf('id="canvasViewport"');
  assert.ok(bar > 0 && bar < viewport, "review bar sits before the page viewport");
  assert.ok(!/batch-review-toolbar \{[^}]*position: sticky/.test(html), "no sticky floating toolbar");
  assert.ok(!html.includes("batchReviewSize"), "the second page-size slider is gone (the stage zoom drives the review)");
  assert.ok(!/focus-hidden \.batch-review-toolbar/.test(focus), "focus mode never hides the bar (it would leave a gap)");
});

test("stage zoom controls drive the review and Fit shows the whole page", () => {
  for (const id of ["fitButton", "zoomIn", "zoomOut"]) assert.match(html, new RegExp(`\\$\\("#${id}"\\)\\.addEventListener\\("click", \\(\\) => [^\\n]*inReview\\(\\)`));
  assert.match(html, /els\.zoomSlider\.addEventListener\("input", \(\) => \{ if \(inReview\(\)\)/);
  assert.match(html, /Math\.min\(colMax, \(h - caption\) \* nw \/ nh\)/, "fit = contain in width and height");
  assert.match(html, /new ResizeObserver\(\(\) => \{ if \(inReview\(\)\) layoutReview\(\)/, "window/panel resize re-fits");
  assert.match(html, /review-side-by-side:not\(\.review-readonly\) \.canvas-viewport[^{]*\{ padding-right: 206px/, "tools palette never covers the page");
});

test("Read chapter has a clear exit (button + Esc) that keeps the page being read", () => {
  assert.match(html, /batchReadingMode\.textContent = "Exit reading"/);
  assert.match(html, /function exitReading\(\) \{\s*const page = readingViewPage\(\);/);
  assert.match(html, /event\.key === "Escape"[^\n]*state\.batchLayoutMode === "reading"/);
  assert.match(reader, /key === "escape" && tool\) setTool\(tool\)/, "the palette lets Esc through when no tool is active");
  assert.equal(JSON.parse(`{${pt.match(/"Exit reading": "[^"]+"/)[0]}}`)["Exit reading"], "Sair da leitura");
});

test("Side by side: cleaner shows original | cleaned with tools; palette inside the left half", () => {
  assert.match(html, /function originalsOnly\(\) \{\s*return Boolean\(appSettings\?\.get\("cleanerOriginalsWithPlugins"\) && workspaces\?\.view === "plugins"\);/);
  assert.match(html, /entering && workspaces\?\.view === "split"\) \{\s*showBatchPreviewPage\(state\.batchPreviewIndex, "cleaned", "side-by-side"\)/);
  assert.match(workspace, /@media \(min-width: 851px\) \{ body:has\(> \.app\.ws-split\) \.reader-tools \{ right: calc\(50% \+ 14px\); \} \}/);
});

test("chapter report scrolls inside its area and its text is readable", () => {
  assert.match(regions, /\.rg-queue \{ display: flex; flex-direction: column; \}/, "normal flow (F2): no absolute/fixed parts");
  assert.match(regions, /\.rg-queue > \.rg-qlist \{ flex: 1 0 auto; min-height: 132px; \}/);
  assert.match(regions, /\.rg-queue \.rg-qhead \{[^}]*overflow-wrap: anywhere;/, "long titles and stats wrap");
  assert.match(regions, /\.rg-queue button, \.rg-foot button \{[^}]*white-space: normal;[^}]*line-height: 1\.4;/);
  assert.ok(!/\.rg-(queue|qhead|foot|summary)[^{]*\{[^}]*position: (absolute|fixed)/.test(regions), "report blocks never positioned out of flow");
  assert.match(regions, /\.rg-panel > \.rg-queue \{ flex: 1 0 auto;/, "the report is never squeezed below its content");
  assert.match(regions, /\.rg-panel \{[^}]*overflow-y: auto;/, "short windows: the panel scrolls");
  assert.match(regions, /\.rg-queue \.rg-qhead small \{[^}]*font-size: var\(--font-size-meta, 11px\)/);
});

// ---- F2 (2026-11-23): page navigation, cleaner interface, Side by side sync ----------------------------------------
const settings = read("../client/modules/settings.js");
const settingsPage = read("../client/modules/settings-page.js");
const bridge = read("../client/modules/cleaner-bridge.js");
const host = read("../client/modules/plugin-host.js");
const typesetter = read("../store/plugins/translation/typesetter.js");
const plugin = read("../store/plugins/translation/index.js");

test("page navigation: arrow icons, and optional click on the image that never fights a tool", () => {
  for (const id of ["batchPreviousPage", "batchNextPage"]) assert.match(html, new RegExp(`id="${id}" class="batch-action nav-arrow"[^>]*>[\\s\\S]{0,120}<svg class="icon"`));
  assert.match(settings, /pageNavigation: \{\s*default: "arrows",[\s\S]*?choices: \{ arrows: "Arrows", click: "Arrows \+ click on the image" \}/);
  assert.match(settingsPage, /client\("pageNavigation"\)/);
  assert.match(html, /if \(state\.tool !== null \|\| readerTools\.tool\) return;/, "an active tool keeps its clicks");
  assert.match(html, /Math\.hypot\(event\.clientX - down\.x, event\.clientY - down\.y\) > 6\) return;/, "a drag never changes page");
  assert.match(html, /index < 0 \|\| index >= state\.batchPages\.length\) return false;/, "first/last page: stay");
});

test("cleaner interface: Classic and Text editor style share the same panels (only placement changes)", () => {
  assert.match(settings, /cleanerLayout: \{\s*default: "classic",[\s\S]*?choices: \{ classic: "Classic", dock: "Text editor style" \}/);
  assert.match(settingsPage, /client\("cleanerLayout"\)/);
  assert.equal((html.match(/id="cleanButton"/g) || []).length, 1, "one clean button: no second interface copy");
  assert.equal((html.match(/class="sidebar left-sidebar"/g) || []).length, 1);
  assert.match(html, /body\[data-clean-ui="dock"\] \.app:not\(\.ws-split\) > \.layout[^{]*\{\s*grid-template-columns: 56px minmax\(360px, 1fr\) var\(--right-w, 268px\);/, "G1c: the tool rail, then page and dock");
  assert.match(html, /if \(key === "cleanerLayout"\) applyCleanerLayout\(\);/, "switches live, nothing reloads");
});

test("Side by side: a saved cleaner edit refreshes only that page in the Translation pane (and its text-free copy)", () => {
  assert.match(bridge, /imageEdited\(batchId, pages\) \{/);
  assert.match(bridge, /onImageEdited\(fn\) \{ editListeners\.add\(fn\);/);
  assert.match(host, /onImageEdited\(fn\) \{\s*if \(!cleaner\.onImageEdited\) return \(\) => \{\};/);
  for (const name of ["restoreBatchPage", "reconstructBatchPage", "undoBatchPage", "redoBatchPage", "paintBatchPage", "recleanPage"]) assert.ok(html.includes(`"${name}"`), name);
  assert.match(html, /api\.spanEdit = async \(id, op, body\) => \{ const result = await spanEdit\(id, op, body\); cleanerBridge\.imageEdited\(id, result\?\.pages \|\| \[\]\);/);
  assert.match(plugin, /ctx\.cleaner\?\.onImageEdited\?\.\(\(\{ batchId, pages \}\) => \{/, "old apps without the event keep working");
  assert.match(typesetter, /pageImageChanged\(number\) \{[\s\S]*?if \(base\) URL\.revokeObjectURL\(base\);[\s\S]*?renderPage\(number\);/);
});


// ---- F2 corrections (2026-11-23): free-area click, ← → keys, one shared page step ------------------------------------
test("page navigation: free side areas and the ← → keys share one page step; typing and tools are left alone", () => {
  assert.equal((html.match(/function stepPage\(step\)/g) || []).length, 1, "one page step for click and keyboard");
  assert.match(html, /const page = under\.map\(el => el\.closest\?\.\(at\.editing \? "#canvasSurface" : "#batchPreviewImage, #batchCompareView img"\)\)\.find\(Boolean\);\s*if \(!page && !under\.includes\(els\.canvasViewport\)\) return;/,
    "outside the image the work area thirds count");
  assert.match(html, /if \(under\.some\(el => el\.closest\?\.\(NAV_SKIP\)\)\) return;/, "never on a control");
  assert.match(html, /event\.stopImmediatePropagation\(\);\s*stepPage\(step\);/, "a side click does not also toggle the focus mode");
  assert.match(html, /\(event\.key === "ArrowLeft" \|\| event\.key === "ArrowRight"\) && plain && !event\.shiftKey\s*&& !\(event\.target instanceof HTMLTextAreaElement\) && !document\.querySelector\("dialog\[open\]"\)\s*&& \["main", "split"\]\.includes\(workspaces\?\.view\) && pageNavContext\(\)/);
  assert.match(html, /state\.aiBusy \|\| state\.drawing\) return null;/, "never mid-stroke");
});

test("plugin version moves on when its code changes (an installed copy with the same number is never updated)", () => {
  const manifest = JSON.parse(read("../store/plugins/translation/plugin.json"));
  const catalog = read("../store/catalog.json");
  assert.notEqual(manifest.version, "1.19.4", "1.19.4 is installed in dev setups without the Side by side sync");
  assert.ok(catalog.includes(`"version": "${manifest.version}"`));
});
