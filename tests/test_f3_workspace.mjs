// F3 (2026-11-24): collapsible progress bars and upload area, Side by side keeps the page being translated, every
// cleaner edit (repairs included) reaches the Translation pane, movable/lockable tools palette.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const read = path => fs.readFileSync(new URL(path, import.meta.url), "utf8");
const html = read("../client/index.html");
const reader = read("../client/modules/reader-tools.js");
const collapsible = read("../client/modules/collapsible.js");
const pluginIndex = read("../store/plugins/translation/index.js");
const pane = read("../store/plugins/translation/translation-pane.js");
const pt = read("../client/modules/i18n-pt.js");

// Minimal browser stand-ins: the bridge only needs a <style> element and window listeners.
globalThis.document ??= { createElement: () => ({}), head: { append() {} } };
globalThis.window ??= { addEventListener() {} };
globalThis.requestAnimationFrame ??= fn => setTimeout(fn, 0);
globalThis.cancelAnimationFrame ??= id => clearTimeout(id);
const { createCleanerBridge } = await import("../client/modules/cleaner-bridge.js");

test("hidden cleaner records the plugin's page instead of moving; shown, it moves", async () => {
  let visible = false;
  const followed = [], shown = [];
  const bridge = createCleanerBridge({
    getBatchId: () => "b", getPage: () => 1, findImages: () => [],
    isVisible: () => visible, showPage: async (page, at) => { shown.push([page, at]); },
    followHidden: (page, at) => followed.push([page, at]),
  });
  assert.equal(await bridge.showPage(34, 0.4), false);
  assert.deepEqual(followed, [[34, 0.4]]);
  assert.deepEqual(shown, []);
  visible = true;
  assert.equal(await bridge.showPage(35, 0), true);
  assert.deepEqual(shown, [[35, 0]]);
  assert.equal(followed.length, 1);
});

test("Translation screen -> Side by side opens the cleaner on the translated page", () => {
  assert.match(html, /followHidden\(page, at\) \{\s*if \(workspaces\?\.view !== "plugins"/, "only the Translation screen moves the hidden cleaner");
  assert.match(html, /state\.batchPreviewIndex = page - 1;\s*state\.followAt/);
  assert.match(html, /showBatchPreviewPage\(state\.batchPreviewIndex, "cleaned", "side-by-side"\)\.then\(place\)/);
  assert.match(pluginIndex, /if \(p\) ctx\.cleaner\.showPage\(p\.page, p\.at\);/, "the plugin reports its page even with the cleaner hidden");
  assert.match(pluginIndex, /alignTo\(now\.page\)/, "coming from the cleaner, the pane opens on its page");
  assert.match(pane, /if \(changed && anchor\) self\.goTo\(anchor\.page, anchor\.at\)/, "a width change keeps the same page in the pane");
});

test("Side by side: repairs are saved by themselves, so the Translation pane shows them", () => {
  assert.match(html, /autoSaveRepairs: \(\) => workspaces\?\.view === "split"/);
  assert.match(reader, /if \(autoSaveRepairs\(\)\) \{ clearTimeout\(repairTimer\); repairTimer = setTimeout\(\(\) => saveAll\(\{ quiet: true \}\), 600\); \}/);
  for (const name of ["restoreBatchPage", "reconstructBatchPage", "undoBatchPage", "redoBatchPage", "paintBatchPage", "recleanPage"]) {
    assert.ok(html.includes(`"${name}"`), `${name} still tells the plugins which page changed`);
  }
});

test("progress bars and upload area collapse without stopping anything", () => {
  for (const id of ["batchPanel", "progressPanel", "uploadArea"]) assert.match(html, new RegExp(`createCollapsible\\(\\{ target: \\$\\("#${id}"\\)`));
  assert.ok(!/\b(cancel|abort)\w*\(|\bapi\./i.test(collapsible.replace(/\/\*[\s\S]*?\*\//, "")), "collapsing never cancels a job nor calls the server");
  assert.match(collapsible, /sessionStorage/, "kept for the work session");
  assert.match(html, /els\.canvasViewport\.addEventListener\("drop", handleDrop\)/, "drag and drop on the work area still works collapsed");
  for (const key of ["Show chapter progress", "Hide chapter progress", "Show upload area", "Hide upload area"]) assert.ok(pt.includes(`"${key}"`), key);
});

test("tools palette: locked by default, dragged only by its title, kept inside the page area", () => {
  assert.match(reader, /let moved = null, locked = true;/);
  assert.match(reader, /if \(locked \|\| event\.button !== 0 \|\| !event\.target\.closest\("\.rt-head"\) \|\| event\.target\.closest\("button"\)\) return;/);
  assert.match(reader, /Math\.min\(Math\.max\(0, moved\.x\), Math\.max\(0, r\.width - w\)\)/, "clamped to the page area");
  assert.match(reader, /\.rt-head \{[^}]*user-select: none/, "dragging the title never selects the page text");
  for (const key of ["Lock the tools panel in place", "Unlock: drag the title to move the panel (double-click puts it back)"]) assert.ok(pt.includes(`"${key}"`), key);
});
