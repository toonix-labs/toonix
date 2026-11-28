// client/theme.css: the five theme colours keep readable text (WCAG AA 4.5:1 for normal text). Reads the CSS itself.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const css = fs.readFileSync(new URL("../client/theme.css", import.meta.url), "utf8");
const block = sel => css.match(new RegExp(`${sel.replace(/[[\]"]/g, "\\$&")}\\s*\\{([^}]*)\\}`))[1];
const vars = text => Object.fromEntries([...text.matchAll(/--([\w-]+):\s*([^;]+);/g)].map(m => [m[1], m[2].trim()]));
const palettes = Object.fromEntries(["purple", "blue", "green", "orange", "pink"].map(id =>
  [id, vars(block(id === "purple" ? ':root, [data-accent="purple"]' : `[data-accent="${id}"]`))]));
const light = vars(css.match(/:root \{([\s\S]*?)\n\}/)[1]), dark = vars(block('html[data-theme="dark"]'));

const lum = hex => { const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
  .map(v => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const DARK_SURFACES = { panel: "#191b17", page: "#121411", topbar: "#171916" };

test("five palettes, exactly the requested colours", () => {
  assert.deepEqual(Object.fromEntries(Object.entries(palettes).map(([k, p]) => [k, p["color-accent"]])),
    { purple: "#8b5cf6", blue: "#3b82f6", green: "#10b981", orange: "#f97316", pink: "#ec4899" });
});

test("text on the theme colour (buttons, logo, badges) reaches 4.5:1 in every palette", () => {
  for (const [id, p] of Object.entries(palettes)) {
    const r = ratio(p["color-accent-text"], p["color-accent"]);
    assert.ok(r >= 4.5, `${id}: ${r.toFixed(2)}`);
  }
});

test("the theme colour as text on dark surfaces reaches 4.5:1 (panel, page, top bar)", () => {
  for (const [id, p] of Object.entries(palettes))
    for (const [name, bg] of Object.entries(DARK_SURFACES)) {
      const r = ratio(p["color-accent-on-dark"], bg);
      assert.ok(r >= 4.5, `${id} on ${name}: ${r.toFixed(2)}`);
    }
});

test("the theme colour as text on its deep selected surface reaches 4.5:1 (active tool in the dark theme)", () => {
  for (const [id, p] of Object.entries(palettes)) {
    const r = ratio(p["color-accent-on-dark"], p["color-accent-deep"]);
    assert.ok(r >= 4.5, `${id}: ${r.toFixed(2)}`);
  }
});

test("positive states (OK, allowed, official) are readable in both themes", () => {
  for (const bg of ["#ffffff", "#f6f7f2"]) assert.ok(ratio(light["color-success-text"], bg) >= 4.5, `light on ${bg}`);
  for (const bg of Object.values(DARK_SURFACES)) assert.ok(ratio(dark["color-success-text"], bg) >= 4.5, `dark on ${bg}`);
});

// ---- D3 (docs/DESIGN.md 2.2-2.5, 11): every role, resolved per palette and theme, as the browser would ----
const THEMES = { light, dark: { ...light, ...dark } };
const resolve = (name, p, theme) => {   // follows var(--x) through the theme roles and the palette, as on <html>
  let v = THEMES[theme][name] ?? p[name];
  for (let i = 0; i < 9 && /^var\(--/.test(v ?? ""); i++) { const k = v.slice(6, -1); v = THEMES[theme][k] ?? p[k]; }
  return v;
};
const role = (name, id, theme) => { const v = resolve(name, palettes[id], theme);
  assert.ok(/^(#[0-9a-f]{6}|#fff|rgba\()/i.test(v ?? ""), `${id}/${theme} --${name} = ${v}`); return v === "#fff" ? "#ffffff" : v; };
const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const hexOf = a => "#" + a.map(v => Math.round(v).toString(16).padStart(2, "0")).join("");
const over = (rgba, bg) => { const [r, g, b, a] = rgba.match(/[\d.]+/g).map(Number); return hexOf(rgb(bg).map((c, i) => c * (1 - a) + [r, g, b][i] * a)); };
const mix = (base, accent, part) => hexOf(rgb(base).map((c, i) => c * (1 - part) + rgb(accent)[i] * part));
const near = (a, b) => rgb(a).every((c, i) => Math.abs(c - rgb(b)[i]) <= 1);
const IDS = Object.keys(palettes), BOTH = ["light", "dark"];
const check = (fg, bg, min, label) => { const r = ratio(fg, bg); assert.ok(r >= min, `${label}: ${r.toFixed(2)} < ${min}`); return r; };

test("each palette keeps its original base and on-colour values (DESIGN.md 2.1)", () => {
  const ON = { purple: "#0a0514", blue: "#0c1a31", green: "#0c3125", orange: "#311b0c", pink: "#310c1e" };
  for (const id of IDS) assert.equal(palettes[id]["color-accent-text"], ON[id], id);
});

test("every palette defines every role in both themes", () => {
  const ROLES = ["color-accent", "color-accent-on", "color-accent-hover", "color-accent-pressed", "color-accent-line",
    "color-accent-ink", "color-accent-50", "color-accent-100", "color-accent-200", "color-accent-subtle", "color-focus-ring",
    "color-bg", "color-surface", "color-border", "color-text", "color-text-muted"];
  for (const id of IDS) for (const t of BOTH) for (const r of ROLES) role(r, id, t);
});

test("the 50/100/200 washes match DESIGN.md 2.3 and step in the right direction", () => {
  const SPEC = { purple: "#e5dbfd #392d55", blue: "#d4e4fd #233855", green: "#caf0e3 #164735", orange: "#fee0cc #583417", pink: "#fbd7e9 #54283b" };
  for (const id of IDS) {
    assert.deepEqual([role("color-accent-200", id, "light"), role("color-accent-200", id, "dark")], SPEC[id].split(" "), id);
    const l = [50, 100, 200].map(n => lum(role(`color-accent-${n}`, id, "light")));
    const d = [50, 100, 200].map(n => lum(role(`color-accent-${n}`, id, "dark")));
    assert.ok(l[0] > l[1] && l[1] > l[2], `${id} light washes darken`); assert.ok(d[0] < d[1] && d[1] < d[2], `${id} dark washes lighten`);
  }
});

test("one warm neutral base (paper / charcoal) for every theme colour (G1a; replaced the tinted neutrals of D3)", () => {
  for (const id of IDS) for (const t of BOTH) for (const r of ["color-bg", "color-surface", "color-border", "color-text", "color-text-muted"])
    assert.equal(role(r, id, t), role(r, "purple", t), `${id}/${t} --${r} is the shared neutral`);
  assert.equal(role("color-surface", "purple", "light"), "#faf9f6");
  assert.equal(role("color-bg", "purple", "dark"), "#141312");
});

test("text roles reach 4.5:1 on every surface they sit on, in every palette and theme", () => {
  for (const id of IDS) for (const t of BOTH) {
    const surf = ["color-bg", "color-surface", "color-accent-50", "color-accent-100"].map(r => role(r, id, t));
    for (const bg of surf) {
      check(role("color-text", id, t), bg, 4.5, `${id}/${t} text`);
      check(role("color-text-muted", id, t), bg, 4.5, `${id}/${t} muted on ${bg}`);
      check(role("color-accent-ink", id, t), bg, 4.5, `${id}/${t} accent-ink on ${bg}`);
    }
    check(role("color-text", id, t), role("color-accent-200", id, t), 4.5, `${id}/${t} text on 200`);
    check(role("color-accent-ink", id, t), role("color-accent-200", id, t), t === "light" ? 4.5 : 3, `${id}/${t} ink on 200`);
    check(role("color-text", id, t), over(role("color-accent-subtle", id, t), role("color-surface", id, t)), 4.5, `${id}/${t} text on subtle`);
    for (const fill of ["color-accent", "color-accent-hover", "color-accent-pressed"])
      check(role("color-accent-on", id, t), role(fill, id, t), 4.5, `${id}/${t} on-colour on ${fill}`);
  }
});

test("strokes and the focus ring reach 3:1 (WCAG 1.4.11), the ring also on the dark chrome of the light theme", () => {
  for (const id of IDS) {
    for (const t of BOTH) for (const r of ["color-bg", "color-surface"])
      check(role("color-accent-line", id, t), role(r, id, t), 3, `${id}/${t} line on ${r}`);
    const ring = palettes[id]["color-focus-ring"];
    assert.match(ring, /^#[0-9a-f]{6}$/, `${id}: the ring is solid, not translucent`);
    const all = [...BOTH.flatMap(t => ["color-bg", "color-surface"].map(r => role(r, id, t))), "#171916", "#20231e"];
    for (const bg of all) check(ring, bg, 3, `${id} focus on ${bg}`);
  }
});

test("states use the fixed semantic palette, readable in both themes and never the theme colour (DESIGN.md 2.5)", () => {
  const SEM = ["color-neutral", "color-info", "color-success-text", "color-warning", "color-danger"];
  const accents = new Set(IDS.flatMap(id => Object.values(palettes[id])));
  for (const t of BOTH) for (const s of SEM) {
    const v = THEMES[t][s];
    assert.match(v, /^#[0-9a-f]{6}$/, `${t} --${s} is a fixed value`); assert.ok(!accents.has(v), `${t} --${s} is not a theme colour`);
    for (const id of IDS) for (const r of ["color-bg", "color-surface"]) check(v, role(r, id, t), 4.5, `${t} ${s} on ${id} ${r}`);
  }
  check(light["color-danger-fill-text"], light["color-danger-fill"], 4.5, "text on the coral fill");
});

test("components wire text to the ink role and task states to the semantic palette", () => {
  const html = fs.readFileSync(new URL("../client/index.html", import.meta.url), "utf8");
  const tasks = fs.readFileSync(new URL("../client/modules/tasks-page.js", import.meta.url), "utf8");
  assert.match(html, /\.range-value \{ color: var\(--color-accent-ink\)/);
  const states = tasks.split("\n").filter(l => l.includes(".tk-state[")).join("\n");
  assert.doesNotMatch(states, /accent/); assert.match(states, /--color-info/);
});

// ---- D4 (docs/DESIGN.md 6, 9): the top bar follows the theme; nothing inside it keeps a fixed dark-bar colour ----
test("the top bar and the controls injected into it use the structure roles, not fixed colours", () => {
  const read = f => fs.readFileSync(new URL(`../client/${f}`, import.meta.url), "utf8");
  const rules = (text, re) => text.split("\n").filter(l => re.test(l)).join("\n");
  const html = read("index.html");
  assert.match(html, /\.topbar \{[^}]*background: var\(--color-chrome-bg\)/);
  const bar = rules(html, /^\s*\.(topbar|brand|brand-sub|topbar-divider|eyebrow|server-pill|top-button|device-pill)\b/) +
    rules(read("modules/workspace-app.js"), /\.ws-switcher|\.ws-ai|\.topbar \./) + rules(read("modules/project-session.js"), /\.ps-ind|#projectsButton/);
  assert.doesNotMatch(bar.replace(/rgba\([^)]*\)/g, ""), /#[0-9a-f]{3,6}\b/i, "fixed colour left in the top bar");
  for (const t of BOTH) for (const id of IDS) {
    check(role("color-chrome-text", id, t), role("color-chrome-bg", id, t), 4.5, `${id}/${t} bar text`);
    check(role("color-chrome-muted", id, t), role("color-chrome-bg", id, t), 4.5, `${id}/${t} bar muted text`);
    check(role("color-accent-ink", id, t), role("color-accent-100", id, t), 4.5, `${id}/${t} pressed bar button`);
    check(palettes[id]["color-focus-ring"], role("color-chrome-bg", id, t), 3, `${id}/${t} focus on the bar`);
  }
  assert.ok(THEMES.light["shadow-sheet"] && THEMES.dark["shadow-sheet"] !== THEMES.light["shadow-sheet"], "sheet shadow per theme");
});

// ---- D5 (docs/DESIGN.md 7.1, 7.2, 7.4, 8.2): editor components use the roles; focus 2 px; switch keeps 3:1 ----
test("editor components: no fixed colours, 2 px focus, pencil holder keys, readable switch in both themes", () => {
  const html = fs.readFileSync(new URL("../client/index.html", import.meta.url), "utf8");
  const css = html.slice(html.indexOf("<style>"), html.indexOf("</style>"));
  const SEL = /^\s*\.(tool-card|tool-grid|empty-state (p|h1)|supported|result-empty|text-button|keycap|stat-card|clean-button|empty-upload|upload-card|upload-icon|chapter-button|download-button|tool-button|zoom-readout|switch|select-chevron|advanced-toggle|engine-note|mask-row|progress-head|progress-track|progress-fill)\b/;
  const rules = css.split("\n").filter(l => SEL.test(l)).join("\n").replace(/rgba\([^)]*\)/g, "");
  assert.doesNotMatch(rules, /#[0-9a-f]{3,6}\b/i, "fixed colour left in an editor component");
  assert.match(css, /button:focus-visible[^{]*\{ outline: 2px solid var\(--color-focus-ring\)/);
  assert.equal((html.match(/class="tool-card"[^>]*data-key="[A-Z]"/g) || []).length, 6, "every tool shows its key");
  assert.doesNotMatch(html, /\.spark"\)\.style\.color = [^;]*--lime/, "the mark on the clean button must not take the button colour");
  for (const id of IDS) for (const t of BOTH) {
    const on = role("color-accent-line", id, t), knob = t === "light" ? "#ffffff" : role("color-surface", id, t);
    check(knob, on, 3, `${id}/${t} knob on the switched-on track`);
    check(on, role("color-surface", id, t), 3, `${id}/${t} switched-on track on the panel`);
    check(light["color-control-off"], role("color-surface", id, t), 3, `${id}/${t} switched-off track on the panel`);
  }
  check("#ffffff", light["color-control-off"], 3, "knob on the switched-off track");
});

// ---- D6 (docs/DESIGN.md 8.7): gallery cards are sheets; the open project gets crop marks, not an "OPEN" badge ----
test("gallery: roles only, crop marks instead of the badge, Delete apart, slug and count in Portuguese", async () => {
  const src = fs.readFileSync(new URL("../client/modules/projects-home.js", import.meta.url), "utf8");
  const css = src.slice(src.indexOf("const CSS = `"), src.indexOf("`;", src.indexOf("const CSS = `")));
  assert.doesNotMatch(css.replace(/rgba\([^)]*\)/g, "").replace(/background: #fff;/, ""), /#[0-9a-f]{3,6}\b/i, "fixed colour in the gallery");
  assert.doesNotMatch(src, /pg-badge|>OPEN</, "the OPEN badge is gone");
  assert.match(css, /\.pg-card\.current \.pg-thumb::after \{[^}]*--color-accent-line/);
  assert.match(src, /aria-current="true"/);
  assert.match(css, /button\.danger \{ margin-left: auto; \}/);
  assert.match(css, /aspect-ratio: 3 \/ 4/);
  const { PT_PATTERNS } = await import("../client/modules/i18n-pt.js");
  const tr = s => { const p = PT_PATTERNS.find(([re]) => re.test(s)); return p ? s.replace(p[0], p[1]) : s; };
  assert.equal(tr("Edited 11/22/26, 7:25 PM"), "Editado em 11/22/26, 7:25 PM");
  assert.deepEqual(["0 projects", "1 project", "12 projects", "1 page"].map(tr), ["0 projetos", "1 projeto", "12 projetos", "1 página"]);
  for (const id of IDS) for (const t of BOTH)   // "Open"/"Continue": accent-ink on accent-100
    check(role("color-accent-ink", id, t), role("color-accent-100", id, t), 4.5, `${id}/${t} Open button`);
});

// ---- D7 (docs/DESIGN.md 3.2, 7.1, 7.3, 7.4, 7.5, 11, 13): the app pages ----
test("pages: type scale, categories without fill, one solid action, visible focus, roles only, Store in Portuguese", async () => {
  const mod = f => fs.readFileSync(new URL(`../client/modules/${f}.js`, import.meta.url), "utf8");
  const cssOf = src => { const i = src.search(/const (CSS|STYLE) = `/); return src.slice(i, src.indexOf("`;", i)); };
  const app = cssOf(mod("app-page"));
  assert.match(app, /\.ap-head h2 \{[^}]*font-size: var\(--font-size-title\); font-weight: 600/);
  assert.doesNotMatch(app.match(/\.ap-head h2 \{[^}]*\}/)[0], /uppercase/);
  assert.match(app, /\.ap-section > h3 \{[^}]*font-size: var\(--font-size-section\)/);
  assert.doesNotMatch(app.match(/\.ap-nav button\[aria-current="true"\] \{[^}]*\}/)[0], /background/, "current category has no fill");
  assert.match(app, /\.app-page \.ap-section button\.ap-btn\.primary \{ background: var\(--color-accent-100\)/);
  assert.doesNotMatch(app, /radius-pill/, "no pill buttons");
  for (const f of ["app-page", "store-page", "tasks-page", "translation-providers", "translation-settings", "translation-memory-page"]) {
    const css = cssOf(mod(f));
    assert.doesNotMatch(css.replace(/rgba\([^)]*\)/g, "").replace(/background: #fff;/g, ""), /#[0-9a-f]{3,6}\b/i, `fixed colour in ${f}`);
    assert.doesNotMatch(css, /outline: none/, `${f} hides the focus ring`);
    // tasks: the top-bar task counter (.tk-count, a D4 area) keeps --lime, an alias of the theme colour
    const own = css.replace(/\.topbar \.tasks-button \.tk-count \{[^}]*\}/, "");
    assert.doesNotMatch(own, /--lime\b/, `${f} still uses the old --lime name`);
  }
  assert.match(mod("tasks-page"), /done: \["Completed", "ok"\]/);
  const { PT, PT_PATTERNS } = await import("../client/modules/i18n-pt.js");
  assert.deepEqual(["OFFICIAL", "Includes", "Can", "installed"].map(k => PT[k]), ["OFICIAL", "Inclui", "Pode", "instalado"]);
  const foot = "Only plugins released by the official publisher (Toonix) are listed. Publisher check: local-catalog.";
  const p = PT_PATTERNS.find(([re]) => re.test(foot)); assert.ok(p, "Store footer has a translation");
  for (const id of IDS) for (const t of BOTH) {   // switch on the pages: same as the editor (D5)
    check(t === "light" ? "#ffffff" : role("color-surface", id, t), role("color-accent-line", id, t), 3, `${id}/${t} page switch knob`);
    check(role("color-text-muted", id, t), role("color-surface", id, t), 4.5, `${id}/${t} inactive category`);
  }
});

// ---- D8 (docs/DESIGN.md 7.1, 7.2): icons — direction is an icon, one size, a name and a shortcut hint ----
test("icons: no text arrows on the app's buttons, 16 px everywhere, names and shortcut hints, Portuguese labels", async () => {
  const html = fs.readFileSync(new URL("../client/index.html", import.meta.url), "utf8");
  const mod = f => fs.readFileSync(new URL(`../client/modules/${f}.js`, import.meta.url), "utf8");
  const buttons = [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map(m => m[0]);
  assert.deepEqual(buttons.filter(b => /[←→‹›]/.test(b.replace(/<svg[\s\S]*?<\/svg>/g, ""))), [], "text arrows left in index.html buttons");
  assert.doesNotMatch(mod("app-page").match(/<button type="button" class="ap-back"[\s\S]*?<\/button>/)[0], /←/);
  for (const b of buttons) {   // a button whose only content is an icon needs a name
    const text = b.replace(/<svg[\s\S]*?<\/svg>/g, "").replace(/<[^>]+>/g, "").trim();
    if (!text) assert.match(b, /aria-label="[^"]+"/, `icon-only button without a name: ${b.slice(0, 80)}`);
  }
  assert.match(html, /title="Undo last brush stroke \(Ctrl\+Z\)"/);
  const sizes = [html, mod("workspace-app")].join("\n").match(/\.icon \{[^}]*width: (\d+)px/g).map(r => r.match(/(\d+)px/)[1]);
  assert.deepEqual([...new Set(sizes)], ["16"], `icon sizes ${sizes}`);
  assert.match(mod("translation-settings"), /data-gl-del title="Remove" aria-label="Remove"><svg class="icon"/);
  const { PT } = await import("../client/modules/i18n-pt.js");
  assert.deepEqual(["Cleaner tools", "Previous page", "Next page", "Undo last brush stroke (Ctrl+Z)", "← Cleaner tools"].map(k => PT[k]),
    ["Ferramentas de limpeza", "Página anterior", "Próxima página", "Desfazer a última pincelada (Ctrl+Z)", "← Ferramentas de limpeza"]);
});

// ---- D9: the Translation plugin and the plugin area follow the theme; the plugin still works on an older app ----
test("plugin: roles with fallbacks, no lime, nothing under 11 px, drawings on the art untouched, Store and questions in PT", async () => {
  const plug = f => fs.readFileSync(new URL(`../store/plugins/translation/${f}.js`, import.meta.url), "utf8");
  const cssOf = src => { const i = src.indexOf("const CSS = `"); return src.slice(i, src.indexOf("`;", i)); };
  const ART = /\.rg-layer(?!\.adding)|\.rg-tag|\.rg-box|\.ts-box|\.ts-layer|\.ts-handle|\.ts-index|figcaption|\.tr-highlight|\.ts-font-preview|::backdrop|polygon|\.rg-cut/;
  const OLD = new Set(["--ink", "--muted", "--line", "--panel", "--paper", "--lime", "--lime-ink"]);   // names every app version has
  for (const f of ["regions-panel", "translation-pane", "typesetter"]) {
    const css = cssOf(plug(f));
    for (const m of css.matchAll(/var\((--[\w-]+)(\s*\))?/g))   // a new app token must carry a fallback (older apps lack it)
      if (!OLD.has(m[1])) assert.ok(!m[2], `${f}: ${m[1]} has no fallback`);
    for (const [, sel, body] of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
      if (ART.test(sel)) continue;
      const bare = body.replace(/var\([^()]*(\([^()]*\))?[^()]*\)/g, "").replace(/rgba?\([^)]*\)/g, "");
      assert.doesNotMatch(bare, /#[0-9a-f]{3,8}\b/i, `${f}: fixed colour in ${sel.trim()}`);
    }
    assert.doesNotMatch(css, /(font-size: |font: \d+ |font: )(9|9\.5|10|10\.5)px/, `${f}: text under 11 px`);
  }
  assert.match(cssOf(plug("regions-panel")), /\.rg-layer \.k-speech \{ stroke: #4cc27a; \}/, "region colours on the art stay");
  const host = fs.readFileSync(new URL("../client/modules/plugin-host.js", import.meta.url), "utf8"), hcss = cssOf(host);
  assert.deepEqual(hcss.match(/#[0-9a-f]{3,8}\b/gi), ["#0008"], "plugin area: only the dialog backdrop keeps a fixed value");
  assert.doesNotMatch(hcss, /--lime/);
  assert.doesNotMatch(host.match(/class="pa-back"[\s\S]*?<\/button>/)[0], /←/);
  const manifest = JSON.parse(fs.readFileSync(new URL("../store/plugins/translation/plugin.json", import.meta.url), "utf8"));
  const catalog = JSON.parse(fs.readFileSync(new URL("../store/catalog.json", import.meta.url), "utf8"));
  const entry = catalog.plugins.find(p => p.id === "translation");
  assert.equal(entry.version, manifest.version);
  assert.ok(fs.existsSync(new URL(`../store/${entry.package || `packages/translation-${manifest.version}.zip`}`, import.meta.url)), "catalog points to a package on disk");
  const { PT, PT_PATTERNS } = await import("../client/modules/i18n-pt.js");
  for (const f of manifest.features || entry.features) assert.ok(PT[f], `feature without PT: ${f}`);
  const tr = s => { const p = PT_PATTERNS.find(([re]) => re.test(s)); return p ? s.replace(p[0], p[1]) : null; };
  assert.match(tr("Apply the font “Comic Neue” to the 12 text(s) already in this chapter?\n\nOnly the font changes (size, colour, outline, alignment and position stay).") || "", /^Aplicar a fonte/);
  assert.match(tr("Delete page 4 from the project for good?\n\nThe original image, the cleaned copy and its regions are removed. Other pages are not touched. To keep the files but skip the page, use “Remove from queue” instead.\n\nThis page has no processed result yet.") || "", /^Excluir a página 4 do projeto/);
});

// ---- D10 (docs/DESIGN.md §15 checklist): fixes from the final audit stay fixed ----
test("final audit: no all-caps section titles, no transition: all on the bar, readable box numbers, no hover lift, PT text", async () => {
  const html = fs.readFileSync(new URL("../client/index.html", import.meta.url), "utf8");
  const ts = fs.readFileSync(new URL("../store/plugins/translation/typesetter.js", import.meta.url), "utf8");
  const rule = (src, sel) => { const i = src.indexOf(sel + " {"); assert.ok(i >= 0, sel); return src.slice(i, src.indexOf("}", i) + 1); };
  assert.doesNotMatch(rule(html, ".section-label"), /uppercase/);
  assert.doesNotMatch(rule(ts, ".typesetter h3"), /uppercase/);
  assert.doesNotMatch(rule(html, ".top-button"), /transition: \.\d+s ease;/, "top-bar buttons animate named properties only");
  const box = rule(ts, ".ts-box .ts-index"); check(box.match(/color: (#[0-9a-f]{6})/)[1], box.match(/background: (#[0-9a-f]{6})/)[1], 4.5, "number on the text box");
  // nothing grows or lifts on hover (DESIGN.md 6): scan every stylesheet the app and the plugin ship
  const files = ["client/index.html", ...fs.readdirSync(new URL("../client/modules/", import.meta.url)).filter(f => f.endsWith(".js")).map(f => `client/modules/${f}`),
    ...["regions-panel", "translation-pane", "typesetter"].map(f => `store/plugins/translation/${f}.js`)];
  for (const f of files) for (const [, sel, body] of fs.readFileSync(new URL(`../${f}`, import.meta.url), "utf8").matchAll(/([^{}\n]*:hover[^{}]*)\{([^{}]*)\}/g))
    assert.doesNotMatch(body, /transform:\s*(translate|scale)/, `${f}: ${sel.trim()} moves on hover`);
  const { PT, PT_PATTERNS } = await import("../client/modules/i18n-pt.js");
  assert.ok(PT["New plugins come from the"] && PT["(official plugins only). Plugin developers can enable sideloading in Settings."]);
  assert.ok(PT_PATTERNS.some(([re]) => re.test("1 · Queued 0 · Errors 0 · 40%")), "progress card tail in PT");
});

test("G1b: the checkbox look of on/off options: box edge >= 3:1 on panels and desk, check mark >= 4.5:1 on its fill", () => {
  for (const id of IDS) for (const t of BOTH) {
    for (const bg of ["color-surface", "color-bg"]) check(role("color-control-off", id, t), role(bg, id, t), 3, `${id}/${t} box edge on ${bg}`);
    check(role("color-accent-on", id, t), role("color-accent", id, t), 4.5, `${id}/${t} check mark`);
  }
});
