// G4 (2026-11-25): one registry of tools and shortcuts (client/modules/tool-registry.js) + the tools the Translation
// plugin declares (plugin.json "tools"). Data only: these tests tie every entry to the real buttons and key handlers,
// so a key or a button changed in the code without the registry (or the other way round) fails here.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { CATEGORIES, PLACES, TOOLS, allTools } from "../client/modules/tool-registry.js";
import { PT } from "../client/modules/i18n-pt.js";

const read = path => fs.readFileSync(new URL(path, import.meta.url), "utf8");
const html = read("../client/index.html");
const readerTools = read("../client/modules/reader-tools.js");
const workspace = read("../client/modules/workspace.js");
const session = read("../client/modules/project-session.js");
const regions = read("../store/plugins/translation/regions-panel.js");
const typesetter = read("../store/plugins/translation/typesetter.js");
const backend = read("../toonix/api/plugins.py");
const manifest = JSON.parse(read("../store/plugins/translation/plugin.json"));
const byId = Object.fromEntries(TOOLS.map(t => [t.id, t]));
const keyOf = (id, where) => byId[id]?.uses.find(u => u.where === where)?.key;

test("shape: unique ids, known places and categories, same lists as the server", () => {
  assert.equal(new Set(TOOLS.map(t => t.id)).size, TOOLS.length);
  const cats = CATEGORIES.map(c => c.id);
  for (const tool of [...TOOLS, ...manifest.tools]) {
    assert.ok(tool.name && tool.uses.length >= 1 && tool.uses.length <= 4, tool.id);
    for (const use of tool.uses) { assert.ok(PLACES.includes(use.where), `${tool.id}: ${use.where}`); assert.ok(cats.includes(use.category), `${tool.id}: ${use.category}`); }
    assert.equal(new Set(tool.uses.map(u => u.where)).size, tool.uses.length, `${tool.id}: one use per place`);
  }
  const tuple = name => backend.match(new RegExp(`${name} = \\(([^)]*)\\)`))[1].match(/"([^"]+)"/g).map(s => s.slice(1, -1));
  assert.deepEqual(tuple("TOOL_CATEGORIES"), cats);
  assert.deepEqual(tuple("TOOL_PLACES"), PLACES);
});

test("page tools: every rail button is in the registry with the key the editor really uses", () => {
  const buttons = [...html.matchAll(/data-tool="(\w+)" data-key="(\w)"/g)].map(m => [m[1], m[2]]);
  assert.equal(buttons.length, 6);
  const handler = Object.fromEntries([...html.match(/const shortcut = \{([^}]*)\}/)[1].matchAll(/(\w): "(\w+)"/g)].map(m => [m[2], m[1].toUpperCase()]));
  for (const [tool, key] of buttons) {
    assert.equal(keyOf(tool, "page"), key, `${tool}: registry key`);
    assert.equal(handler[tool], key, `${tool}: handler key`);
    assert.equal(byId[tool].target, `[data-tool="${tool}"]`);
  }
  assert.match(html, /event\.key\.toLowerCase\(\) === "m"\) \{ state\.showMask = !state\.showMask/); assert.equal(keyOf("mask", "page"), "M");
  assert.match(html, /else if \(event\.key === "Escape"\) setTool\(null\);/); assert.equal(keyOf("tool-off", "page"), "Esc");
  // the icon in the registry is the one the button draws (G3: every rail tool)
  for (const [tool] of buttons) {
    const svg = html.match(new RegExp(`data-tool="${tool}"[^>]*>\\s*<svg[^>]*>([\\s\\S]*?)</svg>`))[1];
    assert.deepEqual(byId[tool].icon, [...svg.matchAll(/<path d="([^"]+)"/g)].map(m => m[1]), `${tool}: icon`);
  }
});

test("chapter tools: the palette's tools and keys, one entry when page and chapter share a key", () => {
  const info = [...readerTools.match(/const TOOL_INFO = \{([\s\S]*?)\n\};/)[1].matchAll(/(\w+): \{ label: "([^"]+)", key: "(\w)", hint: "([^"]+)"/g)];
  assert.equal(info.length, 6);
  for (const [, tool, label, key, hint] of info) {
    assert.equal(keyOf(tool, "chapter"), key, `${tool}: registry key`);
    assert.match(readerTools, new RegExp(`key === "${key.toLowerCase()}"\\) setTool\\("${tool}"\\)`), `${tool}: handler`);
    assert.equal(byId[tool].uses.find(u => u.where === "chapter").text, hint, `${tool}: same text as the palette`);
    assert.equal(byId[tool].name === label || PT[byId[tool].name] !== undefined, true);
  }
  for (const id of ["hand", "repair", "ai", "picker"]) assert.deepEqual(byId[id].uses.map(u => u.where), ["page", "chapter"], `${id}: one entry, two places`);
});

test("app keys: screens, save, diagnostics, page arrows, zoom, Read chapter exit", () => {
  assert.match(workspace, /const SWITCHER_VIEWS = \["main", "plugins", "split"\];/);
  assert.match(workspace, /\["1", "2", "3"\]\.indexOf\(event\.key\)/);
  ["screen-cleaner", "screen-plugins", "screen-split"].forEach((id, i) => assert.equal(keyOf(id, "app"), `Alt+${i + 1}`));
  assert.match(session, /event\.key\.toLowerCase\(\) === "s" && project/); assert.equal(keyOf("save-project", "app"), "Ctrl+S");
  assert.match(html, /!event\.shiftKey \|\| event\.key\.toLowerCase\(\) !== "l"\) return;/); assert.equal(keyOf("diagnostics", "app"), "Ctrl+Shift+L");
  assert.match(html, /stepPage\(event\.key === "ArrowRight" \? 1 : -1\)/); assert.equal(keyOf("page-step", "review"), "←"); assert.equal(keyOf("page-step-next", "page"), "→");
  assert.match(html, /if \(!event\.ctrlKey \|\| !\(state\.image \|\| inReview\(\)\)\) return;/); assert.equal(keyOf("zoom", "page"), "Ctrl+wheel");
  assert.match(html, /event\.key === "Escape" && plain && state\.tool === null && state\.batchLayoutMode === "reading"/); assert.equal(keyOf("exit-reading", "review"), "Esc");
});

test("every target exists in the page; every name, text and category has its Portuguese", () => {
  for (const { id, target } of TOOLS.filter(t => t.target)) {
    const m = target.match(/^#(\w+)$/) || target.match(/^\[data-tool="(\w+)"\]$/);
    if (target.startsWith("[data-ws=")) assert.match(workspace, /data-ws="\$\{id\}"/, id);
    else assert.ok(m && (html.includes(`id="${m[1]}"`) || html.includes(`data-tool="${m[1]}"`)), `${id}: ${target}`);
  }
  const SAME = new Set(["Plugins"]);   // the same word in Portuguese
  const strings = [...CATEGORIES.map(c => c.name), ...[...TOOLS, ...manifest.tools].flatMap(t => [t.name, ...t.uses.map(u => u.text).filter(Boolean)])];
  for (const s of strings) assert.ok(PT[s] || SAME.has(s), `no PT: ${s}`);
});

test("Translation plugin: its tools carry the keys its panels really use; allTools prefixes them", () => {
  const key = id => manifest.tools.find(t => t.id === id).uses[0].key;
  assert.match(regions, /!\["\[", "\]"\]\.includes\(event\.key\)/);
  assert.match(regions, /if \(event\.altKey\) gotoPage\(\(page \|\| 0\) \+ delta\); else step\(delta\);/);
  assert.deepEqual(["previous-region", "next-region", "previous-page", "next-page"].map(key), ["[", "]", "Alt+[", "Alt+]"]);
  assert.match(typesetter, /if \(event\.key === "Delete" \|\| event\.key === "Backspace"\)/); assert.equal(key("delete-box"), "Del / Backspace");
  const all = allTools([{ id: "translation", tools: manifest.tools }]);
  assert.equal(all.length, TOOLS.length + manifest.tools.length);
  assert.ok(all.some(t => t.id === "translation:translate-page" && t.plugin === "translation"));
});
