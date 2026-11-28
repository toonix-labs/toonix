/* G3: Settings → Tool dictionary. Read only: it LISTS the tool registry (tool-registry.js) plus the tools of the
 * installed plugins (/api/plugins → tools), by category, with a search over names, keys and texts. Nothing here changes
 * a tool. Plugin text is put in as text (never HTML).
 *   const dict = createToolDictionary({ host, api });   dict.refresh()   when the category opens (plugins may change) */
import { CATEGORIES, allTools } from "./tool-registry.js";
import { t } from "./i18n.js";

const PLACE_LABELS = { page: "Page editor", chapter: "Chapter tools", cleaner: "Cleaner", review: "Chapter review",
  app: "Anywhere", translation: "Translation plugin" };

const CSS = `
.td-search { width: 100%; box-sizing: border-box; margin-bottom: 16px; }
.td-entry { display: grid; grid-template-columns: 24px minmax(0, 1fr); gap: 4px 12px; padding: 10px 0; border-bottom: 1px solid var(--line); }
.td-entry:last-child { border-bottom: 0; }
.td-icon { width: 20px; height: 20px; margin-top: 1px; fill: none; stroke: currentColor; stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; color: var(--muted); }
.td-name { font-size: var(--font-size-label, 12px); font-weight: 700; }
.td-from { margin-left: 6px; color: var(--muted); font-size: var(--font-size-meta, 11px); font-weight: 500; }
.td-use { display: grid; grid-template-columns: 140px 128px minmax(0, 1fr); align-items: baseline; gap: 8px; margin-top: 3px;
  color: var(--muted); font-size: var(--font-size-meta, 11px); line-height: 1.45; }
.td-use kbd { padding: 0 4px; border: 1px solid var(--line); border-radius: var(--radius-xs, 4px); color: var(--ink); font: 600 var(--font-size-meta, 11px)/16px var(--font-sans, inherit);
  font-variant-numeric: tabular-nums; }
.td-empty { color: var(--muted); font-size: var(--font-size-body, 13px); }
@media (max-width: 700px) { .td-use { grid-template-columns: auto minmax(0, 1fr); } .td-use > span:first-child { grid-column: 1 / -1; } }
`;

const fold = s => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

export function createToolDictionary({ host, api }) {
  if (!document.getElementById("td-style")) {
    const style = document.createElement("style");
    style.id = "td-style";
    style.textContent = CSS;
    document.head.append(style);
  }
  host.innerHTML = `<section class="ap-section"><h3>Tool dictionary</h3>
    <p class="ap-note" style="margin:0 0 12px">Every tool and shortcut of the app and of the installed plugins: what it does, its key
      and where it works.</p>
    <input class="ap-select td-search" type="search" data-td-search placeholder="Search by name, key or what it does" aria-label="Search the tool dictionary">
    <div data-td-list></div><p class="td-empty" data-td-empty hidden>No tool matches this search.</p></section>`;
  const search = host.querySelector("[data-td-search]");
  const list = host.querySelector("[data-td-list]");
  const empty = host.querySelector("[data-td-empty]");
  let rows = [];

  function entry(tool, pluginNames) {
    const row = document.createElement("div");
    row.className = "td-entry";
    if (tool.icon) {
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("class", "td-icon"); svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
      for (const d of tool.icon) { const p = document.createElementNS(svg.namespaceURI, "path"); p.setAttribute("d", d); svg.append(p); }
      row.append(svg);
    } else row.append(document.createElement("span"));
    const body = document.createElement("div");
    const name = document.createElement("div");
    name.className = "td-name";
    name.textContent = t(tool.name);
    if (tool.plugin) { const from = document.createElement("span"); from.className = "td-from"; from.textContent = pluginNames[tool.plugin] || tool.plugin; name.append(from); }
    body.append(name);
    for (const use of tool.uses) {   // the same tool in two editors: both situations in one entry
      const line = document.createElement("div");
      line.className = "td-use";
      const place = document.createElement("span"); place.textContent = t(PLACE_LABELS[use.where] || use.where);
      const key = document.createElement("span");
      if (use.key) { const k = document.createElement("kbd"); k.textContent = t(use.key); key.append(k); }
      let words = use.text ? t(use.text) : "";
      const tail = use.key && words.match(/\s*\(\s*([^()]{1,16}?)\s*\)$/);   // "(H)": the key is already in its chip
      if (tail && t(use.key).includes(tail[1])) words = words.slice(0, tail.index);
      const text = document.createElement("span"); text.textContent = words;
      line.append(place, key, text);
      body.append(line);
    }
    row.append(body);
    return row;
  }

  function render(tools, pluginNames) {
    list.replaceChildren();
    rows = [];
    for (const category of CATEGORIES) {
      const members = tools.filter(tool => tool.uses[0].category === category.id);   // section of its first use
      if (!members.length) continue;
      const section = document.createElement("section");
      section.className = "ap-section";
      const title = document.createElement("h3");
      title.textContent = t(category.name);
      section.append(title);
      for (const tool of members) {
        const row = entry(tool, pluginNames);
        section.append(row);
        rows.push({ row, section, words: fold(row.textContent) });
      }
      list.append(section);
    }
    filter();
  }

  function filter() {
    const words = fold(search.value).split(/\s+/).filter(Boolean);
    const shown = new Set();
    for (const { row, section, words: text } of rows) {
      const hit = words.every(w => text.includes(w));
      row.hidden = !hit;
      if (hit) shown.add(section);
    }
    for (const section of list.children) section.hidden = !shown.has(section);
    empty.hidden = shown.size > 0;
  }
  search.addEventListener("input", filter);

  async function refresh() {
    let plugins = [];
    try { plugins = ((await api.plugins()).plugins || []).filter(p => p.enabled !== false && !p.error); } catch { /* app tools only */ }
    const pluginNames = Object.fromEntries(plugins.map(p => [p.id, t(p.name)]));
    render(allTools(plugins), pluginNames);
  }
  render(allTools([]), {});
  return { refresh };
}
