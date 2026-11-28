// F4 (2026-11-24): the cleaner tools palette and the editor keys belong to the editor; the app's Layout menu also
// arranges the Translation plugin (dock width, interface size) and no plugin button is cut off.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const read = path => fs.readFileSync(new URL(path, import.meta.url), "utf8");
const html = read("../client/index.html");
const reader = read("../client/modules/reader-tools.js");
const layout = read("../client/modules/layout-controls.js");
const pane = read("../store/plugins/translation/translation-pane.js");
const manifest = JSON.parse(read("../store/plugins/translation/plugin.json"));

test("palette shows only while the page area is on screen, and keeps tool, place and lock when hidden", () => {
  assert.match(reader, /const onScreen = \(\) => Boolean\(area\?\.getClientRects\(\)\.length\);/);
  assert.match(reader, /const on = enabled && onScreen\(\);/);
  assert.match(reader, /new ResizeObserver\(\(\) => \{ showPalette\(\); place\(\); \}\)\.observe\(area\)/, "re-checked when the area is hidden/shown");
  const body = reader.slice(reader.indexOf("function showPalette()"), reader.indexOf("if (area) new ResizeObserver"));
  assert.ok(!/setTool|moved =|locked =|actions\.length/.test(body), "hiding never resets the tool, place, lock or undo history");
  assert.match(reader, /if \(!enabled \|\| palette\.hidden \|\| event\.target instanceof HTMLInputElement/, "palette keys only in the editor");
});

test("editor keys do nothing on Settings, Store, Projects, Tasks or Plugins", () => {
  assert.match(html, /if \(workspaces && !\["main", "split"\]\.includes\(workspaces\.view\)\) return;\s*const plain/);
});

test("Translation plugin follows the Layout menu and never cuts its buttons", () => {
  assert.match(pane, /grid-template-columns: minmax\(0, 1fr\) min\(var\(--right-w, 264px\), 50%\)/, "Right panel = dock width");
  assert.match(pane, /\.tr-head, \.tr-dock \{ zoom: var\(--ui-zoom, 1\); \}/, "Interface size = bar and dock");
  assert.ok(!/\.tr-strip[^{]*\{[^}]*zoom/.test(pane), "the pages are never zoomed (box positions stay exact)");
  assert.match(pane, /\.tr-head \{ display: flex; flex-wrap: wrap;/);
  assert.ok(!/\.tr-head \{[^}]*overflow: hidden/.test(pane), "no hidden overflow on the bar");
  assert.match(pane, /grid-template-rows: auto minmax\(0, 1fr\)/, "the bar grows when it wraps");
  assert.match(layout, /\.progress-panel, \.pa-bar \{ zoom: var\(--ui-zoom, 1\); \}/, "plugin area tab bar follows the interface size");
  assert.notEqual(manifest.version, "1.19.6", "plugin code changed: new version, or installed copies are never updated");
});
