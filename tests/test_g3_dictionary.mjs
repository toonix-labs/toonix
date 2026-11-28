// G3 (2026-11-25): Settings → Tool dictionary. Read only: it lists the registry (G4) and the installed plugins' tools,
// by category, with a search. Plugin text goes in as text. Same minimalist look (tokens, 5 colours x 2 themes).
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { CATEGORIES, TOOLS } from "../client/modules/tool-registry.js";
import { PT } from "../client/modules/i18n-pt.js";

const read = path => fs.readFileSync(new URL(path, import.meta.url), "utf8");
const settings = read("../client/modules/settings-page.js");
const dict = read("../client/modules/tool-dictionary.js");

test("a Settings category of its own, refreshed when opened (plugins may change)", () => {
  assert.match(settings, /\["plugins", "Plugins"\], \["dictionary", "Tool dictionary"\]\];/);
  assert.match(settings, /<div data-cat="dictionary"><div data-dict><\/div><\/div>/);
  assert.match(settings, /const dictionary = createToolDictionary\(\{ host: q\("\[data-dict\]"\), api \}\);/);
  assert.match(settings, /if \(id === "dictionary"\) dictionary\?\.refresh\(\);/);
});

test("lists app + plugin tools by category, one entry with every situation, search over the shown words", () => {
  assert.match(dict, /render\(allTools\(plugins\), pluginNames\)/);
  assert.match(dict, /p\.enabled !== false && !p\.error/, "only plugins that run");
  assert.match(dict, /tools\.filter\(tool => tool\.uses\[0\]\.category === category\.id\)/);
  assert.match(dict, /for \(const use of tool\.uses\)/);
  assert.match(dict, /normalize\("NFD"\)/, "search ignores accents (regiao finds região)");
  assert.match(dict, /words\.every\(w => text\.includes\(w\)\)/);
  for (const c of CATEGORIES) assert.ok(TOOLS.some(t => t.uses[0].category === c.id) || ["regions", "text"].includes(c.id), c.id);
});

test("safe and read only: text nodes, no HTML from data, no handler of a tool", () => {
  const afterSetup = dict.slice(dict.indexOf("function entry"));
  assert.doesNotMatch(afterSetup, /innerHTML/, "entries are built with textContent / createElement");
  assert.doesNotMatch(dict, /setTool|addEventListener\("click"/, "browsing never acts on a tool");
  const css = dict.slice(dict.indexOf("const CSS = `"), dict.indexOf("`;"));
  assert.doesNotMatch(css, /#[0-9a-f]{3,8}\b/i, "no fixed colour");
});

test("every label of the page has its Portuguese", () => {
  for (const s of ["Tool dictionary", "Page editor", "Chapter tools", "Cleaner", "Chapter review", "Anywhere", "Translation plugin",
    "Search by name, key or what it does", "Search the tool dictionary", "No tool matches this search.",
    "Every tool and shortcut of the app and of the installed plugins: what it does, its key and where it works."]) assert.ok(PT[s], s);
});
