/* Regions panel (Translation plugin): the shared scanner's regions, for translation AND cleaning.
 *
 * One scan per page (server, api/scanner.py). Every region has an id, a kind (speech, thought,
 * narration, free), its balloon outline, the lettering box, the original text, the translation
 * and two states: cleaning (cleaned / pending / skipped) and translation (none / read / translated
 * / edited / failed). The same regions drive:
 *   - Translate page: OCR of each region -> translation (engine from Settings) -> text placed in
 *     its balloon area. Each line can be edited, read again (OCR) or translated again.
 *   - Clean: removes the lettering of the chosen regions (same mask as automatic cleaning), on
 *     the server, with undo. Pending regions come from "Scan only, clean later" or edited boxes.
 * Regions are drawn on the page and selectable there. "Edit boxes": drag = move, corners = resize,
 * × = delete; "+ Region" = draw a new one. Everything is stored on the server (saved with projects). */
import { ask, askText } from "./dialogs.js";

const CSS = `
.rg-panel { display: flex; flex-direction: column; height: 100%; overflow-y: auto; overscroll-behavior: contain; color: var(--ink, #e3e6dc); font-size: 11px; }   /* short windows: the panel scrolls, nothing overlaps */
/* rows keep their own height; only the region list / chapter queue stretch and scroll (a fixed grid broke when rows were added) */
.rg-panel > * { flex: none; }
.rg-panel > .rg-list { flex: 1 1 0; min-height: 0; overflow-y: auto; }
.rg-panel > .rg-queue { flex: 1 0 auto; height: auto; }   /* the report keeps its full height (never squeezed to a sliver) */
.rg-bar { display: flex; align-items: center; gap: 6px; padding: 8px; border-bottom: 1px solid var(--line, #30332c); }
.rg-bar strong { font: 700 11px/1 var(--font-mono, ui-monospace, Consolas, monospace); }
.rg-spacer { flex: 1; }
.rg-panel button, .rg-panel select { min-height: 26px; padding: 0 8px; border: 1px solid var(--line, #3a3e35); border-radius: 4px; background: var(--panel, #20231e); color: var(--ink, #e3e6dc);
  font: inherit; font-weight: 650; cursor: pointer; white-space: nowrap; }
.rg-panel select { padding: 0 4px; }
.rg-panel button:hover:not(:disabled) { border-color: var(--color-accent-line, #6f8530); }
.rg-panel button:disabled { opacity: .45; cursor: not-allowed; }
.rg-panel button[aria-pressed="true"] { background: var(--color-accent-100, #9bb943); border-color: var(--color-accent-line, #9bb943); color: var(--color-accent-ink, #10130b); }
.rg-panel button.primary { background: var(--color-accent, #9bb943); border-color: var(--color-accent-line, #9bb943); color: var(--color-accent-on, #10130b); }
.rg-src { display: inline-flex; border: 1px solid var(--line, #3a3e35); border-radius: 4px; overflow: hidden; }
.rg-panel .rg-src button { border: 0; border-radius: 0; border-right: 1px solid var(--line, #3a3e35); min-height: 24px; }
.rg-panel .rg-src button:last-child { border-right: 0; }
.rg-lang { display: flex; align-items: center; gap: 8px; padding: 7px 8px; border-bottom: 1px solid var(--line, #30332c); font: 600 var(--font-size-meta, 11px)/1.3 var(--font-mono, ui-monospace, Consolas, monospace); color: var(--muted, #a9ada2); }
.rg-lang b { flex: 0 0 auto; color: var(--color-accent-ink, #d8fa67); font-weight: 700; }
.rg-lang[data-tone="busy"] b { color: var(--color-warning, #e0b13a); }
.rg-lang[data-tone="error"] { color: var(--color-danger, #f0a493); background: color-mix(in srgb, var(--color-danger, #e0674f) 12%, var(--panel, #2a1712)); }
.rg-lang[data-tone="error"] b { color: var(--color-danger, #f0a493); }
.rg-tools { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 8px; border-bottom: 1px solid var(--line, #30332c); flex-shrink: 0; }
.rg-tools + .rg-tools { padding-top: 0; }
.rg-status { padding: 8px; color: var(--muted, #a2a69c); line-height: 1.45; }
.rg-list { overflow-y: auto; min-height: 0; }
.rg-item { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 6px; padding: 8px; border-bottom: 1px solid var(--line, #262921); border-left: 3px solid transparent; }
.rg-item:hover { background: var(--color-surface-hover, #1e211b); }
.rg-item.sel { background: var(--color-accent-100, #22261d); border-left-color: var(--color-accent-line, #9bb943); }
.rg-head { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin-bottom: 5px; font: 600 var(--font-size-meta, 11px)/1.4 var(--font-mono, ui-monospace, Consolas, monospace); color: var(--muted, #8d9286); }
.rg-head .rg-id { color: var(--ink, #eef0e8); font-weight: 700; }
.rg-head select { min-height: 20px; font-size: var(--font-size-meta, 11px); }
.rg-chip { padding: 0 5px; border: 1px solid var(--line, #3a3e35); font: 700 var(--font-size-meta, 11px)/15px var(--font-mono, ui-monospace, Consolas, monospace); }   /* no all-caps (G1d) */
.rg-chip.ok { border-color: var(--color-accent-line, #6f8530); color: var(--color-accent-ink, #9bb943); }
.rg-chip.wait { border-color: var(--color-warning, #8a6a1c); color: var(--color-warning, #d9a62b); }
.rg-chip.bad { border-color: var(--color-danger, #a8412f); color: var(--color-danger, #e0674f); }
.rg-item label { display: block; margin: 0 0 2px; color: var(--muted, #8d9286); font: 600 var(--font-size-meta, 11px)/1.4 var(--font-mono, ui-monospace, Consolas, monospace); }   /* no all-caps (G1d) */
.rg-item textarea { width: 100%; resize: vertical; box-sizing: border-box; padding: 4px 6px; border: 1px solid var(--line, #30332c); border-radius: 2px;
  background: var(--color-bg, #151713); color: var(--ink, #eef0e8); font-family: inherit; font-size: 12px; line-height: 1.4; }
.rg-item textarea:focus { outline: none; border-color: var(--color-accent-line, #9bb943); }
.rg-item textarea.orig { min-height: 30px; color: var(--muted, #b9bdb2); font-size: 11px; }
.rg-item textarea.tr { min-height: 40px; border-color: var(--color-accent-200, #46542a); }
.rg-meta { margin-top: 3px; color: var(--muted, #8d9286); font-size: var(--font-size-meta, 11px); }
.rg-meta b { color: var(--color-warning, #d9a62b); font-weight: 600; }
.rg-acts { display: grid; gap: 4px; align-content: start; }
.rg-acts button { min-height: 22px; padding: 0 6px; font-size: var(--font-size-meta, 11px); }
.rg-foot { display: flex; flex-wrap: wrap; gap: 6px; padding: 8px; border-top: 1px solid var(--line, #30332c); }
.rg-foot .rg-place { flex: 1 1 100%; min-height: 30px; }
/* one solid action per screen (DESIGN.md 7.1): "Translate page" stays solid, "Place on page" is marked */
.rg-panel .rg-foot button.rg-place.primary { background: var(--color-accent-100, #9bb943); border-color: var(--color-accent-line, #9bb943); color: var(--color-accent-ink, #10130b); }
.rg-item.review { border-left-color: var(--color-warning, #d9a62b); background: color-mix(in srgb, var(--color-warning, #d9a62b) 12%, var(--panel, #26220f)); }
.rg-item.ignored { opacity: .6; }
.rg-chip.rev { border-color: var(--color-warning, #d9a62b); background: var(--color-warning, #d9a62b); color: var(--color-accent-on, #10130b); }
.rg-panel .rg-head button.rg-pick { min-height: 18px; padding: 0 4px; border-color: transparent; background: transparent; color: var(--ink, #eef0e8); font: 700 var(--font-size-meta, 11px)/1.4 var(--font-mono, ui-monospace, Consolas, monospace); }
.rg-nav { gap: 4px; }
.rg-nav .rg-prog { flex: 1 1 100%; color: var(--muted, #a9ada2); font: 600 var(--font-size-meta, 11px)/1.4 var(--font-mono, ui-monospace, Consolas, monospace); }
.rg-prop { margin-top: 5px; padding: 5px 6px; border: 1px dashed var(--color-warning, #d9a62b); background: color-mix(in srgb, var(--color-warning, #d9a62b) 12%, var(--panel, #1d1a0d)); color: var(--ink, #eef0e8); font-size: 12px; line-height: 1.4; white-space: pre-wrap; }
.rg-prop small, .rg-ai small { display: block; color: var(--muted, #a9ada2); font-size: var(--font-size-meta, 11px); }
.rg-prop button { margin: 4px 4px 0 0; }
.rg-ai { max-height: 42%; overflow-y: auto; padding: 8px; border-top: 1px solid var(--line, #30332c); background: var(--panel, #1a1d17); }
.rg-ai[hidden] { display: none; }
.rg-ai h4 { margin: 0 0 4px; font: 700 11px/1.4 var(--font-mono, ui-monospace, Consolas, monospace); color: var(--color-accent-ink, #d8fa67); }
.rg-ai .box { margin: 2px 0 6px; padding: 4px 6px; border: 1px solid var(--line, #30332c); background: var(--color-bg, #151713); white-space: pre-wrap; font-size: 12px; line-height: 1.4; min-height: 16px; }
.rg-ai .box.new { border-color: var(--color-warning, #d9a62b); }
.rg-ai input[type="text"] { width: 100%; box-sizing: border-box; min-height: 26px; padding: 0 6px; border: 1px solid var(--line, #3a3e35); border-radius: 3px; background: var(--color-bg, #151713); color: var(--ink, #eef0e8); font: inherit; }
.rg-ai .row { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0; }
.rg-ai ol { margin: 4px 0 0; padding: 0; list-style: none; }
.rg-ai li { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 4px; align-items: center; padding: 3px 0; border-top: 1px solid var(--line, #262921); }
.rg-ai li > span:first-child { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rg-ai .cmp { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
/* regions drawn on the page */
.rg-layer { position: absolute; z-index: 6; pointer-events: none; overflow: visible; }
.rg-layer polygon.cut { stroke: #8d9286; stroke-dasharray: 3 4; opacity: .55; }
.rg-cut { display: block; width: 100%; padding: 3px 8px; border: 0; border-bottom: 1px solid #262921; background: transparent; color: #8d9286; font: var(--font-size-meta, 11px)/1.4 var(--font-mono, ui-monospace, Consolas, monospace); text-align: left; cursor: pointer; }
.rg-cut:hover { color: #eef0e8; }
.rg-layer svg { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }
.rg-layer polygon { fill: transparent; stroke-width: 2; vector-effect: non-scaling-stroke; pointer-events: visiblePainted; cursor: pointer; }
.rg-layer polygon:hover, .rg-layer polygon.sel { fill: #ffffff22; stroke-width: 3; }
.rg-layer .k-speech { stroke: #4cc27a; } .rg-layer .k-thought { stroke: #c26bd8; } .rg-layer .k-narration { stroke: #e39a2b; } .rg-layer .k-free { stroke: #e0674f; stroke-dasharray: 6 4; }
.rg-tag { position: absolute; padding: 0 4px; font: 700 var(--font-size-meta, 11px)/15px var(--font-mono, ui-monospace, Consolas, monospace); color: #10130b; pointer-events: auto; cursor: pointer; white-space: nowrap; }
.rg-tag.k-speech { background: #4cc27a; } .rg-tag.k-thought { background: #c26bd8; } .rg-tag.k-narration { background: #e39a2b; } .rg-tag.k-free { background: #e0674f; }
.rg-tag.pending::after { content: " · to clean"; }
.rg-layer.adding { pointer-events: auto; cursor: crosshair; background: var(--color-accent-tint, #9bb9430d); }
.rg-box { position: absolute; box-sizing: border-box; border: 2px solid #e0b13a; background: #e0b13a14; pointer-events: auto; cursor: move; touch-action: none; }
.rg-box.sel { background: #e0b13a33; }
.rg-box .rg-del { position: absolute; right: -2px; top: -18px; width: 16px; height: 16px; padding: 0; border: 0; border-radius: 0; background: #c8553d;
  color: #fff; font: 700 11px/16px sans-serif; cursor: pointer; }
.rg-box .rg-h { position: absolute; width: 10px; height: 10px; background: #fff; border: 2px solid #e0b13a; box-sizing: border-box; }
.rg-box .rg-h[data-h="nw"] { left: -6px; top: -6px; cursor: nwse-resize; } .rg-box .rg-h[data-h="se"] { right: -6px; bottom: -6px; cursor: nwse-resize; }
.rg-box .rg-h[data-h="ne"] { right: -6px; top: -6px; cursor: nesw-resize; } .rg-box .rg-h[data-h="sw"] { left: -6px; bottom: -6px; cursor: nesw-resize; }
.rg-draft { position: absolute; border: 2px dashed var(--color-accent-line, #9bb943); pointer-events: none; }
/* chapter processing (queue) */
.rg-queue[hidden] { display: none; }
/* The report sits under the page rows of the dock: with little height it was squeezed and spilled over the panel foot.
   Now it keeps its content height (the page list at least a few rows) and the panel scrolls. */
.rg-queue { display: flex; flex-direction: column; }   /* normal flow, no absolute/fixed parts: each block keeps its own room */
.rg-queue > .rg-qlist { flex: 1 0 auto; min-height: 132px; }
.rg-queue .rg-qhead { display: flex; flex-direction: column; gap: 3px; padding: 8px; border-bottom: 1px solid var(--line, #30332c); min-width: 0; overflow-wrap: anywhere; }
.rg-queue .rg-qhead b { display: block; font: 700 11px/1.4 var(--font-mono, ui-monospace, Consolas, monospace); color: var(--ink, #eef0e8); }
.rg-queue .rg-qhead small { display: block; color: var(--muted, #a9ada2); font-size: var(--font-size-meta, 11px); line-height: 1.4; }   /* a bare <small> fell to the browser's ~9px */
/* long labels wrap inside the dock instead of running out of it */
.rg-queue button, .rg-foot button { max-width: 100%; white-space: normal; line-height: 1.4; text-align: center; }
.rg-queue .rg-qhead small:empty { display: none; }
.rg-qbar { height: 5px; margin-top: 6px; background: var(--line, #30332c); }
.rg-qbar i { display: block; height: 100%; background: var(--color-accent, #9bb943); transition: width .2s; }
.rg-qlist { overflow-y: auto; min-height: 0; }
.rg-qrow { display: grid; grid-template-columns: 34px minmax(0, 1fr) auto; gap: 6px; align-items: center; padding: 5px 8px; border-bottom: 1px solid var(--line, #262921); font-size: var(--font-size-meta, 11px); }
.rg-qrow.cur { background: var(--color-accent-100, #2a2d16); }
.rg-qrow.sel { box-shadow: inset 3px 0 0 var(--color-accent-line, #9bb943); }
.rg-qrow.skip { opacity: .55; }
.rg-qrow .rg-qn { font: 700 var(--font-size-meta, 11px)/1 var(--font-mono, ui-monospace, Consolas, monospace); color: var(--ink, #eef0e8); }
.rg-qrow .rg-qinfo { color: var(--muted, #a9ada2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rg-qrow .rg-qinfo .flag { color: var(--color-warning, #e0b13a); }
.rg-qrow .rg-qinfo .done { color: var(--color-accent-ink, #9bb943); }
.rg-qrow button { min-height: 20px; padding: 0 5px; font-size: var(--font-size-meta, 11px); }
.rg-qfoot { display: flex; flex-wrap: wrap; gap: 6px; padding: 8px; border-top: 1px solid var(--line, #30332c); }
.rg-lock { margin: 6px 8px; padding: 8px; border: 1px solid var(--color-warning, #6f5a1d); border-radius: 4px; background: color-mix(in srgb, var(--color-warning, #d9a62b) 12%, var(--panel, #2a2412)); color: var(--ink, #ecd9a0); font-size: 11px; line-height: 1.4; }
.rg-lock .rg-tools { padding: 6px 0 0; }
.rg-summary { display: block; color: var(--muted, #a9ada2); }
dialog.rg-choice { max-width: 460px; padding: 18px; border: 1px solid var(--line, #4a4e43); border-radius: 8px; box-shadow: var(--shadow-float, none); background: var(--panel, #1c1e19); color: var(--ink, #eef0e8); font: 12px/1.45 var(--font-sans, system-ui, sans-serif); }
dialog.rg-choice::backdrop { background: rgba(0, 0, 0, .6); }
dialog.rg-choice h3 { margin: 0 0 10px; font-size: 14px; }
dialog.rg-choice button { display: block; width: 100%; margin: 6px 0; padding: 8px 10px; text-align: left; cursor: pointer;
  border: 1px solid var(--line, #4a4e43); border-radius: 4px; background: var(--panel, #2a2d25); color: var(--ink, #eef0e8); font: inherit; }
dialog.rg-choice button:hover, dialog.rg-choice button:focus-visible { border-color: var(--color-accent-line, #c8e05a); background: var(--color-surface-hover, #33372d); }
dialog.rg-choice small { display: block; color: var(--muted, #a9ada2); font-size: var(--font-size-meta, 11px); font-weight: 400; }
dialog.rg-choice p { margin: 10px 0 0; color: var(--muted, #a9ada2); }
`;

// lazy-images swaps far pages for a 1px placeholder: not a real size.
const isLoaded = img => Boolean(img && !img.dataset.lazySrc && img.naturalWidth > 1);
const KINDS = { speech: "Speech", thought: "Thought", narration: "Narration", free: "Free text" };
const LANG = { en: "EN", ja: "JA", ko: "KO", "zh-CN": "ZH", "pt-BR": "PT-BR", es: "ES", fr: "FR", auto: "AUTO" };
const short = code => LANG[code] || String(code || "?").toUpperCase();
const ENGINE_NAMES = { online: "online", argos: "Argos · offline", "opus-light": "OPUS light · offline", "opus-big": "OPUS big · offline",
  api: "your API key", "api:auto": "AI Manager (auto)" };
const engineName = e => ENGINE_NAMES[e] || (String(e || "").startsWith("api:") ? `API · ${e.slice(4)}` : e);
const isApi = e => e === "api" || String(e || "").startsWith("api:");
// External-provider errors that make every following page fail too: stop the chapter run.
// Saved as translated but still in Chinese/Japanese/Korean for a Latin-alphabet target (older projects): a failure
// the server's "retry failed" picks up too (toonix/api/scanner.py _left_in_source).
const LATIN_TARGETS = ["pt-BR", "en", "es", "fr", "de", "it", "id"];
const CJK = /[぀-ヿ㐀-鿿가-힯豈-﫿]/;
const leftInSourceFor = target => r => ["translated", "review"].includes(r.translate) && LATIN_TARGETS.includes(target || "pt-BR")
  && CJK.test(r.translation || "");

const STOP_CODES = new Set(["auth_failed", "quota_exceeded", "provider_not_configured", "model_not_found", "model_unavailable_for_account", "model_not_installed", "empty_response", "provider_bad_response"]);
const usageText = u => !u ? "" : (u.input_tokens ? `${u.input_tokens + u.output_tokens} tokens` : u.characters ? `${u.characters} chars` : "")
  + (u.cost !== null && u.cost !== undefined ? ` · US$ ${Number(u.cost).toFixed(5)}` : "");
const MIN_BOX = 12;
const DONE = ["translated", "edited", "review"];          // review = translated, flagged for a second look
const ORIGINS = { auto: "automatic", manual: "typed by you", retranslate: "retranslated", restore: "restored", ai_suggestion: "AI suggestion" };
const dateText = at => at ? new Date(at * 1000).toLocaleString([], { dateStyle: "short", timeStyle: "short" }) : "";
const handWritten = r => r.translation_origin === "manual" || r.translate === "edited";
const attemptsText = list => (list || []).filter(a => a?.code).map(a => `${a.provider || "?"}: ${a.code}`).slice(0, 4).join(", ");
const via = o => [o?.engine && engineName(o.engine), o?.model, o?.provider].filter(Boolean).join(" · ");

export function createRegionsPanel({ host, api, getBatchId, getPages, pane, typesetter, toast, onError, cleaner = null,
                                     storage = null, settings = null, onStatus = () => {} }) {
  const remember = {
    get: (key, fallback) => { try { return storage?.get(key, fallback) ?? fallback; } catch { return fallback; } },
    set: (key, value) => { try { storage?.set(key, value); } catch { /* optional */ } },
  };
  const option = (key, fallback) => { try { return settings?.get(key) ?? fallback; } catch { return fallback; } };
  const auto = () => option("autoTranslate", true) !== false;
  const mtOptions = () => ({ source: option("translateSource", "auto") || "auto", target: option("translateTarget", "pt-BR") || "pt-BR",
    engine: remember.get("ai-management", "manual") === "router" ? "api:auto" : option("translateEngine", "argos") || "argos", context: option("translateContext", true) !== false });
  const canClean = typeof api.cleanRegions === "function";
  // A provider error that will repeat for every region (model not available, bad key, no quota) pauses the
  // AUTOMATIC translations of this page session. A manual Translate press retries; settings changes reset it.
  let blocked = null;

  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);
  const root = document.createElement("div");
  root.className = "rg-panel";
  root.innerHTML = `
    <div class="rg-bar"><strong data-r="page">Page —</strong><span class="rg-spacer"></span>
      <button type="button" data-r="prev" title="Previous page ( Alt+[ )">‹</button><button type="button" data-r="next" title="Next page ( Alt+] )">›</button>
      <span class="rg-src" role="group" aria-label="Page source">
        <button type="button" data-src="cleaner" title="Follow the page open in the cleaner">Cleaner</button>
        <button type="button" data-src="view" title="Follow the page in the translation view">View</button>
      </span></div>
    <div class="rg-tools" role="group" aria-label="Work mode">
      <span class="rg-src"><button type="button" data-wm="interactive" aria-pressed="false" title="Work region by region with the AI assistant">Interactive</button>
        <button type="button" data-wm="auto" aria-pressed="false" title="Chapter processing queue and report">Chapter overview</button></span>
      <span class="rg-src" role="group" aria-label="AI management" data-r="aimgmt" hidden>
        <button type="button" data-am="router" aria-pressed="false" title="Smart AI Router picks the provider and model">AI Router</button>
        <button type="button" data-am="manual" aria-pressed="false" title="Use the engine and model selected in Settings">Manual</button></span></div>
    <div class="rg-lock" data-r="lock" role="status" hidden>
      <span data-r="locktext"></span>
      <div class="rg-tools"><button type="button" data-r="resume">Resume</button>
        <button type="button" data-r="finish" title="Unlock editing now and leave the pending regions for later">Finish anyway</button></div></div>
    <div class="rg-lang" data-r="lang"><b>—</b><span data-r="langtext">Scroll to a page to see its regions.</span></div>
    <div class="rg-tools">
      <button type="button" class="primary" data-r="translate" title="Read every region (OCR), translate it and place the text">Translate page</button>
      <button type="button" data-r="clean" title="Clean the regions marked “to clean” on this page">Clean pending</button>
      <button type="button" data-r="rescan" title="Run the scanner again on this page (manual and corrected regions are kept)">Scan again</button>
      <button type="button" data-r="stop" hidden title="Stop the translation by your API provider (lines already translated are kept)">Stop</button>
    </div>
    <div class="rg-tools">
      <button type="button" data-r="show" aria-pressed="true" title="Show the regions on the page">Regions</button>
      <button type="button" data-r="edit" aria-pressed="false" title="Move, resize or delete the boxes on the page">Edit boxes</button>
      <button type="button" data-r="add" aria-pressed="false" title="Drag on the page to add a region">+ Region</button>
      <span class="rg-spacer"></span>
      <button type="button" data-r="chapter" title="Chapter report and processing queue: progress, pages to review, remove or delete pages">Chapter…</button>
    </div>
    <div class="rg-tools">
      <button type="button" data-r="retrans" title="Translate this page again as PROPOSALS: your current text stays until you accept each one">Retranslate page</button>
      <button type="button" data-r="retry" title="Translate again only the lines that failed on this page">Retry failed only</button>
      <button type="button" data-r="acceptall" title="Accept every pending proposal of this page (the old text stays in each history)">Accept all proposals</button>
      <button type="button" data-r="aiocr" title="Send image crops of the regions the OCR read badly (nothing read or low confidence) to the AI model chosen in Settings → Cleaning · OCR. Its readings come back as suggestions you accept or reject">AI OCR</button>
    </div>
    <div class="rg-tools rg-nav" role="group" aria-label="Region navigation">
      <button type="button" data-r="prevreg" title="Previous region ( [ )">‹ Region</button>
      <button type="button" data-r="nextreg" title="Next region ( ] )">Region ›</button>
      <button type="button" data-r="autoscroll" aria-pressed="true" title="Center the selected region on the page when you select or step to it">Auto-scroll</button>
      <span class="rg-prog" data-r="progress" aria-live="polite"></span>
    </div>
    <div class="rg-list" data-r="list"><div class="rg-status">Open a chapter to see its regions.</div></div>
    <div class="rg-queue" data-r="queue" hidden>
      <div class="rg-qhead"><b data-q="title">Chapter</b><small data-q="sub"></small><small class="rg-summary" data-q="summary" aria-live="polite"></small><div class="rg-qbar"><i data-q="bar" style="width:0"></i></div></div>
      <div class="rg-tools"><button type="button" class="primary" data-q="run">Translate pending</button>
        <button type="button" data-q="rerun" title="Translate every page again with the language and engine selected now (originals are kept)">Retranslate chapter</button>
        <button type="button" data-q="retry" title="Translate again only the failed lines, on the pages that have some">Retry failed only</button>
        <button type="button" data-q="runclean">Clean pending</button>
        <button type="button" data-q="aiocr" title="AI OCR on the regions the OCR read badly, on every page that has some (crops only, after a cost estimate)">AI OCR</button>
        <button type="button" data-q="stop" hidden>Stop</button>
        <span class="rg-spacer"></span><button type="button" data-q="back">Back to regions</button></div>
      <div class="rg-qlist" data-q="list"></div>
      <div class="rg-qfoot"><button type="button" data-q="open" disabled>Open page</button>
        <button type="button" data-q="skip" disabled title="Remove from the queue (the page stays in the chapter)">Remove from queue</button>
        <button type="button" data-q="delete" disabled title="Delete the page from the chapter for good">Delete page</button>
        <span class="rg-spacer"></span><small class="ap-note" data-q="legend">Select a page</small></div>
    </div>
    <div class="rg-ai" data-r="ai" hidden aria-label="AI assistant for the selected region"></div>
    <div class="rg-foot">
      <button type="button" data-r="copy-orig">Copy originals</button>
      <button type="button" data-r="copy-tr">Copy translations</button>
      <button type="button" class="rg-place primary" data-r="place" title="Put the translations in their balloons as text boxes">Place on page</button>
    </div>`;
  host.append(root);
  const $ = name => root.querySelector(`[data-r="${name}"]`);
  if (!canClean) { $("clean").hidden = true; root.querySelector('[data-q="runclean"]').hidden = true; }
  const Q = name => root.querySelector(`[data-q="${name}"]`);

  let active = false, visible = false;
  let page = null;
  let doc = null;                 // {regions, ...} from the server
  let selected = null;            // region id
  let showRegions = remember.get("show-regions", true) !== false;
  let editing = false, adding = false;
  let busy = "";                  // "", "load", "ocr", "translate", "clean", "chapter"
  let lastError = null, lastInfo = null;
  let autoScroll = remember.get("auto-scroll", true) !== false;
  let aiInstruction = "", aiCompare = null, bulk = false;
  const aiWorking = new Set();    // "page:region": only that region is busy, everything else stays editable
  const hasAi = ["acceptProposal", "rejectProposal", "restoreHistory"].every(name => typeof api[name] === "function");
  let request = 0;
  let chapterStop = false;
  // Work mode of the open chapter, stored on the server: {work_mode: interactive|auto|null, initial_translation_done}.
  // Locked = the first full translation (mode "auto") is not finished: looking around is allowed, editing is not.
  let cs = null, csBatch = null, csLoading = null, touchTimer = 0;
  const locked = () => cs?.work_mode === "auto" && !cs.initial_translation_done;
  let mode = cleaner ? (remember.get("ocr-source", "cleaner") === "view" ? "view" : "cleaner") : "view";
  // Cut-outs (part_of) of a balloon that crosses a page seam are read-only: never in lists, counts, queues or calls.
  const regions = () => (doc?.regions || []).filter(r => !r.part_of);
  const cuts = () => (doc?.regions || []).filter(r => r.part_of);
  const finite = box => Array.isArray(box) && box.length >= 4 && box.every(Number.isFinite);
  const byId = id => regions().find(r => r.id === id);
  const escapeHtml = text => String(text ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

  async function copy(text) {
    try { await navigator.clipboard.writeText(text); toast("Copied to the clipboard."); }
    catch { toast("The browser blocked the clipboard: select the text and press Ctrl+C."); }
  }

  // ---- rendering ---------------------------------------------------------------------------------
  function setLang(tone, head, text) {
    const el = $("lang");
    el.dataset.tone = tone;
    el.querySelector("b").textContent = head;
    $("langtext").textContent = text;
  }

  // A translation written for another target language is old for the language selected now.
  const outdatedCount = list => list.filter(r => DONE.includes(r.translate)
    && (r.translation_target || "pt-BR") !== mtOptions().target).length;

  function renderLang() {
    const t = mtOptions();
    if (busy === "load") return setLang("busy", "Detection", `Finding the balloons of page ${page}…`);
    if (busy === "translate" || busy === "ocr") return setLang("busy", busy === "ocr" ? "OCR" : `${short(t.source)} → ${short(t.target)}`,
      busy === "ocr" ? "Reading the text of each region…" : `Reading and translating (${engineName(t.engine)})…${isApi(t.engine) ? " · Stop keeps what is done" : ""}`);
    if (busy === "clean") return setLang("busy", "Cleaning", "Cleaning the regions…");
    if (busy === "model") return setLang("busy", "Model", lastInfo || "Downloading the translation model…");
    if (busy === "chapter") return setLang("busy", "Chapter", lastInfo || "Working on the chapter…");
    if (!page) return setLang("idle", "—", "Scroll to a page to see its regions.");
    if (lastError) return setLang("error", "Error", lastError);
    const list = regions();
    if (!list.length) return setLang("idle", "Detection", "No regions found. Use + Region to add one.");
    const translated = list.filter(r => DONE.includes(r.translate)).length;
    const pending = list.filter(r => r.clean === "pending").length;
    const kinds = Object.entries(list.reduce((acc, r) => ({ ...acc, [r.kind]: (acc[r.kind] || 0) + 1 }), {}))
      .map(([k, n]) => `${n} ${KINDS[k].toLowerCase()}`).join(", ");
    const outdated = outdatedCount(list);
    setLang(outdated ? "busy" : translated ? "ok" : "idle", list.length === 1 ? "1 region" : `${list.length} regions`,   // no all-caps (G1d)
      `${kinds} · ${translated}/${list.length} translated · ${pending} to clean`
      + (outdated ? ` · ${outdated} translated for another language: press Translate again` : "") + (lastInfo ? ` · ${lastInfo}` : ""));
  }

  const leftInSource = r => leftInSourceFor(mtOptions().target)(r);

  function renderButtons() {
    const list = regions();
    const pending = list.filter(r => r.clean === "pending").length;
    $("translate").disabled = !page || Boolean(busy);
    $("translate").textContent = list.some(r => DONE.includes(r.translate)) ? "Translate again" : "Translate page";
    $("clean").disabled = !page || !pending || Boolean(busy);
    $("clean").textContent = pending ? `Clean pending (${pending})` : "Clean pending";
    $("rescan").disabled = !page || Boolean(busy);
    $("stop").hidden = !(busy === "translate" && isApi(mtOptions().engine));
    $("copy-orig").disabled = !list.some(r => r.text);
    $("copy-tr").disabled = !list.some(r => r.translation);
    $("place").disabled = !list.some(r => r.translation) || Boolean(busy);
    $("edit").disabled = $("add").disabled = !page;
    $("chapter").disabled = !getBatchId();
    $("show").setAttribute("aria-pressed", String(showRegions));
    const failed = list.filter(r => r.translate === "failed" || leftInSource(r)).length, proposals = list.filter(r => r.proposal).length;
    const toAi = list.filter(needsAiOcr).length;        // the server also reads unread regions first, so it stays enabled
    $("aiocr").disabled = !page || Boolean(busy);
    $("aiocr").textContent = toAi ? `AI OCR (${toAi})` : "AI OCR";
    $("retrans").disabled = !page || Boolean(busy) || !list.some(r => r.text?.trim());
    $("retry").disabled = !page || Boolean(busy) || !failed;
    $("retry").textContent = failed ? `Retry failed only (${failed})` : "Retry failed only";
    $("acceptall").hidden = !hasAi;
    $("acceptall").disabled = !proposals || bulk;
    $("acceptall").textContent = proposals ? `Accept all proposals (${proposals})` : "Accept all proposals";
    $("prevreg").disabled = $("nextreg").disabled = !page || !list.length;
    $("autoscroll").setAttribute("aria-pressed", String(autoScroll));
    const reviewN = list.filter(r => r.translate === "review" || r.rescan_orphan).length;
    const at = list.findIndex(r => r.id === selected), count = state => list.filter(r => r.translate === state).length;
    $("progress").textContent = page
      ? `region ${at >= 0 ? at + 1 : "—"} of ${list.length} · page ${page} of ${(getPages() || []).length} · ${list.filter(r => DONE.includes(r.translate)).length} translated · ${failed} failed`
        + (reviewN ? ` · ${reviewN} to review` : "") + (count("ignored") ? ` · ${count("ignored")} ignored` : "")
      : "";
  }

  function chip(label, value, tone) { return `<span class="rg-chip ${tone}" title="${label}">${label}: ${value}</span>`; }

  function itemHtml(r, i) {
    const [x0, y0, x1, y1] = r.box;
    const cleanTone = r.clean === "cleaned" ? "ok" : r.clean === "pending" ? "wait" : "";
    const trTone = r.translate === "review" ? "rev" : DONE.includes(r.translate) ? "ok" : r.translate === "failed" ? "bad" : r.translate === "read" ? "wait" : "";
    const meta = r.translate_error && r.translate_error_kind === "content_blocked"
      ? `<b>refused by the provider's content policy (nothing was censored or changed): ${escapeHtml(r.translate_error)}</b>`
      : r.translate_error ? `<b>translation failed: ${escapeHtml(r.translate_error)}</b>` : r.translation_stale ? "<b>original changed: translate again</b>"
      : r.text && r.ocr_engine === "ai-assist" ? "AI reading accepted"
      : r.text ? `OCR ${Math.round((r.ocr_confidence || 0) * 100)}%${r.engine ? ` · ${escapeHtml(via(r))}` : ""}${r.source === "manual" ? " · added by you" : ""}`
      : r.ocr_confidence !== null && r.ocr_confidence !== undefined ? "the OCR found no text here: try AI OCR or type it"
      : r.source === "manual" ? "added by you · not read yet" : "not read yet";
    const ocrProposal = r.ocr_proposal ? `<div class="rg-prop"><small>AI reading of the original${r.ocr_proposal.model ? ` · ${escapeHtml(r.ocr_proposal.provider || "")} · ${escapeHtml(r.ocr_proposal.model)}` : ""}</small>${escapeHtml(r.ocr_proposal.text || "(no text)")}
          <div><button type="button" class="primary" data-act="ocr-accept" title="Use this reading as the original text (the translation is then marked to translate again)">Accept</button><button type="button" data-act="ocr-reject">Reject</button></div></div>` : "";
    const proposal = hasAi && r.proposal ? `<div class="rg-prop"><small>Suggestion${via(r.proposal) ? ` · ${escapeHtml(via(r.proposal))}` : ""}</small>${escapeHtml(r.proposal.translation)}
          <div><button type="button" class="primary" data-act="accept" title="Use the suggestion; the current text goes to the history">Accept</button><button type="button" data-act="reject">Reject</button></div></div>` : "";
    return `<div class="rg-item ${r.id === selected ? "sel" : ""} ${r.translate === "review" ? "review" : ""} ${r.translate === "ignored" ? "ignored" : ""}" data-id="${r.id}">
      <div>
        <div class="rg-head"><button type="button" class="rg-pick rg-id" data-act="pick" title="Select this region and show it on the page">#${i + 1}</button>
          <select data-kind="${r.id}" title="Kind of region">${Object.entries(KINDS).map(([k, l]) => `<option value="${k}" ${k === r.kind ? "selected" : ""}>${l}</option>`).join("")}</select>
          <span title="Position and size on the page (pixels)">${x0},${y0} · ${x1 - x0}×${y1 - y0}</span>
          ${chip("clean", r.clean, cleanTone)}${chip("text", r.translate, trTone)}${r.translate === "failed" && r.translate_error_kind === "content_blocked" ? '<span class="rg-chip bad" title="The provider\'s content policy refused this line. Retry failed only with another model or provider (Settings → AI providers shows the +18 label of each model).">BLOCKED BY POLICY</span>' : ""}${r.rescan_orphan ? '<span class="rg-chip bad" title="Scan again could not match this region; check it or delete it">STALE: check</span>' : ""}</div>
        <label>Translation · ${short(mtOptions().target)}</label>
        <textarea class="tr" rows="2" data-tr="${r.id}" spellcheck="true" placeholder="${busy === "translate" ? "translating…" : "type the translation"}">${escapeHtml(r.translation || "")}</textarea>
        ${proposal}
        <label style="margin-top:5px">Original${r.lang ? ` · ${short(r.lang)}` : ""}</label>
        <textarea class="orig" rows="2" data-orig="${r.id}" spellcheck="false">${escapeHtml(r.text || "")}</textarea>
        ${ocrProposal}
        <div class="rg-meta">${meta}</div>
      </div>
      <div class="rg-acts">
        <button type="button" data-act="ocr" title="Read this region again (OCR)">OCR</button>
        <button type="button" data-act="aiocr" title="Ask the AI model of Settings → Cleaning · OCR to read this region (sends a crop of it); the answer is a suggestion">AI</button>
        <button type="button" data-act="translate" title="${hasAi && (r.translation || "").trim() ? "Translate this region again as a suggestion you accept or reject" : "Translate this region"}">↻ Tr</button>
        <button type="button" data-act="ignore" title="${r.translate === "ignored" ? "Translate this region with the others again" : "Leave this region out of page and chapter translation"}">${r.translate === "ignored" ? "Unignore" : "Ignore"}</button>
        <button type="button" data-act="review" ${r.translate === "ignored" ? "disabled" : ""} title="Flag this line to check it later (it still counts as translated)">${r.translate === "review" ? "Unmark" : "Review"}</button>
        ${canClean ? `<button type="button" data-act="clean" title="${r.clean === "cleaned" ? "Clean this region again" : "Clean this region now"}">${r.clean === "cleaned" ? "Re-clean" : "Clean"}</button>
          <button type="button" data-act="skip" title="${r.clean === "skipped" ? "Clean this region with the others again" : "Never clean this region"}">${r.clean === "skipped" ? "Unskip" : "Skip"}</button>` : ""}
        <button type="button" data-act="copy" ${r.translation || r.text ? "" : "disabled"}>Copy</button>
        <button type="button" data-act="delete" title="Delete this region">×</button>
      </div>
    </div>`;
  }

  const cutsHtml = () => cuts().map(r => `<button type="button" class="rg-cut" data-owner="${escapeHtml(r.part_of)}" data-owner-page="${Number(r.owner_page) || 0}" title="Select the balloon this piece belongs to">continues from page ${Number(r.owner_page) || "?"} · #${escapeHtml(r.part_of)}</button>`).join("");

  function render() {
    $("page").textContent = page ? `Page ${page}` : "Page —";
    renderLang();
    renderButtons();
    renderLayer();
    keepFocus(() => {
      renderAi();
      if (!page) return;
      if (busy === "load") { $("list").innerHTML = `<div class="rg-status">Finding the balloons of page ${page}…</div>`; return; }
      if (!doc) return;
      $("list").innerHTML = cutsHtml() + (regions().length ? regions().map(itemHtml).join("")
        : '<div class="rg-status">No regions on this page. Use “+ Region” to draw one around a balloon.</div>');
    });
    renderMode();
  }

  // ---- work mode: first choice, lock while the full translation runs, free switch afterwards ---------------
  /** Toggle + lock banner; while locked also disables every control that edits or asks the AI (pick/navigation stay). */
  function renderMode() {
    const lock = locked(), overview = !$("queue").hidden;
    root.querySelectorAll("[data-wm]").forEach(b => {
      b.setAttribute("aria-pressed", String(b.dataset.wm === (overview ? "auto" : "interactive")));
      b.disabled = !cs || (lock && b.dataset.wm === "interactive");
    });
    $("aimgmt").hidden = !router;
    if (router) root.querySelectorAll("[data-am]").forEach(b => {
      b.setAttribute("aria-pressed", String(b.dataset.am === remember.get("ai-management", "manual")));
      b.disabled = b.dataset.am === "router" && !routerOk();
      if (b.dataset.am === "router" && !routerOk()) b.title = ROUTER_NEEDS_KEY;
    });
    $("lock").hidden = !lock;
    if (!lock) return;
    $("locktext").textContent = queue.running
      ? "Translating the whole chapter first. Editing, approving and the AI assistant unlock when it finishes; you can still look around, or Stop."
      : "The first full translation is not finished (stopped or paused). Editing, approving and the AI assistant stay locked. Resume it, or finish anyway to unlock and leave the pending regions for later.";
    $("resume").disabled = $("finish").disabled = queue.running;
    for (const n of ["translate", "clean", "rescan", "edit", "add", "retrans", "retry", "acceptall", "place"]) $(n).disabled = true;
    root.querySelectorAll('.rg-item textarea, .rg-item select, .rg-item [data-act]:not([data-act="pick"]), [data-ai]').forEach(el => { el.disabled = true; });
  }

  // Smart AI Router (engine api:auto) or manual selection (engine from Settings): stored per plugin, independent of the work mode.
  let router = null;
  const ROUTER_NEEDS_KEY = "Add an API key in Settings → AI providers";
  const routerOk = () => Boolean(router?.providers?.some(p => p.eligible));
  async function loadRouter() {
    try { router = typeof api.translationRouter === "function" ? await api.translationRouter() : null; } catch { router = null; }   // fail open: Manual only
    if (!routerOk() && remember.get("ai-management", "manual") === "router") remember.set("ai-management", "manual");
    return router;
  }
  async function setAiManagement(value) {
    if (value === "router") {
      if (!routerOk()) return;
      if (router.mode === "manual") {
        try { router = await api.saveTranslationRouter({ mode: "auto" }); } catch (error) { onError(error, "Smart AI Router"); return; }
      }
    }
    remember.set("ai-management", value);
    blocked = null;
    render();
  }

  async function saveState(changes) {
    cs = { ...cs, ...changes };
    try { await api.saveChapterState(getBatchId(), changes); } catch (error) { onError(error, "Chapter mode not saved"); }
    render();
  }

  /** A is "interactive", B is "auto". The AI engine is read-only for plugins: Settings owns it, so the dialog only reports it. */
  function chooseWork() {
    return loadRouter().then(() => new Promise(resolve => {
      const d = document.createElement("dialog");
      const ok = routerOk(), now = remember.get("ai-management", "manual");
      d.className = "rg-choice";
      d.setAttribute("aria-labelledby", "rg-choice-title");
      d.innerHTML = `<h3 id="rg-choice-title">How do you want to work on this chapter?</h3>
        <button type="button" data-w="interactive" autofocus><b>Interactive assistant</b><small>Start now, region by region, with the AI helping. No full translation first.</small></button>
        <button type="button" data-w="auto"><b>Translate the whole chapter first</b><small>Every page is read and translated in the background (you can stop and resume). Editing unlocks when it finishes.</small></button>
        ${router ? `<p role="radiogroup" aria-label="AI management"><b>AI management</b> (independent of the choice above; you can change it later in the panel)
          <label style="display:block"><input type="radio" name="rg-am" value="router" ${now === "router" && ok ? "checked" : ""} ${ok ? "" : "disabled"}> Smart AI Router${ok ? "" : ` — ${ROUTER_NEEDS_KEY}`}</label>
          <label style="display:block"><input type="radio" name="rg-am" value="manual" ${now === "router" && ok ? "" : "checked"}> Manual selection (${escapeHtml(engineName(option("translateEngine", "argos")))})</label></p>` : ""}`;
      document.body.append(d);
      let choice = null;
      d.addEventListener("click", event => { const b = event.target.closest("[data-w]"); if (b) { choice = b.dataset.w; d.close(); } });
      d.addEventListener("close", async () => {
        const am = d.querySelector('input[name="rg-am"]:checked')?.value;
        d.remove();
        if (choice && am) await setAiManagement(am);
        if (choice) await saveState({ work_mode: choice, initial_translation_done: choice === "interactive" });
        resolve(choice);
      });
      d.showModal();
    }));
  }

  function refreshState() {
    const id = getBatchId();
    if (!id) return Promise.resolve();
    if (csBatch === id) return csLoading || Promise.resolve();
    csBatch = id; cs = null;
    loadRouter().then(() => render());
    csLoading = (async () => {
      const open = { work_mode: "interactive", initial_translation_done: true };    // fail open: never trap the user
      if (typeof api.chapterState !== "function") { cs = open; return; }
      try { cs = await api.chapterState(id); } catch { cs = open; return; }
      let chosenNow = false;
      if (cs.work_mode === null) {
        let translated = 0;
        try { translated = (await api.regionSummary(id, mtOptions().target)).pages.reduce((n, p) => n + (p.translated || 0), 0); } catch { /* ask */ }
        // Older chapter that already has translations: interactive, nothing to repeat, nothing blocked.
        if (translated) await saveState(open); else chosenNow = await chooseWork() === "auto";
      }
      if (cs.work_mode === "auto") {
        showQueue(true);
        if (locked() && chosenNow) runQueue("translate");     // just chosen: start; on a later visit the user presses Resume
        else if (locked()) {                                   // closed after the run ended but before it was marked done
          await loadQueue();
          if (queue.pages.length && !queue.pages.some(p => pending(p, "translate"))) await markDone();
        }
      }
    })().finally(() => { csLoading = null; render(); });
    return csLoading;
  }

  /** Only the view changes; the choice is stored. Interactive stays closed while the first full translation runs. */
  function setView(view) {
    if (view === "interactive" && locked()) { toast("Locked until the first full translation finishes."); return; }
    showQueue(view === "auto");
    if (cs && cs.work_mode !== view) saveState({ work_mode: view, ...(cs.initial_translation_done ? {} : { initial_translation_done: true }) });
    else renderMode();
  }
  const openPage = number => { if (!locked()) setView("interactive"); setMode("manual"); load(number); pane.scrollToPage(number); };

  async function markDone() {
    await saveState({ initial_translation_done: true });
    toast("Initial translation finished: both modes are unlocked.");
  }

  /** Both modes read the same server data: after a change, the chapter report catches up. */
  function touch() {
    if ($("queue").hidden) return;
    clearTimeout(touchTimer);
    touchTimer = setTimeout(() => { if (!queue.running) loadQueue(); }, 400);
  }

  /** Rebuilding the list must not take the caret away from a line the user is typing in. */
  function keepFocus(rebuild) {
    const el = document.activeElement;
    const kind = el && root.contains(el) ? ("tr" in el.dataset ? "tr" : "orig" in el.dataset ? "orig" : el.dataset.ai === "instruction" ? "ai" : null) : null;
    const range = kind ? [el.selectionStart, el.selectionEnd] : null;
    rebuild();
    if (!kind) return;
    const next = kind === "ai" ? root.querySelector('[data-ai="instruction"]') : root.querySelector(`[data-${kind}="${el.dataset[kind]}"]`);
    if (!next) return;
    next.focus({ preventScroll: true });
    try { next.setSelectionRange(...range); } catch { /* not a text field */ }
  }

  // ---- AI assistant of the selected region ----------------------------------------------------------
  function renderAi() {
    const el = $("ai"), r = byId(selected);
    el.hidden = !hasAi || !r || !page;
    if (el.hidden) return;
    const hist = r.history || [], p = r.proposal, working = aiWorking.has(`${page}:${r.id}`);
    const picked = aiCompare !== null ? hist[aiCompare] : null;
    el.innerHTML = `<h4>AI assistant · region #${regions().indexOf(r) + 1}</h4>
      <small>Original${r.lang ? ` · ${short(r.lang)}` : ""}</small><div class="box" data-no-i18n>${escapeHtml(r.text || "")}</div>
      <small>Current translation${via(r) ? ` · ${escapeHtml(via(r))}` : ""}</small><div class="box" data-no-i18n>${escapeHtml(r.translation || "")}</div>
      <small>Suggestion${p && via(p) ? ` · ${escapeHtml(via(p))}` : ""}${p?.instruction ? ` · “${escapeHtml(p.instruction)}”` : ""}</small>
      <div class="box new"${p ? " data-no-i18n" : ""}>${p ? escapeHtml(p.translation) : "No suggestion yet."}</div>
      <input type="text" data-ai="instruction" maxlength="500" aria-label="Instruction for the AI" value="${escapeHtml(aiInstruction)}" placeholder="Instruction: make it more natural, fix grammar…">
      <div class="row">
        <button type="button" class="primary" data-ai="generate" ${working || !(r.text || "").trim() ? "disabled" : ""} title="Ask the AI for a suggestion for this region only (engine selected in Settings)">${working ? "Working…" : p ? "Regenerate" : "Generate"}</button>
        <button type="button" data-ai="approve" ${p && !working ? "" : "disabled"}>Approve</button>
        <button type="button" data-ai="reject" ${p && !working ? "" : "disabled"}>Reject</button>
        <button type="button" data-ai="swap" ${hist.length && !working ? "" : "disabled"} title="Swap with the previous version; press again to redo">Undo / redo</button></div>
      ${r.translate_error ? `<small style="color:#e0674f">${escapeHtml(r.translate_error)}</small>` : ""}
      ${picked ? `<div class="cmp"><div><small>Current</small><div class="box" data-no-i18n>${escapeHtml(r.translation || "")}</div></div>
        <div><small>Selected version</small><div class="box" data-no-i18n>${escapeHtml(picked.translation)}</div></div></div>` : ""}
      ${hist.length ? `<small>History · ${hist.length} version(s), newest first</small><ol>${hist.map((h, i) => `<li>
        <span title="${escapeHtml(h.translation)}">${ORIGINS[h.origin] || escapeHtml(h.origin || "?")}${via(h) ? ` · ${escapeHtml(via(h))}` : ""} · ${dateText(h.at)} · ${escapeHtml(h.translation)}</span>
        <span><button type="button" data-ai="compare" data-i="${i}" aria-pressed="${aiCompare === i}">Compare</button> <button type="button" data-ai="restore" data-i="${i}">Restore</button></span></li>`).reverse().join("")}</ol>` : ""}`;
  }

  /** One region changed on the server: update only that region here (others keep what the user is typing). */
  function mergeRegion(number, id, result) {
    const fresh = result?.region || result?.regions?.find(r => r.id === id);
    if (number !== page || !fresh || !doc) return;
    const old = byId(id);
    doc = { ...doc, regions: doc.regions.map(r => r.id === id ? fresh : r) };
    keepFocus(() => {
      const item = root.querySelector(`.rg-item[data-id="${id}"]`);
      if (item) item.outerHTML = itemHtml(fresh, regions().indexOf(fresh));
      renderAi();
    });
    if (old?.translation !== fresh.translation && !typesetter.setOcrBoxText(page, id, fresh.translation || "") && (fresh.translation || "").trim()) placeOnPage({ quiet: true });
    renderLang(); renderButtons();
    touch();
  }

  async function aiRun(id, work) {
    const number = page, key = `${number}:${id}`;
    if (aiWorking.has(key)) return;
    aiWorking.add(key);
    renderAi();
    try { mergeRegion(number, id, await work(number)); }
    catch (error) { onError(error, "AI assistant"); }
    finally { aiWorking.delete(key); renderAi(); }
  }
  const propose = (id, origin) => aiRun(id, async number => {
    const result = await translateCall(number, [id], { asProposal: true, origin, instruction: aiInstruction.trim() });
    const fresh = result.regions?.find(r => r.id === id);
    if (fresh?.translate_error && !fresh.proposal) toast(`No suggestion: ${fresh.translate_error}`);
    else if (result.warning) toast(result.warning);     // e.g. an offline engine ignored the instruction
    return result;
  });
  const overwriteOk = async r => !handWritten(r) || await ask("This replaces a line you wrote or edited by hand.\n\nThe current text stays in the history and you can restore it. Continue?", { ok: "Replace" });
  const approve = async (id, confirmed = false) => {
    const r = byId(id);
    if (!r?.proposal || (!confirmed && !await overwriteOk(r))) return null;
    if (!byId(id)?.proposal) return null;            // accepted, rejected or read again while the question was open
    clearTimeout(saveTimers.get(id));
    return aiRun(id, number => api.acceptProposal(getBatchId(), number, id));
  };
  const reject = id => byId(id)?.proposal ? aiRun(id, number => api.rejectProposal(getBatchId(), number, id)) : null;
  const restore = (id, index) => { clearTimeout(saveTimers.get(id)); return aiRun(id, number => api.restoreHistory(getBatchId(), number, id, index)); };

  async function acceptAll() {
    const list = regions().filter(r => r.proposal);
    if (!list.length || bulk) return;
    const hand = list.filter(handWritten).length;
    if (!await ask(`Accept ${list.length} proposal(s) on page ${page}?\n\nEvery old text stays in its history.`
      + (hand ? `\n\n${hand} of them replace lines you wrote or edited by hand.` : ""), { ok: "Accept all" })) return;
    if (bulk) return;                                  // another run started while the question was open
    bulk = true; renderButtons();
    try { for (const r of list) await approve(r.id, true); } finally { bulk = false; renderButtons(); }
  }

  const askInstruction = async () => {
    const text = await askText("Optional instruction for the AI (for example “more natural”, “keep the honorifics”). Leave empty for none:", aiInstruction);
    return text === null ? null : text.trim();
  };

  async function retranslatePage() {
    const t = mtOptions(), instruction = await askInstruction();
    if (instruction === null) return;
    if (!await ask(`Translate page ${page} again to ${short(t.target)} (${engineName(t.engine)})?\n\nThe results are PROPOSALS: your current text stays until you accept each one.`, { ok: "Translate again" })) return;
    aiInstruction = instruction;
    explicitRequest = true;
    try { await translate(undefined, { asProposal: true, origin: "retranslate", instruction }); } finally { explicitRequest = false; }
  }

  // ---- regions on the page -------------------------------------------------------------------------
  const figure = () => pane.view.querySelector(`figure[data-page="${page}"]`);

  function renderLayer() {
    pane.view.querySelectorAll(".rg-layer").forEach(el => el.remove());
    if (!active || !visible || !page || !doc || (!showRegions && !editing)) return;
    const fig = figure();
    const img = fig?.querySelector("img");
    if (!img) return;
    if (!isLoaded(img)) {
      if (img.loading === "lazy") img.loading = "eager";
      img.addEventListener("load", renderLayer, { once: true });
      return;
    }
    const s = img.getBoundingClientRect().width / img.naturalWidth;
    const layer = document.createElement("div");
    layer.className = `rg-layer${adding ? " adding" : ""}`;
    Object.assign(layer.style, { left: `${img.offsetLeft}px`, top: `${img.offsetTop}px`, width: `${img.getBoundingClientRect().width}px`, height: `${img.getBoundingClientRect().height}px` });
    layer.dataset.scale = String(s);
    const list = regions();
    const points = r => (r.contour || []).filter(p => Array.isArray(p) && p.every(Number.isFinite)).map(([x, y]) => `${x * s},${y * s}`).join(" ");
    const shapes = list.map(r => `<polygon class="k-${r.kind} ${r.id === selected ? "sel" : ""}" data-id="${r.id}" points="${points(r)}"></polygon>`).join("")
      + cuts().map(r => `<polygon class="cut" data-owner="${escapeHtml(r.part_of)}" data-owner-page="${Number(r.owner_page) || 0}" points="${points(r)}"></polygon>`).join("");
    const tags = list.map((r, i) => !finite(r.box) ? "" : `<span class="rg-tag k-${r.kind} ${r.clean === "pending" ? "pending" : ""}" data-id="${r.id}"
      style="left:${r.box[0] * s}px;top:${Math.max(0, r.box[1] * s - 16)}px">#${i + 1} ${KINDS[r.kind]}</span>`).join("");
    const boxes = editing ? list.filter(r => finite(r.text_box)).map(r => {
      const [x0, y0, x1, y1] = r.text_box;
      return `<div class="rg-box ${r.id === selected ? "sel" : ""}" data-id="${r.id}" title="Lettering box: drag to move, corners to resize"
        style="left:${x0 * s}px;top:${y0 * s}px;width:${(x1 - x0) * s}px;height:${(y1 - y0) * s}px">
        <button type="button" class="rg-del" data-del="${r.id}" title="Delete region">×</button>
        <span class="rg-h" data-h="nw"></span><span class="rg-h" data-h="ne"></span><span class="rg-h" data-h="sw"></span><span class="rg-h" data-h="se"></span></div>`;
    }).join("") : "";
    layer.innerHTML = `<svg viewBox="0 0 ${img.getBoundingClientRect().width} ${img.getBoundingClientRect().height}">${shapes}</svg>${editing ? "" : tags}${boxes}`;
    fig.append(layer);
  }

  function select(id, { scroll = true, reveal = false } = {}) {
    if (id !== selected) aiCompare = null;
    selected = id;
    root.querySelectorAll(".rg-item").forEach(el => el.classList.toggle("sel", el.dataset.id === id));
    pane.view.querySelectorAll(".rg-layer [data-id]").forEach(el => el.classList.toggle("sel", el.dataset.id === id));
    const r = byId(id);
    cleaner?.highlight(r && finite(r.box) ? page : null, r?.box || null);
    if (scroll && r) root.querySelector(`.rg-item[data-id="${id}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    if (reveal && autoScroll && r && finite(r.box)) {
      if (mode === "cleaner" && cleaner && !editing) cleaner.reveal(page, r.box);
      else pane.centerBox(page, r.box);
    }
    renderAi();
    renderButtons();
  }

  // ---- stepping through regions and pages ------------------------------------------------------------
  const pick = id => select(id, { scroll: true, reveal: true });
  async function selectOwner(id, ownerPage) {
    if (ownerPage >= 1 && ownerPage !== page) await gotoPage(ownerPage);
    if (byId(id)) pick(id);
  }
  async function gotoPage(n, which) {
    if (n < 1 || n > (getPages() || []).length) return;
    setMode("manual");
    const loading = load(n);
    pane.scrollToPage(n);
    await loading;
    const list = regions();
    if (which && list.length) pick(list[which === "last" ? list.length - 1 : 0].id);
  }
  function step(delta) {
    if (!page) return;
    const list = regions(), at = list.findIndex(r => r.id === selected) + (selected ? delta : delta > 0 ? 0 : -1);
    if (at >= 0 && at < list.length) pick(list[at].id);
    else gotoPage(page + delta, delta > 0 ? "first" : "last");
  }

  // ---- server calls ----------------------------------------------------------------------------------
  function accept(result) {
    if (!Array.isArray(result?.regions)) return;
    doc = { ...doc, ...result };
    lastError = null;
    touch();
  }

  async function guard(kind, work) {
    if (busy) return null;
    busy = kind;
    render();
    onStatus({ state: "busy", page });
    try { return await work(); }
    catch (error) {
      lastError = error?.message || "Something went wrong.";
      if (["model_not_found", "auth_failed", "quota_exceeded", "provider_not_configured", "empty_response", "provider_bad_response"].includes(error?.code)) blocked = error;
      if (error?.code !== "model_not_installed") onError(error, "Regions");
      return null;
    } finally {
      busy = "";
      render();
      onStatus({ state: lastError ? "error" : "ready", page });
    }
  }

  // ---- AI OCR (Settings → OCR): crops of the regions the OCR read badly go to a vision model; the readings come back
  // as suggestions. Always: estimate first (nothing sent), the user confirms, then send. Not guard(): an AI OCR error
  // must never pause the automatic translation.
  const needsAiOcr = r => !r.part_of && r.translate !== "ignored" && !["manual", "ai-assist"].includes(r.ocr_engine)
    && r.ocr_confidence !== null && r.ocr_confidence !== undefined && (!(r.text || "").trim() || r.ocr_confidence < 0.7);
  const aiOcrQuestion = (e, pages = 1) => `Send ${e.crops} image crop(s)${pages > 1 ? ` from ${pages} pages` : ""} to ${e.provider} · ${e.model}?\n\n`
    + "Only these crops of the badly read regions leave this computer, never whole pages. The readings come back as "
    + "suggestions: nothing changes until you accept them.\n\n"
    + `About ${e.input_tokens.toLocaleString()} input + ${e.output_tokens.toLocaleString()} output tokens in ${e.requests} request(s). `
    + (e.cost === null || e.cost === undefined ? "Cost: not available (no price is known for this model)."
      : `Estimated cost: US$ ${Number(e.cost).toFixed(4)} (${e.cost_source}, approximate).`);

  async function aiOcr(ids) {
    const batchId = getBatchId(), number = page;
    if (!batchId || !number || busy) return;
    busy = "aiocr"; render();
    try {
      const source = mtOptions().source;
      const e = await api.ocrAssist(batchId, number, { ids, source, estimateOnly: true });   // reads locally, sends nothing
      if (!e.crops) { toast("No region of this page needs the AI OCR: the OCR read them all with good confidence."); return; }
      if (!await ask(aiOcrQuestion(e), { ok: "Send", focusCancel: true })) return;
      const result = await api.ocrAssist(batchId, number, { ids, source });
      if (number === page) accept(result);
      toast(`AI OCR: ${result.proposed} reading(s) to accept or reject${result.same ? `, ${result.same} same as the OCR` : ""}`
        + `${result.unanswered ? `, ${result.unanswered} not answered` : ""}.`);
    } catch (error) { onError(error, "AI OCR"); }
    finally { busy = ""; render(); }
  }

  async function aiOcrChapter() {
    if (queue.running || busy) return;
    const batchId = getBatchId(), source = mtOptions().source;
    await loadQueue();
    const todo = queue.pages.filter(p => !p.skipped && (p.ocr_help || 0) > 0).map(p => p.page);
    if (!todo.length) { toast("No page has regions the OCR read badly."); return; }
    const total = { crops: 0, requests: 0, input_tokens: 0, output_tokens: 0, cost: 0, cost_source: null, provider: "", model: "" };
    try {
      for (const number of todo) {                       // estimates only: nothing is sent before the user confirms
        const e = await api.ocrAssist(batchId, number, { source, estimateOnly: true });
        for (const k of ["crops", "requests", "input_tokens", "output_tokens"]) total[k] += e[k] || 0;
        total.cost = total.cost === null || e.cost === null || e.cost === undefined ? null : total.cost + e.cost;
        Object.assign(total, { cost_source: e.cost_source || total.cost_source, provider: e.provider, model: e.model });
      }
    } catch (error) { onError(error, "AI OCR"); return; }
    if (!total.crops || !await ask(aiOcrQuestion(total, todo.length), { ok: "Send", focusCancel: true })) return;
    if (queue.running) return;                          // a chapter run started while the question was open
    queue.running = true; chapterStop = false; busy = "chapter";
    queue.todo = todo.length; queue.index = 0;
    let proposed = 0, unanswered = 0, failed = 0;
    try {
      for (const number of todo) {
        if (chapterStop) break;
        queue.current = number; queue.index += 1; queue.step = "AI OCR"; renderQueue();
        try {
          const result = await api.ocrAssist(batchId, number, { source });
          proposed += result.proposed || 0; unanswered += result.unanswered || 0;
          if (number === page) doc = result;
        } catch (error) {
          failed++;
          if (STOP_CODES.has(error?.code) || error?.code === "rate_limited" || error?.code === "conflict") { onError(error, "AI OCR"); break; }
        }
      }
    } finally {
      queue.running = false; queue.current = null; queue.step = ""; busy = "";
      await loadQueue();
      render();
    }
    toast(`AI OCR: ${proposed} reading(s) to accept or reject${unanswered ? `, ${unanswered} not answered` : ""}${failed ? `, ${failed} page(s) failed` : ""}.`);
  }

  async function load(number, { scan = false } = {}) {
    const batchId = getBatchId();
    if (!batchId || !number) return;
    if (number !== page) { selected = null; lastError = null; lastInfo = null; }
    page = number;
    const run = ++request;
    const keep = busy === "chapter" ? "chapter" : "";       // moving between pages must not end a chapter run
    busy = "load";
    render();
    try {
      const result = scan ? await api.scanPage(batchId, number) : await api.regions(batchId, number);
      if (run !== request) return;
      doc = result;
      lastError = null;
      if (result?.scanned !== false && Array.isArray(result?.regions)) typesetter.pruneOcrBoxes?.(number, result.regions.map(r => r.id));
    } catch (error) {
      if (run !== request) return;
      doc = { regions: [] };
      lastError = error?.message || "The page could not be scanned.";
    } finally {
      if (run === request) { busy = keep; render(); onStatus({ state: lastError ? "error" : "ready", page }); }
    }
    if (run !== request || lastError || !regions().length) return;
    const translated = regions().filter(r => (r.translation || "").trim());
    if (translated.length && outdatedCount(regions())) return;       // old language: never placed by mistake
    if (translated.length && !typesetter.ocrBoxes(number).length) {
      placeOnPage({ quiet: true });     // translated on the server (chapter run, other tab) but not placed here yet
    } else if (auto() && cs?.work_mode === "interactive" && !translated.length && regions().every(r => r.translate === "none")
               && !remember.get(`auto:${batchId}:${number}`, false)) {
      remember.set(`auto:${batchId}:${number}`, true);
      translate();                       // first visit: read + translate + place automatically
    }
  }

  /** Offline engine without its model: ask with the size, download, wait. */
  let installing = null, offering = null, explicitRequest = false;
  const declined = new Set();
  async function offerModel(details) {
    const model = details?.model;
    if (!model || !api.installTranslationModel) return false;
    if (installing) return installing;
    if (offering) return offering;                     // the question is already open: share its outcome
    if (declined.has(model.id) && !explicitRequest) return false;
    const size = `${Math.round(model.download_bytes / 2 ** 20)} MB`;
    offering = ask(`${model.kind === "ocr" ? "Reading this language needs" : "Offline translation needs"} the model “${model.label}” (${size} download, about ${model.disk_mb} MB on disk).\n\n`
      + "It is downloaded once and then works without internet. Download it now?", { ok: "Download" })
      .then(yes => { if (!yes) { declined.add(model.id); return false; } return startInstall(); })
      .finally(() => { offering = null; });
    return offering;
    function startInstall() {                          // the answer was yes
    declined.delete(model.id);
    installing = (async () => {
      const previous = busy;
      busy = "model";
      try {
        await api.installTranslationModel(model.id);
        for (;;) {
          await new Promise(resolve => setTimeout(resolve, 700));
          const { engines, ocr_models: ocrModels = [] } = await api.translationEngines();
          const m = engines.find(e => e.model?.id === model.id)?.model || ocrModels.find(o => o.id === model.id);
          const dl = m?.download;
          if (m?.installed) return true;
          if (!dl || dl.state === "error") throw new Error(dl?.error || "The download failed.");
          lastInfo = dl.state === "downloading" ? `Downloading ${model.label}: ${Math.floor(dl.done / Math.max(1, dl.total) * 100)}% of ${size}` : `${model.label}: ${dl.state}…`;
          renderLang();
        }
      } catch (error) { onError(error, "Model download failed"); return false; }
      finally { busy = previous; lastInfo = null; installing = null; }
    })();
    return installing;
    }
  }

  async function translateCall(number, ids, extra = {}) {
    const batchId = getBatchId();
    try {
      return await api.translateRegions(batchId, number, { ids, ...mtOptions(), ...extra });
    } catch (error) {
      if (error?.code === "model_not_installed") {
        const previous = busy;
        busy = "";
        const ok = await offerModel(error.details);
        busy = previous;
        if (ok) return api.translateRegions(batchId, number, { ids, ...mtOptions(), ...extra });
        throw Object.assign(new Error(error.details?.model?.kind === "ocr"
          ? `The OCR for this language is not installed. Download it here or in Settings → Translation (“${error.details.model.label}”), or set the source language to Automatic.`
          : "The offline model is not installed. Download it here or in Settings → Translation, or pick the Online engine."),
          { code: "model_not_installed" });
      }
      throw error;
    }
  }

  function placeOnPage({ quiet = false, number = page, list = regions() } = {}) {
    const items = list.filter(r => !r.part_of && r.area && r.translation?.trim() && r.translate !== "failed" && r.translate !== "ignored")
      .map(r => ({ lineId: r.id, text: r.translation.trim(), rect: { x: r.area.x, y: r.area.y, w: r.area.w, h: r.area.h },
                   style: r.text_style || null }));   // Style Clone: colour, outline and size of the original lettering
    if (!items.length) return 0;
    const placed = typesetter.placeBoxes(number, items);
    if (!quiet) toast(`${placed} translations placed on page ${number}. They go into the page image when you Apply, download or leave.`);
    return placed;
  }

  async function translate(ids, extra = {}) {
    if (locked()) { toast("Initial chapter translation in progress: editing unlocks when it finishes."); return; }
    if (blocked && !explicitRequest) {
      lastError = `${blocked.message} Automatic translation is paused: press Translate to try again.`;
      render();
      return;
    }
    if (explicitRequest) blocked = null;
    const number = page;
    // Whole page: only lines still pending (never translated, failed, outdated); good lines are not sent again.
    if (!ids && !extra.asProposal && !extra.onlyFailed) extra = { ...extra, onlyPending: true };
    await guard("translate", async () => {
      const result = await translateCall(number, ids, extra);
      if (number !== page) {               // the user scrolled away: the result is saved, place it on ITS page
        if (!extra.asProposal) placeOnPage({ quiet: true, number, list: result.regions });
        return;
      }
      accept(result);
      lastInfo = result.provider && isApi(result.engine)
        ? `${result.provider}${usageText(result.usage) ? ` · ${usageText(result.usage)}` : ""}${result.cancelled ? ` · stopped: ${result.not_sent} line(s) not sent` : ""}`
        : result.detected ? `detected ${result.detected_name || result.detected} · ${engineName(result.engine)}`
        + (result.fallback ? ` (${engineName(result.fallback)} cannot do this language pair: Online used)` : "") : null;
      const tried = attemptsText(result.attempts);
      if (tried) lastInfo = `${lastInfo ? `${lastInfo} · ` : ""}tried ${tried}`;
      if (result.warning) lastError = result.warning;
      else if (result.failed) lastError = `${result.failed} region(s) could not be translated${isApi(result.engine) ? " (the provider skipped them: try ↻ Tr)" : "; see the reason on each region"}.`;
      if (extra.asProposal) lastInfo = `${result.translated || 0} proposal(s) to accept or reject${lastInfo ? ` · ${lastInfo}` : ""}`;
      else placeOnPage({ quiet: true });
    });
  }

  /** OCR with the reader of the current source language (Korean/Japanese/Chinese: advanced OCR, offered for download). */
  async function ocrCall(batchId, number, opts = {}) {
    const call = () => api.ocrRegions(batchId, number, { ...opts, source: mtOptions().source });
    try { return await call(); } catch (error) {
      if (error?.code !== "model_not_installed") throw error;
      const previous = busy;
      busy = "";
      const ok = await offerModel(error.details);
      busy = previous;
      if (ok) return call();
      throw Object.assign(new Error(`The OCR for this language is not installed (“${error.details?.model?.label || "OCR"}”). `
        + "Download it in Settings → Translation, or set the source language to Automatic."), { code: "model_not_installed" });
    }
  }

  async function ocr(ids, force = true) {
    const number = page;
    await guard("ocr", async () => {
      const result = await ocrCall(getBatchId(), number, { ids, force });
      if (number === page) accept(result);
    });
    const r = ids?.length === 1 ? byId(ids[0]) : null;
    if (r && auto() && r.text && (r.translation_stale || r.translate === "read")) await translate([r.id]);
  }

  function reloadPageImages(number) {
    typesetter.pageImageChanged(number);               // cleaned image AND the text-free copy (it went stale before)
    cleaner?.pageEdited?.(number);
  }

  async function clean(ids) {
    const number = page;
    await guard("clean", async () => {
      const result = await api.cleanRegions(getBatchId(), number, { ids });
      if (number === page) accept(result);
      reloadPageImages(number);
      toast(result.cleaned ? `${result.cleaned} region(s) cleaned on page ${number}. Undo is in the cleaner.` : "Nothing to clean.");
    });
  }

  async function patch(id, changes) {
    const number = page;
    try {
      const result = await api.updateRegion(getBatchId(), number, id, changes);
      if (number === page) { accept(result); return result.region; }
    } catch (error) { onError(error, "Region not saved"); }
    return null;
  }

  // ---- chapter queue: report per page, processing with real progress, stop/continue -----------------
  // Results are stored on the server after every page, so stopping never loses work and "Continue"
  // only runs the pages that are still pending. Skipped pages leave the queue but stay in the chapter.
  let queue = { pages: [], current: null, step: "", selected: null, running: false };
  // Done = every region was read once and every region WITH text was translated (or failed: flagged for review).
  // Regions where OCR found nothing no longer keep the page in the queue forever.
  // Translations written for another language than the one selected now count as pending too.
  const pending = (p, kind) => !p.skipped && (kind === "clean" ? p.to_clean > 0 || !p.scanned
    : kind === "retranslate" ? !p.scanned || p.regions > 0
    : kind === "retry" ? (p.failed ?? 0) > 0
    : !p.scanned || (p.to_read ?? 0) > 0 || p.translated + (p.failed ?? 0) + (p.ignored ?? 0) < p.read || (p.outdated ?? 0) > 0);

  /** The real state of the chapter's lines (server counts), for the report and the end of a run. */
  function summaryText(pages) {
    const sum = key => pages.reduce((n, p) => n + (p.skipped ? 0 : p[key] || 0), 0);
    const waiting = pages.reduce((n, p) => n + (p.skipped ? 0 : Math.max(0, (p.read || 0) - (p.translated || 0) - (p.failed || 0) - (p.ignored || 0))), 0);
    return `Summary: ${sum("translated")} translated · ${sum("failed")} failed · ${waiting} pending · ${sum("ignored")} ignored`
      + (sum("unread") ? ` · ${sum("unread")} region(s) with no text read` : "")
      + (sum("ocr_proposals") ? ` · ${sum("ocr_proposals")} AI reading(s) to review` : "")
      + (sum("blocked") ? ` · ${sum("blocked")} refused by a content policy` : "");
  }

  async function loadQueue() {
    try { queue.pages = (await api.regionSummary(getBatchId(), mtOptions().target)).pages; } catch (error) { onError(error, "Chapter report"); }
    renderQueue();
  }

  function renderQueue() {
    const pages = queue.pages, total = pages.length;
    const done = pages.filter(p => p.scanned && !pending(p, "translate")).length;
    const flagged = pages.filter(p => p.flags?.length && !p.skipped).length;
    const regions = pages.reduce((n, p) => n + (p.regions || 0), 0);
    const pct = total ? Math.round(done / total * 100) : 0;
    Q("title").textContent = queue.running
      ? `${pct}% · page ${queue.current} of ${total} · ${queue.step} · ${queue.index}/${queue.todo} in this run`
      : `Chapter report · ${total} pages · ${pct}% done`;
    Q("sub").textContent = `${regions} regions · ${pages.reduce((n, p) => n + (p.read || 0), 0)} read · ${pages.reduce((n, p) => n + (p.translated || 0), 0)} translated`
      // pages with warnings (OCR/translation problems) and lines the user marked "Review" are different things
      + ` · ${pages.reduce((n, p) => n + (p.to_clean || 0), 0)} to clean · ${flagged} page(s) with warnings`
      + ` · ${pages.reduce((n, p) => n + (p.skipped ? 0 : p.review || 0), 0)} line(s) marked for review · ${pages.filter(p => p.skipped).length} removed from queue`;
    Q("summary").textContent = summaryText(pages) + (queue.running ? ` · ${pages.filter(p => !p.skipped && pending(p, "translate")).length} pages pending` : "");
    Q("bar").style.width = `${total ? Math.round(done / total * 100) : 0}%`;
    const toTranslate = pages.filter(p => pending(p, "translate")).length, toClean = pages.filter(p => pending(p, "clean")).length;
    Q("run").textContent = queue.running ? "Running…" : `Translate pending (${toTranslate})`;
    Q("runclean").textContent = `Clean pending (${toClean})`;
    Q("run").disabled = queue.running || !toTranslate; Q("runclean").disabled = queue.running || !toClean;
    Q("rerun").disabled = queue.running || !pages.some(p => pending(p, "retranslate"));
    const toAiOcr = pages.filter(p => !p.skipped && (p.ocr_help || 0) > 0).length;
    Q("aiocr").textContent = toAiOcr ? `AI OCR (${toAiOcr})` : "AI OCR";
    Q("aiocr").disabled = queue.running || !toAiOcr;
    const toRetry = pages.filter(p => pending(p, "retry")).length;
    Q("retry").textContent = toRetry ? `Retry failed only (${toRetry})` : "Retry failed only";
    Q("retry").disabled = queue.running || !toRetry;
    Q("stop").hidden = !queue.running; Q("back").disabled = queue.running;
    Q("list").innerHTML = pages.map(p => {
      const phase = p.skipped ? "OUT OF QUEUE" : pending(p, "translate") ? "PENDING" : "PROCESSED";
      const state = `<b>${phase}</b> · original kept · ` + (!p.scanned ? "not scanned"
        : `${p.regions} balloons · ${p.read} read · ${p.translated} translated${p.failed ? ` · ${p.failed} failed` : ""} · ${p.to_clean} to clean`);
      const flags = p.flags?.length && !p.skipped ? ` <span class="flag">⚠ ${escapeHtml(p.flags.join("; "))}</span>` : "";
      const ok = p.scanned && !pending(p, "translate") && !p.to_clean && !p.flags?.length ? ' <span class="done">✓</span>' : "";
      return `<div class="rg-qrow ${p.page === queue.current ? "cur" : ""} ${p.page === queue.selected ? "sel" : ""} ${p.skipped ? "skip" : ""}" data-page="${p.page}">
        <span class="rg-qn">${String(p.page).padStart(2, "0")}</span><span class="rg-qinfo" title="${escapeHtml(p.file || "")}">${state}${flags}${ok}</span>
        <button type="button" data-qopen="${p.page}" title="Open this page in the regions list">Open</button></div>`;
    }).join("") || '<div class="rg-status">No pages.</div>';
    const sel = pages.find(p => p.page === queue.selected);
    Q("open").disabled = Q("skip").disabled = Q("delete").disabled = !sel || queue.running;
    Q("skip").textContent = sel?.skipped ? "Put back in queue" : "Remove from queue";
    renderMode();
    Q("legend").textContent = sel ? `Page ${sel.page}${sel.file ? ` · ${sel.file}` : ""}` : "Select a page";
  }

  function showQueue(on) {
    $("list").hidden = on;
    $("queue").hidden = !on;
    if (on) loadQueue();
  }

  async function runQueue(kind) {
    if (queue.running || busy) return;
    const batchId = getBatchId();
    await loadQueue();
    const todo = queue.pages.filter(p => pending(p, kind)).map(p => p.page);
    if (!todo.length) { if (kind === "translate" && locked()) await markDone(); return; }
    // Retranslating the chapter uses the language/engine selected NOW. Lines written by hand can be kept.
    let keepEdited = false, instruction = "";
    if (kind === "retranslate") {
      const edited = queue.pages.reduce((n, p) => n + (p.skipped ? 0 : p.edited || 0), 0);
      const t = mtOptions();
      if (!await ask(`Translate the whole chapter again to ${short(t.target)} (${engineName(t.engine)})?\n\n`
        + "The results are PROPOSALS: nothing is replaced until you accept them (page by page: “Accept all proposals”)."
        + (edited ? `\n\n${edited} line(s) were edited by hand: they are left out of this run.` : ""), { ok: "Translate again" })) return;
      keepEdited = edited > 0;
      const asked = await askInstruction();
      if (asked === null) return;
      instruction = asked; aiInstruction = asked;
    }
    if (kind !== "clean" && kind !== "retry" && isApi(mtOptions().engine)) {
      // Your own API key: show what this run will send (and cost, when a price is known) before it starts.
      try {
        const e = await api.translationEstimate(batchId, { pages: todo, engine: mtOptions().engine, keepEdited });
        const tokens = e.input_tokens ? `about ${e.input_tokens.toLocaleString()} input + ${e.output_tokens.toLocaleString()} output tokens` : `${e.characters.toLocaleString()} characters`;
        const cost = e.cost === null || e.cost === undefined ? "Cost: not available (the provider does not report prices; you can enter yours in Settings)."
          : `Estimated cost: US$ ${Number(e.cost).toFixed(4)} (${e.cost_source}, approximate).`;
        if (!await ask(`${e.provider}${e.model ? ` · ${e.model}` : ""} → ${short(mtOptions().target)}\n\n${todo.length} page(s), ${e.lines} line(s) read so far, ${tokens}, ${e.requests} request(s).\n${cost}`
          + (e.unread ? `\n\n${e.unread} region(s) are not read yet (OCR runs first): the real size is larger.` : "")
          + "\n\nStart? (Stop interrupts it at any time; what is done is kept.)", { ok: "Start", focusCancel: true })) return;
      } catch (error) {
        if (STOP_CODES.has(error?.code)) { lastError = error.message; onError(error, "Translation provider"); render(); return; }
      }
    }
    queue.running = true; chapterStop = false; busy = "chapter"; explicitRequest = true;
    queue.todo = todo.length; queue.index = 0;
    let changed = 0, failed = 0, halted = false;
    const erred = new Set();
    try {
      for (const number of todo) {
        if (chapterStop) break;
        queue.current = number; queue.index += 1;
        try {
          if (kind === "clean") {
            queue.step = "cleaning"; renderQueue();
            const result = await api.cleanRegions(batchId, number, {});
            if (result.cleaned) { changed += result.cleaned; reloadPageImages(number); }
            if (number === page) doc = result;
          } else if (kind === "retry") {
            queue.step = "retrying failed lines"; renderQueue();
            const result = await translateCall(number, undefined, { onlyFailed: true });
            changed += result.translated || 0;
            placeOnPage({ quiet: true, number, list: result.regions });
            if (number === page) doc = result;
          } else {
            // three real requests, so the step shown is the one the server is running
            queue.step = "detecting balloons"; renderQueue();
            await api.regions(batchId, number);
            if (chapterStop) break;
            queue.step = "OCR"; renderQueue();
            await ocrCall(batchId, number, {});
            if (chapterStop) break;
            queue.step = "translating"; renderQueue();
            const proposal = kind === "retranslate";
            const result = await translateCall(number, undefined, { keepEdited, ...(proposal ? { asProposal: true, origin: "retranslate", instruction } : { onlyPending: true }) });
            changed += result.translated || 0;
            if (!proposal) placeOnPage({ quiet: true, number, list: result.regions });
            if (number === page) doc = result;
          }
        } catch (error) {
          failed++; erred.add(number);
          if (STOP_CODES.has(error?.code)) { halted = true; lastError = error.message; onError(error, "Chapter"); break; }
          if (error?.code === "rate_limited") { halted = true; lastError = `${error.message} The run stopped; press the button again to continue.`; onError(error, "Chapter"); break; }
        }
        try { const fresh = (await api.regionSummary(batchId, mtOptions().target)).pages; queue.pages = fresh; } catch { /* keep */ }
        renderQueue();
        if (number === page) render();        // the interactive list of this page shows what the queue just wrote
      }
    } finally {
      queue.running = false; queue.current = null; queue.step = ""; busy = ""; explicitRequest = false;
      await loadQueue();
      // Done = nothing left pending except pages that failed in this run; a stop (key, quota, model) or Stop keeps the lock.
      if (kind === "translate" && locked() && !halted && !chapterStop && queue.pages.every(p => !pending(p, "translate") || erred.has(p.page))) await markDone();
      if (kind === "translate") {
        for (const p of queue.pages) {                    // pages done earlier but with nothing placed in this browser
          if (!p.translated || todo.includes(p.page) || typesetter.ocrBoxes(p.page).length) continue;
          try { placeOnPage({ quiet: true, number: p.page, list: (await api.regions(batchId, p.page)).regions }); } catch { /* next */ }
        }
      }
      render();
    }
    toast(`${chapterStop ? "Stopped: press the button again to continue. " : ""}${changed} region(s) ${kind === "clean" ? "cleaned" : kind === "retranslate" ? "with a new proposal" : "translated"} in this run${failed ? `, ${failed} page(s) failed` : ""}.`
      + (kind === "translate" || kind === "retry" ? ` Chapter now: ${summaryText(queue.pages).replace(/^Summary: /, "")}.` : ""));
  }

  Q("run").addEventListener("click", () => runQueue("translate"));
  Q("rerun").addEventListener("click", () => runQueue("retranslate"));
  Q("retry").addEventListener("click", () => runQueue("retry"));
  Q("aiocr").addEventListener("click", () => aiOcrChapter());
  Q("runclean").addEventListener("click", async () => {
    if (await ask("Clean every pending region of the pages in the queue? Each page can be undone in the cleaner.", { ok: "Clean" })) runQueue("clean");
  });
  $("stop").addEventListener("click", () => { api.cancelTranslation?.(getBatchId()).catch(() => {}); toast("Stopping after the current request…"); });
  Q("stop").addEventListener("click", () => { chapterStop = true; if (isApi(mtOptions().engine)) api.cancelTranslation?.(getBatchId()).catch(() => {}); Q("stop").disabled = true; setTimeout(() => { Q("stop").disabled = false; }, 1500); });
  Q("back").addEventListener("click", () => setView("interactive"));
  root.querySelectorAll("[data-am]").forEach(b => b.addEventListener("click", () => setAiManagement(b.dataset.am)));
  root.querySelectorAll("[data-wm]").forEach(b => b.addEventListener("click", () => setView(b.dataset.wm)));
  $("resume").addEventListener("click", () => runQueue("translate"));
  $("finish").addEventListener("click", async () => {
    if (await ask("Unlock editing now?\n\nRegions not translated yet stay pending; you can translate them later page by page or from the chapter overview.", { ok: "Unlock editing" })) markDone();
  });
  Q("list").addEventListener("click", event => {
    const open = event.target.closest("[data-qopen]");
    const row = event.target.closest("[data-page]");
    if (!row) return;
    queue.selected = Number(row.dataset.page);
    renderQueue();
    if (open) openPage(queue.selected);
  });
  Q("open").addEventListener("click", () => { if (queue.selected) openPage(queue.selected); });
  Q("skip").addEventListener("click", async () => {
    const p = queue.pages.find(x => x.page === queue.selected);
    if (!p) return;
    try { await api.skipPage(getBatchId(), p.page, !p.skipped); await loadQueue(); }
    catch (error) { onError(error, "Queue"); }
  });
  Q("delete").addEventListener("click", async () => {
    const p = queue.pages.find(x => x.page === queue.selected);
    if (!p || !api.deletePage) return;
    const extra = p.has_result ? "\n\nThis page HAS processed results (cleaned image and/or translations) — they will be deleted too."
      : "\n\nThis page has no processed result yet.";
    if (!await ask(`Delete page ${p.page}${p.file ? ` (${p.file})` : ""} from the project for good?\n\nThe original image, the cleaned copy and its regions are removed. Other pages are not touched. To keep the files but skip the page, use “Remove from queue” instead.${extra}`, { ok: "Delete", danger: true })) return;
    // the queue may refresh while the question is open: delete only if this page is still the same one
    if (!queue.pages.some(x => x.page === p.page && x.file === p.file)) { toast("Page not deleted: A chapter is being edited; try again in a moment."); return; }
    try {
      const batch = await api.deletePage(getBatchId(), p.page);
      cleaner?.chapterUpdated?.(batch);
      queue.selected = null;
      if (page === p.page) { doc = null; page = null; }
      else if (page > p.page) page -= 1;
      toast(`Page ${p.page} deleted.`);
      pane.chapterChanged?.();
      await loadQueue();
    } catch (error) { onError(error, "Page not deleted"); }
  });

  // ---- page source -------------------------------------------------------------------------------------
  function setMode(next) {
    mode = next;
    root.querySelectorAll("[data-src]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.src === mode)));
    if (next !== "manual") { remember.set("ocr-source", next); syncToView(true); }
  }
  function syncToView(force = false) {
    if (!active || !visible) return;
    if (getBatchId() && (csBatch !== getBatchId() || csLoading)) { refreshState().then(() => syncToView(force)); return; }
    if (mode === "manual" || busy === "chapter") return;
    const number = mode === "cleaner" ? cleaner?.currentPage()?.page : pane.visiblePage();
    if (number && (number !== page || (force && !doc))) load(number);
    else if (!number && mode === "cleaner") $("list").innerHTML = '<div class="rg-status">Open a page in the cleaner (or pick “View”) to see its regions.</div>';
  }
  const unsubscribe = cleaner?.onPageChange(() => { if (mode === "cleaner" && !editing) syncToView(); });
  if (!cleaner) root.querySelector('[data-src="cleaner"]').disabled = true;

  // ---- editing boxes on the page -------------------------------------------------------------------------
  let drag = null;
  pane.view.addEventListener("pointerdown", event => {
    const layer = event.target.closest?.(".rg-layer");
    if (!layer || event.button !== 0) return;
    const cut = event.target.closest("polygon.cut");
    if (cut && !adding) { event.stopPropagation(); selectOwner(cut.dataset.owner, Number(cut.dataset.ownerPage)); return; }
    const shape = event.target.closest("polygon, .rg-tag");
    if (shape && !editing && !adding) { event.stopPropagation(); select(shape.dataset.id); return; }
    if (!editing && !adding) return;
    event.stopPropagation();                // the text editor must not create a text box here
    if (event.target.closest(".rg-del")) return;
    event.preventDefault();
    const s = Number(layer.dataset.scale);
    const rect = layer.getBoundingClientRect();
    const at = { x: (event.clientX - rect.left) / s, y: (event.clientY - rect.top) / s };
    const boxEl = event.target.closest(".rg-box");
    if (boxEl && !adding) {
      select(boxEl.dataset.id, { scroll: true });
      drag = { kind: event.target.dataset.h || "move", id: boxEl.dataset.id, start: at, box: [...byId(boxEl.dataset.id).text_box], el: boxEl, s, rect };
    } else if (adding) {
      const draft = document.createElement("div");
      draft.className = "rg-draft";
      layer.append(draft);
      drag = { kind: "new", start: at, el: draft, s, rect };
    } else return;
    try { layer.setPointerCapture(event.pointerId); } catch { /* ignore */ }
  }, true);

  pane.view.addEventListener("pointermove", event => {
    if (!drag) return;
    event.stopPropagation();
    const at = { x: (event.clientX - drag.rect.left) / drag.s, y: (event.clientY - drag.rect.top) / drag.s };
    const dx = at.x - drag.start.x, dy = at.y - drag.start.y;
    let box;
    if (drag.kind === "new") box = [drag.start.x, drag.start.y, at.x, at.y];
    else {
      let [x0, y0, x1, y1] = drag.box;
      if (drag.kind === "move") { x0 += dx; x1 += dx; y0 += dy; y1 += dy; }
      if (drag.kind.includes("w")) x0 += dx;
      if (drag.kind.includes("e")) x1 += dx;
      if (drag.kind.includes("n")) y0 += dy;
      if (drag.kind.includes("s")) y1 += dy;
      box = [x0, y0, x1, y1];
    }
    const [x0, y0, x1, y1] = [Math.min(box[0], box[2]), Math.min(box[1], box[3]), Math.max(box[0], box[2]), Math.max(box[1], box[3])];
    Object.assign(drag.el.style, { left: `${x0 * drag.s}px`, top: `${y0 * drag.s}px`, width: `${(x1 - x0) * drag.s}px`, height: `${(y1 - y0) * drag.s}px` });
    drag.current = [x0, y0, x1, y1].map(Math.round);
  }, true);

  const endDrag = async event => {
    const done = drag;
    drag = null;
    if (!done) return;
    event?.stopPropagation();
    if (!done.current) { if (done.kind === "new") done.el.remove(); return; }
    const [x0, y0, x1, y1] = done.current;
    if (x1 - x0 < MIN_BOX || y1 - y0 < MIN_BOX) { renderLayer(); return; }
    const number = page;
    if (done.kind === "new") {
      setAdding(false);
      try {
        const result = await api.addRegion(getBatchId(), number, done.current);
        if (number !== page) return;
        accept(result);
        selected = result.region.id;
        render();
        await ocr([result.region.id]);
      } catch (error) { onError(error, "Region not added"); renderLayer(); }
      return;
    }
    const region = await patch(done.id, { box: done.current });
    render();
    if (region) await ocr([region.id]);        // the lettering box moved: read it again
  };
  ["pointerup", "pointercancel"].forEach(type => pane.view.addEventListener(type, endDrag, true));
  pane.view.addEventListener("click", async event => {
    if (!event.target.closest?.(".rg-layer")) return;
    event.stopPropagation();
    const del = event.target.closest(".rg-del");
    if (del) await removeRegion(del.dataset.del);
  }, true);

  async function removeRegion(id) {
    const number = page;
    try {
      const result = await api.deleteRegion(getBatchId(), number, id);
      typesetter.removeOcrBox(number, id);
      if (number === page) { accept(result); if (selected === id) selected = null; render(); }
    } catch (error) { onError(error, "Region not deleted"); }
  }

  function setEditing(on) {
    editing = on;
    $("edit").setAttribute("aria-pressed", String(on));
    if (!on && adding) { adding = false; $("add").setAttribute("aria-pressed", "false"); }
    renderLayer();
    if (on && page && pane.visiblePage() !== page) pane.scrollToPage(page, regions()[0]?.box[1] || 0);
  }
  function setAdding(on) {
    adding = on;
    $("add").setAttribute("aria-pressed", String(on));
    if (on && !editing) setEditing(true); else renderLayer();
    if (on) toast("Drag on the page around the lettering of a balloon.");
  }

  // ---- list events -------------------------------------------------------------------------------------
  const saveTimers = new Map();
  $("list").addEventListener("input", event => {
    const area = event.target.closest("[data-orig], [data-tr]");
    if (!area) return;
    const isOrig = "orig" in area.dataset;
    const id = isOrig ? area.dataset.orig : area.dataset.tr;
    const region = byId(id);
    if (!region) return;
    if (isOrig) region.text = area.value;
    else {
      region.translation = area.value;
      if (!typesetter.setOcrBoxText(page, id, area.value) && area.value.trim()) placeOnPage({ quiet: true });
    }
    clearTimeout(saveTimers.get(id));
    const number = page;
    saveTimers.set(id, setTimeout(async () => {
      const result = await api.updateRegion(getBatchId(), number, id, isOrig ? { text: area.value } : { translation: area.value, target: mtOptions().target }).catch(error => { onError(error, "Region not saved"); });
      if (result && number === page) {
        const fresh = result.regions.find(r => r.id === id);
        Object.assign(region, fresh);
        renderLang(); renderButtons();
        const item = root.querySelector(`.rg-item[data-id="${id}"]`);
        if (item && document.activeElement?.closest(".rg-item") !== item) item.outerHTML = itemHtml(region, regions().indexOf(region));
      }
    }, 450));
  });
  $("list").addEventListener("change", async event => {
    const kind = event.target.closest("[data-kind]");
    if (kind) { await patch(kind.dataset.kind, { kind: kind.value }); render(); }
  });
  $("list").addEventListener("click", async event => {
    const cut = event.target.closest(".rg-cut");
    if (cut) { selectOwner(cut.dataset.owner, Number(cut.dataset.ownerPage)); return; }
    const item = event.target.closest(".rg-item");
    if (!item) return;
    const id = item.dataset.id;
    const button = event.target.closest("[data-act]");
    if (!button) {
      if (!event.target.closest("textarea, select") && !window.getSelection()?.toString()) select(id, { scroll: false, reveal: true });
      return;
    }
    select(id, { scroll: false });
    const region = byId(id);
    switch (button.dataset.act) {
      case "ocr": await ocr([id]); break;
      case "translate":
        if (hasAi && (region.translation || "").trim()) { await propose(id, "retranslate"); break; }    // never overwrites: a suggestion to accept
        explicitRequest = true; try { await translate([id]); } finally { explicitRequest = false; } break;
      case "pick": pick(id); break;
      case "aiocr": await aiOcr([id]); break;
      case "ocr-accept": case "ocr-reject":
        try { accept(await api.ocrProposal(getBatchId(), page, id, button.dataset.act === "ocr-accept" ? "accept" : "reject")); render(); }
        catch (error) { onError(error, "AI OCR"); }
        break;
      case "accept": await approve(id); break;
      case "reject": await reject(id); break;
      case "ignore": await patch(id, { ignored: region.translate !== "ignored" }); render(); break;
      case "review": await patch(id, { review: region.translate !== "review" }); render(); break;
      case "clean": await clean([id]); break;
      case "skip": await patch(id, { clean: region.clean === "skipped" ? "pending" : "skipped" }); render(); break;
      case "copy": copy(region.translation || region.text); break;
      case "delete": await removeRegion(id); break;
    }
  });
  $("list").addEventListener("mouseover", event => {
    const item = event.target.closest(".rg-item");
    const r = item && byId(item.dataset.id);
    pane.highlight(r && !editing && finite(r.box) ? page : null, r?.box || null);
  });
  $("list").addEventListener("mouseleave", () => pane.highlight(null));

  $("translate").addEventListener("click", async () => { explicitRequest = true; try { await translate(); } finally { explicitRequest = false; } });
  $("clean").addEventListener("click", () => clean());
  $("rescan").addEventListener("click", () => load(page, { scan: true }));
  $("place").addEventListener("click", () => placeOnPage());
  $("show").addEventListener("click", () => { showRegions = !showRegions; remember.set("show-regions", showRegions); renderButtons(); renderLayer(); });
  $("edit").addEventListener("click", () => setEditing(!editing));
  $("add").addEventListener("click", () => setAdding(!adding));
  $("chapter").addEventListener("click", () => setView($("queue").hidden ? "auto" : "interactive"));
  $("copy-orig").addEventListener("click", () => copy(regions().filter(r => r.text?.trim()).map(r => r.text.trim()).join("\n")));
  $("copy-tr").addEventListener("click", () => copy(regions().filter(r => r.translation?.trim()).map(r => r.translation.trim()).join("\n")));
  $("prev").addEventListener("click", () => gotoPage((page || 2) - 1));
  $("next").addEventListener("click", () => gotoPage((page || 0) + 1));
  $("prevreg").addEventListener("click", () => step(-1));
  $("nextreg").addEventListener("click", () => step(1));
  $("autoscroll").addEventListener("click", () => { autoScroll = !autoScroll; remember.set("auto-scroll", autoScroll); renderButtons(); });
  $("retrans").addEventListener("click", retranslatePage);
  $("retry").addEventListener("click", async () => { explicitRequest = true; try { await translate(undefined, { onlyFailed: true }); } finally { explicitRequest = false; } });
  $("acceptall").addEventListener("click", acceptAll);
  $("aiocr").addEventListener("click", () => aiOcr(undefined));
  $("ai").addEventListener("input", event => { if (event.target.dataset.ai === "instruction") aiInstruction = event.target.value; });
  $("ai").addEventListener("keydown", event => { if (event.key === "Enter" && event.target.dataset.ai === "instruction") { event.preventDefault(); if (selected) propose(selected, "ai_suggestion"); } });
  $("ai").addEventListener("click", event => {
    const button = event.target.closest("[data-ai]");
    if (!button || !selected || button.disabled) return;
    const id = selected, index = Number(button.dataset.i);
    switch (button.dataset.ai) {
      case "generate": propose(id, "ai_suggestion"); break;
      case "approve": approve(id); break;
      case "reject": reject(id); break;
      case "swap": restore(id, (byId(id)?.history || []).length - 1); break;
      case "restore": restore(id, index); break;
      case "compare": aiCompare = aiCompare === index ? null : index; renderAi(); break;
    }
  });
  // [ and ] = previous/next region, Alt+[ and Alt+] = previous/next page. Never while typing (Ctrl/Meta combos are the app's).
  const onKey = event => {
    if (!active || !visible || event.ctrlKey || event.metaKey || !["[", "]"].includes(event.key)) return;
    const t = event.target;
    if (t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement || t instanceof HTMLSelectElement || t?.isContentEditable) return;
    event.preventDefault();
    const delta = event.key === "]" ? 1 : -1;
    if (event.altKey) gotoPage((page || 0) + delta); else step(delta);
  };
  window.addEventListener("keydown", onKey);
  root.querySelector(".rg-src").addEventListener("click", event => {
    const button = event.target.closest("[data-src]");
    if (button && !button.disabled) setMode(button.dataset.src);
  });
  setMode(mode);
  let scrollTimer = 0;
  pane.view.addEventListener("scroll", () => {
    if (mode !== "view" || editing) return;
    clearTimeout(scrollTimer);
    scrollTimer = setTimeout(() => syncToView(), 250);
  }, { passive: true });
  new ResizeObserver(() => renderLayer()).observe(pane.view);
  pane.onTab(name => {
    visible = name === "ocr";
    if (visible) { syncToView(true); render(); } else { select(null, { scroll: false }); setEditing(false); renderLayer(); }
  });

  return {
    setActive(on) {
      active = on;
      if (!on) { request++; if (busy !== "chapter") busy = ""; chapterStop = true; select(null, { scroll: false }); setEditing(false); renderLayer(); }
      else syncToView(true);
    },
    translateNow() {
      if (!page) { syncToView(true); return; }
      explicitRequest = true;
      translate().finally(() => { explicitRequest = false; });
    },
    /** Every pending page of the chapter: scan -> OCR -> translate -> place, with the progress screen. */
    translateChapter() {
      if (!getBatchId()) return;
      if ($("queue").hidden) showQueue(true);
      runQueue("translate");
    },
    /** Every page again, with the language/engine selected now. Originals are kept. */
    retranslateChapter() {
      if (!getBatchId()) return;
      if ($("queue").hidden) showQueue(true);
      runQueue("retranslate");
    },
    /** The settings changed: redraw labels and counters that mention the language. */
    settingsChanged() { blocked = null; render(); if (!$("queue").hidden) loadQueue(); },
    relayout: () => renderLayer(),
    chapterChanged() {
      cs = null; csBatch = null; csLoading = null;
      doc = null; page = null; busy = ""; selected = null; aiCompare = null; setEditing(false); queue = { ...queue, pages: [], selected: null };
      if (!$("queue").hidden) showQueue(false);
      $("list").innerHTML = '<div class="rg-status">Scroll to a page to see its regions.</div>';
      render();
      syncToView(true);
    },
    dispose() { window.removeEventListener("keydown", onKey); unsubscribe?.(); pane.view.querySelectorAll(".rg-layer").forEach(el => el.remove()); },
  };
}
