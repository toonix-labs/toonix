// Onboarding (mission 2026-11-30): first run, recommended settings, guided tutorial, "Learn to use Toonix".
// Server side: tests/test_onboarding.py. Here: the client module's logic with a fake API/DOM, and guards that the
// tutorial keeps pointing at the real interface and never claims an NVIDIA fact the official pages do not state.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const read = path => fs.readFileSync(new URL(path, import.meta.url), "utf8");
const html = read("../client/index.html");
const onboarding = read("../client/modules/onboarding.js");
const content = read("../client/modules/onboarding-content.js");
const { STEPS, TRACKS, TOPICS, CHAPTERS, UI } = await import("../client/modules/onboarding-content.js");

// ---- a tiny fake browser for createOnboarding -------------------------------------------------
function fakeStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return { getItem: k => (map.has(k) ? map.get(k) : null), setItem: (k, v) => map.set(k, String(v)), removeItem: k => map.delete(k) };
}
const fakeEl = () => ({ textContent: "", innerHTML: "", attrs: {}, listeners: {}, setAttribute(k, v) { this.attrs[k] = v; },
  addEventListener(type, fn) { this.listeners[type] = fn; }, append() {}, querySelector: () => null });
const fakeDoc = { createElement: fakeEl, head: { append() {} }, body: { append() {} } };

async function boot({ server, storage = {}, apply = null }) {
  globalThis.localStorage = fakeStorage(storage);
  const calls = { settings: [], performance: [], preconfig: [] };
  const api = {
    onboarding: async () => server,
    onboardingRecommendation: async () => ({ hardware: {}, recommended: null }),
    applyRecommendedSettings: async mode => { calls.preconfig.push(mode); return apply; },
    saveOnboarding: async body => ({ ...server, ...body }),
  };
  const settings = { set: (k, v) => calls.settings.push([k, v]) };
  const slot = fakeEl();
  const { createOnboarding } = await import("../client/modules/onboarding.js");
  const ob = createOnboarding({ api, settings, workspaces: { home: { learnSlot: slot } }, lang: "pt", doc: fakeDoc,
    setPerformance: v => calls.performance.push(v), onError: e => { throw e; } });
  await ob.start();
  return { calls, slot, ob };
}
const RECOMMENDED = { performance: "eco", interfaceMode: "auto", translateEngine: "argos", cleanStrategy: "single" };
const base = { install: "new", welcome: "seen", show_welcome: false, status: "not_started", track: "full", step: null, completed_count: 0 };

test("new installation: recommended client settings only where the user set nothing", async () => {
  const { calls } = await boot({
    server: { ...base, preconfig: { state: "pending" } },
    storage: { "toonix-settings": JSON.stringify({ translateEngine: "online" }) },
    apply: { applied: true, recommended: { client: RECOMMENDED }, onboarding: { ...base, preconfig: { state: "applied" } } },
  });
  assert.deepEqual(calls.preconfig, ["first_run"]);
  const keys = calls.settings.map(([k]) => k);
  assert.ok(keys.includes("interfaceMode") && keys.includes("cleanStrategy"));
  assert.ok(!keys.includes("translateEngine"), "the user's own engine is kept");
  assert.deepEqual(calls.performance, ["eco"], "no speed saved yet: the recommended one is set");
});

test("a saved processing speed is never replaced by the first-run recommendation", async () => {
  const { calls } = await boot({
    server: { ...base, preconfig: { state: "pending" } }, storage: { "toonix-performance": "fast" },
    apply: { applied: true, recommended: { client: RECOMMENDED } },
  });
  assert.deepEqual(calls.performance, []);
});

test("existing installation: nothing is applied, no welcome, the learning centre is there", async () => {
  const { calls, slot } = await boot({ server: { ...base, install: "existing", preconfig: { state: "skipped" } } });
  assert.deepEqual(calls.preconfig, []);
  assert.deepEqual(calls.settings, []);
  assert.match(slot.innerHTML, /Aprenda a usar o Toonix/);
  assert.match(slot.innerHTML, /data-learn="full"[^>]*>Iniciar tutorial/);
  for (const [id] of TOPICS.filter(([id]) => id !== "full")) assert.match(slot.innerHTML, new RegExp(`data-learn="${id}"`));
  assert.match(slot.innerHTML, /data-learn="restore"/, "restore the recommended settings at any time");
});

test("paused or ended tutorial: resume where it stopped, or start again", async () => {
  const { slot } = await boot({ server: { ...base, status: "skipped", track: "nvidia", step: "nvidia.key", preconfig: { state: "applied" } } });
  assert.match(slot.innerHTML, /pausado em “Passo 2 · Gerar a chave \(API Key\)”/);
  assert.match(slot.innerHTML, /data-learn="resume"/);
  assert.match(slot.innerHTML, /data-learn="restart"/);
  assert.match(slot.innerHTML, /data-learn="full"/, "the full tutorial stays reachable while another topic is paused");
});

test("completed tutorial can run again", async () => {
  const { slot } = await boot({ server: { ...base, status: "completed", completed_count: 1, preconfig: { state: "applied" } } });
  assert.match(slot.innerHTML, /Tutorial concluído/);
  assert.match(slot.innerHTML, /data-learn="full"[^>]*>Começar do início/);
});

// ---- content -------------------------------------------------------------------------------------
test("six parts + NVIDIA, every step in both languages, every track made of real steps", () => {
  assert.deepEqual(Object.keys(CHAPTERS), ["1", "2", "3", "4", "5", "6", "nvidia"]);
  const ids = new Set(STEPS.map(s => s.id));
  assert.equal(ids.size, STEPS.length, "unique step ids");
  for (const step of STEPS) {
    assert.match(step.id, /^[a-z0-9][a-z0-9_.-]{0,63}$/, "id accepted by the server");
    for (const lang of ["pt", "en"]) assert.ok(step.title[lang] && step.body[lang], `${step.id} ${lang}`);
  }
  for (const [name, list] of Object.entries(TRACKS)) {
    assert.ok(list.length > 0, name);
    for (const id of list) assert.ok(ids.has(id), `${name}: ${id}`);
  }
  for (const chapter of [1, 2, 3, 4, 5, 6]) assert.ok(TRACKS.full.some(id => STEPS.find(s => s.id === id).chapter === chapter));
  assert.ok(!TRACKS.full.some(id => id.startsWith("nvidia.")), "NVIDIA stays optional: not part of the full tutorial");
  assert.deepEqual(Object.keys(UI.pt).sort(), Object.keys(UI.en).sort());
});

test("every highlighted element exists in the real interface", () => {
  const sources = [html, ...["projects-home", "settings-page", "translation-providers", "autopilot-panel", "workspace-app", "plugin-host"]
    .map(name => read(`../client/modules/${name}.js`)),
    read("../store/plugins/translation/regions-panel.js"), read("../store/plugins/translation/translation-pane.js")].join("\n");
  const ids = [...new Set(STEPS.flatMap(s => s.target || []).join(" ").match(/#[A-Za-z]+/g))];
  for (const id of ids) assert.match(sources, new RegExp(`id="${id.slice(1)}"`), id);
  const classes = [...new Set(STEPS.flatMap(s => s.target || []).join(" ").match(/\.[a-z][a-z-]+/g))];
  for (const cls of classes) assert.ok(sources.includes(cls.slice(1)), cls);
  const data = [...new Set(STEPS.flatMap(s => s.target || []).join(" ").match(/data-[a-z-]+(="[^"]+")?/g))];
  for (const attr of data) {
    const [name, value] = attr.split("=");
    assert.ok(sources.includes(name.replace(/^data-/, "data-")) || sources.includes(`dataset.${name.slice(5)}`), attr);
    // data-p="<provider id>" is built from the server's provider list (toonix/core/providers.py)
    if (value && name === "data-p") assert.match(read("../toonix/core/providers.py"), new RegExp(`ProviderSpec\\(${value}`), attr);
    else if (value) assert.ok(sources.includes(value.replace(/"/g, "")), attr);
  }
  const cats = read("../client/modules/settings-page.js");
  for (const step of STEPS.filter(s => s.cat)) assert.match(cats, new RegExp(`\\["${step.cat}",`), step.cat);
});

test("NVIDIA: only what the official pages state; key handling explained honestly", () => {
  const nvidia = STEPS.filter(s => s.chapter === "nvidia").map(s => s.body.pt + s.body.en).join("\n");
  assert.doesNotMatch(nvidia, /nvapi-/, "key prefix not stated on the official pages");
  assert.doesNotMatch(nvidia, /\b\d+\s*(RPM|requests? per|requisições por|credits|créditos)/i, "no invented limit numbers");
  assert.doesNotMatch(nvidia, /settings\/api-keys/, "that page answered 404 on 2026-11-30");
  assert.match(nvidia, /https:\/\/build\.nvidia\.com/);
  assert.match(nvidia, /Get API Key/);
  assert.match(nvidia, /Testar conexão/);
  assert.match(nvidia, /Salvar não prova que funciona/);
  assert.match(nvidia, /não compartilhe/);
  assert.match(content, /target="_blank" rel="noopener noreferrer"/, "external links open in the system browser, no opener");
});

// ---- integration and look ---------------------------------------------------------------------
test("started once at boot, after the workspaces and the processing speed exist", () => {
  assert.match(html, /import \{ createOnboarding \} from "\.\/modules\/onboarding\.js";/);
  assert.match(html, /createOnboarding\(\{ api, settings: appSettings, workspaces, setPerformance, toast,/);
  assert.ok(html.indexOf("createOnboarding({") > html.indexOf("function setPerformance("));
  assert.ok(html.indexOf("createOnboarding({") > html.indexOf("workspaces = setupWorkspaces({"));
});

test("native look: theme tokens only, no click taken from the page, reduced motion respected", () => {
  const css = onboarding.slice(onboarding.indexOf("const CSS = `"), onboarding.indexOf("`;"));
  assert.doesNotMatch(css, /#[0-9a-f]{3,8}\b/i, "no fixed colour: works with the 5 colours x 2 themes");
  assert.match(css, /\.ob-dim \{[^}]*pointer-events: none/);
  assert.match(css, /\.ob-spot \{[^}]*pointer-events: none/);
  assert.match(css, /prefers-reduced-motion: reduce/);
  assert.match(onboarding, /card\.setAttribute\("data-no-i18n", ""\)/, "written in the user's language already");
  assert.match(onboarding, /dialog\.addEventListener\("cancel", event => \{ event\.preventDefault\(\); close\("later"\); \}\);/, "Esc = Not now");
  assert.match(onboarding, /save\(\{ status: "skipped", step \}\)/, "× ends without disabling the tutorial");
});
