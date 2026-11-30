/* Settings → Translation providers (Provedores de Tradução): the user's own API keys (BYOK).
 *
 * Keys are typed here, sent ONCE to the local server (which keeps them in the OS credential store)
 * and never come back: the page only ever sees a mask like "sk-…abcd". Per provider: key, model
 * (typed or listed from the API), custom URL when the provider allows it, optional prices (the
 * user's own numbers, used for cost estimates when the provider does not report a cost), Test,
 * Remove key and "Use by default". Below: usage history (tokens/characters/cost as reported). */

import { t } from "./i18n.js";
import { confirmDialog } from "./dialog.js";

const CSS = `
.tp-row { padding: 12px 14px; border-bottom: 1px solid var(--line); }
.tp-row:last-child { border-bottom: 0; }
.tp-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.tp-head b { font-size: 12px; }
.tp-chip { padding: 1px 6px; font: 700 var(--font-size-meta)/15px var(--font-mono); border: 1px solid var(--line); border-radius: 2px; color: var(--muted); }
.tp-chip.ok { border-color: var(--color-success); color: var(--color-success-text); }
.tp-chip.def { border-color: var(--color-warning); color: var(--color-warning); }
.tp-row small { display: block; margin-top: 3px; color: var(--muted); font-size: var(--font-size-meta); line-height: 1.45; }
.tp-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 8px 12px; margin-top: 10px; }
.tp-grid label { display: grid; gap: 3px; font-size: var(--font-size-meta); color: var(--muted); }
.tp-grid input { box-sizing: border-box; width: 100%; min-height: 28px; padding: 0 8px; border: 1px solid var(--line); border-radius: 4px;
  background: var(--panel); color: var(--ink); font: inherit; font-size: 12px; }
.tp-grid input:focus { border-color: var(--color-accent-line); }   /* the focus ring stays visible (D7) */
.tp-acts { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; align-items: center; }
.tp-out { margin-top: 8px; padding: 7px 10px; border-left: 3px solid var(--color-info); background: var(--paper); font-size: 11px; line-height: 1.5; }
.tp-out.err { border-left-color: var(--color-danger); color: var(--color-danger); }
.tp-out[hidden] { display: none; }
.tp-mode { display: flex; flex-wrap: wrap; gap: 14px; padding: 10px 14px; border-bottom: 1px solid var(--line); font-size: 12px; }
.tp-mode label { display: flex; align-items: center; gap: 5px; }
.tp-rt { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 8px 14px; border-bottom: 1px solid var(--line); font-size: 12px; }
.tp-rt:last-child { border-bottom: 0; }
.tp-rt .tp-name { min-width: 170px; flex: 1; }
.tp-rt .ap-btn:disabled { opacity: .4; }
.tp-rank { margin-top: 10px; max-height: 340px; overflow: auto; border: 1px solid var(--line); }
.tp-rank h4 { margin: 0; padding: 6px 10px; font-size: var(--font-size-meta); color: var(--muted);
  background: var(--paper); border-bottom: 1px solid var(--line); position: sticky; top: 0; }
.tp-rank button { display: grid; grid-template-columns: 34px 1fr; gap: 2px 8px; width: 100%; padding: 6px 10px; border: 0;
  border-bottom: 1px solid var(--line); background: transparent; color: inherit; font: inherit; text-align: left; cursor: pointer; }
.tp-rank button:hover, .tp-rank button[aria-current="true"] { background: var(--color-accent-tint); }
.tp-rank .tp-pos { grid-row: span 2; font: 700 11px/20px var(--font-mono); color: var(--muted); }
.tp-rank .tp-m { font-size: 12px; font-weight: 650; }
.tp-rank .tp-why { font-size: var(--font-size-meta); color: var(--muted); line-height: 1.45; }
.tp-rank .tp-star { color: var(--color-warning); }
.tp-adult { display: inline-block; margin-left: 6px; padding: 0 5px; border: 1px solid; border-radius: 2px;
  font: 700 var(--font-size-meta)/15px var(--font-mono); vertical-align: 1px; }
.tp-adult.allowed { color: var(--color-success-text); border-color: var(--color-success); }
.tp-adult.restricted { color: var(--color-warning); border-color: var(--color-warning); }
.tp-adult.not_allowed { color: var(--color-danger); border-color: var(--color-danger); }
.tp-adult.unverified { color: var(--muted); border-color: var(--line); }
.tp-rank-tools { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 10px; font-size: 11px; color: var(--muted); }
.tp-rank-tools select { min-height: 26px; border: 1px solid var(--line); border-radius: 4px; background: var(--panel); color: var(--ink); font: inherit; }
.tp-usage { padding: 12px 14px; font-size: 11px; }
.tp-usage table { width: 100%; border-collapse: collapse; margin: 6px 0 10px; }
.tp-usage th, .tp-usage td { padding: 3px 6px 3px 0; text-align: left; border-bottom: 1px solid var(--line); font-variant-numeric: tabular-nums; }
.tp-usage th { color: var(--muted); font-weight: 600; font-size: var(--font-size-meta); }
`;

const n = value => Number(value || 0).toLocaleString();
const money = (value, source) => value === null || value === undefined ? "not available"
  : `US$ ${Number(value).toFixed(value < 0.01 ? 5 : 4)}${source ? ` (${source})` : ""}`;

export function createTranslationProviders({ host, api, settings, toast, onError, engineSelect = () => null }) {
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);
  host.innerHTML = `
    <section class="ap-section"><h3>Artificial Intelligence → AI Manager</h3>
      <p class="ap-note" style="margin:0;padding:10px 14px;border-bottom:1px solid var(--line)">Auto uses the first working provider from the
        priority list below and stays on it for the whole chapter; it switches only when that provider fails (limit, outage, empty answer,
        model unavailable, no balance). A refused key is skipped and reported. Economy also sends English lines to the offline Argos model
        when it is installed, and tries providers with a known lower price first. Prices are only shown when known; “free” is never assumed.
        Manual: choose “Your API key · provider” as the Translation engine; Toonix then never changes your provider or model.</p>
      <div class="tp-mode" role="radiogroup" aria-label="AI mode" data-tp-mode></div>
      <div data-tp-router><div class="tp-rt"><span class="ap-note">Loading…</span></div></div>
    </section>
    <section class="ap-section"><h3>Translation providers (Provedores de Tradução) · your own API keys</h3>
      <p class="ap-note" style="margin:0;padding:10px 14px;border-bottom:1px solid var(--line)">Used ONLY for translation. Keys are
        saved by the local server in <b data-tp-backend>the system's credential store</b>, never in projects (.wcu), logs or this page.
        Pick “Your API key” as the Translation engine above (or a specific provider) and use Translate / Retranslate as usual.</p>
      <div data-tp-list><div class="tp-row"><span class="ap-note">Loading…</span></div></div>
    </section>
    <section class="ap-section"><h3>Translation providers · usage</h3>
      <div class="tp-usage" data-tp-usage><span class="ap-note">Loading…</span></div>
    </section>`;
  const $ = sel => host.querySelector(sel);
  const escapeHtml = text => String(text ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  let state = null;
  const outputs = {};          // provider id -> {html, error}
  const models = {};           // provider id -> [{id, label, price_in?, price_out?}]
  let router = null;           // {mode, priority, providers: [{id, enabled, eligible, model, price_per_million...}]}
  const conn = {};             // provider id -> last connection state from "Test" (this session)
  const CONN = { connected: "KEY ACCEPTED", key_not_checked: "KEY NOT CHECKED YET", model_available: "CONNECTED", not_configured: "NO KEY", invalid_key: "KEY REFUSED (401)",
    unauthorized: "NOT AUTHORIZED (403)", model_unavailable: "MODEL UNAVAILABLE", model_incompatible: "MODEL INCOMPATIBLE",
    rate_limited: "REQUEST LIMIT", no_quota: "NO BALANCE", unreachable: "NO CONNECTION", temporary_failure: "TEMPORARY FAILURE",
    error: "ERROR" };

  function row(p) {
    const out = outputs[p.id];
    const priceLabel = p.unit === "characters" ? "Your price · US$ per 1M characters (optional)" : "Your price · US$ per 1M input tokens (optional)";
    return `<div class="tp-row" data-p="${p.id}">
      <div class="tp-head"><b>${escapeHtml(p.label)}</b>
        <span class="tp-chip ${p.has_key ? "ok" : ""}">${p.has_key ? `KEY SAVED · ${escapeHtml(p.key_mask)}` : p.key_missing ? "KEY NOT ON THIS COMPUTER · paste it again" : "NO KEY"}</span>
        ${p.default ? '<span class="tp-chip def">DEFAULT</span>' : ""}
        ${p.model ? `<span class="tp-chip">${escapeHtml(p.model)}</span>` : ""}</div>
      <small>${p.unit === "characters" ? "Billed per character." : "Billed per token."} ${escapeHtml(p.note)}
        ${p.key_url ? `Key: <span class="ap-mono">${escapeHtml(p.key_url)}</span>` : ""}</small>
      <div class="tp-grid">
        <label>API key ${p.has_key ? "(leave empty to keep the saved one)" : ""}
          <input type="password" data-f="api_key" autocomplete="off" spellcheck="false" placeholder="${p.has_key ? escapeHtml(p.key_mask) : "paste your key"}"></label>
        <label>Model${p.list_models ? " (type it or use List models)" : ""}
          <input data-f="model" list="tp-models-${p.id}" value="${escapeHtml(p.model)}" placeholder="${p.list_models ? "e.g. click List models" : "nmt (default) or base"}">
          <datalist id="tp-models-${p.id}">${(models[p.id] || p.fixed_models.map(id => ({ id }))).map(m => `<option value="${escapeHtml(m.id)}">${escapeHtml(m.label || "")}${m.price_in !== undefined ? ` · $${m.price_in}/$${m.price_out} per 1M` : ""}</option>`).join("")}</datalist></label>
        ${p.custom_base ? `<label>Custom URL (optional) <input data-f="base_url" value="${escapeHtml(p.base_url)}" placeholder="${escapeHtml(p.default_base)}"></label>` : ""}
        <label>${priceLabel} <input data-f="price_in" inputmode="decimal" value="${p.price_in ?? ""}"></label>
        ${p.unit === "tokens" ? `<label>Your price · US$ per 1M output tokens (optional) <input data-f="price_out" inputmode="decimal" value="${p.price_out ?? ""}"></label>` : ""}
      </div>
      <div class="tp-acts">
        <button type="button" class="ap-btn primary" data-a="save">Save</button>
        <button type="button" class="ap-btn" data-a="test" title="Translates two short lines with this key and model (a real, tiny request)">Test connection</button>
        ${p.list_models || p.fixed_models.length ? '<button type="button" class="ap-btn" data-a="models">List models</button>' : ""}
        ${p.has_key && !p.default ? '<button type="button" class="ap-btn" data-a="default">Use by default</button>' : ""}
        ${p.has_key ? '<button type="button" class="ap-btn" data-a="remove">Remove key</button>' : ""}
      </div>
      <div class="tp-out ${out?.error ? "err" : ""}" ${out ? "" : "hidden"}>${out?.html || ""}</div>
      ${rankedList(p)}
    </div>`;
  }

  // ---- translation models, best first (server: toonix/core/model_ranking.py). A suggestion only: a click fills the
  // Model field (Save keeps it); any model can still be typed. Quality comes from WMT25 or says "estimate"/"no data".
  const CATEGORY_LABEL = { recommended: "Recommended", good: "Good performance", economical: "Economical", alternative: "Alternatives" };
  function quality(m) {
    const e = m.evidence || {};
    if (e.kind === "measured") return `WMT25 human evaluation: ${e.system}, best rank ${e.rank}${e.rank === 1 ? " (top cluster)" : ""}`;
    if (e.kind === "estimate") return `Estimate, not benchmarked: ${e.relation === "newer" ? "newer version of" : "lighter model of the family of"} ${e.system} (WMT25)`;
    return "No translation benchmark data";
  }
  // +18: from the providers' official policies (toonix/core/content_policy.py). Information next to the model only:
  // the order stays the quality ranking unless the user sorts by it.
  const ADULT_LABEL = { allowed: "+18 ALLOWED", restricted: "+18 RESTRICTED", not_allowed: "+18 NOT ALLOWED", unverified: "NOT VERIFIED" };
  const ADULT_ORDER = ["allowed", "restricted", "unverified", "not_allowed"];
  const view = {};             // provider id -> {adult: "all" | status, sort: "rank" | "adult"}
  function adultChip(a) {
    if (!a) return "";
    // translated part by part (a multi-line tooltip is not one dictionary entry)
    const tip = [a.summary, ...(a.restrictions || []), a.source ? `Source: ${a.source} (checked ${a.checked})` : ""]
      .filter(Boolean).map(line => t(line)).join("\n");
    return `<span class="tp-adult ${a.status}" title="${escapeHtml(tip)}">${ADULT_LABEL[a.status] || ADULT_LABEL.unverified}</span>`;
  }
  function rankedList(p) {
    const all = (models[p.id] || []).filter(m => m.category);
    if (!all.length) return "";
    const v = view[p.id] || (view[p.id] = { adult: "all", sort: "rank" });
    let list = v.adult === "all" ? all : all.filter(m => (m.adult?.status || "unverified") === v.adult);
    if (v.sort === "adult") {
      list = [...list].sort((a, b) => ADULT_ORDER.indexOf(a.adult?.status || "unverified") - ADULT_ORDER.indexOf(b.adult?.status || "unverified")
        || a.position - b.position);
    }
    const tools = `<div class="tp-rank-tools"><label>Adult content (+18) <select data-adult-filter="${p.id}">
        ${[["all", "All models"], ...Object.entries(ADULT_LABEL)].map(([k, l]) => `<option value="${k}" ${v.adult === k ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label>Order <select data-adult-sort="${p.id}"><option value="rank" ${v.sort === "rank" ? "selected" : ""}>Best for translation</option>
        <option value="adult" ${v.sort === "adult" ? "selected" : ""}>+18 compatibility</option></select></label>
      <span>The +18 label comes from each provider's official policy; it does not change the quality ranking.</span></div>`;
    if (!list.length) return `${tools}<div class="tp-rank"><h4>No model with this label</h4></div>`;
    let html = "", last = "";
    for (const m of list) {
      const group = v.sort === "adult" ? `adult:${m.adult?.status || "unverified"}` : m.category;
      if (group !== last) {
        html += `<h4>${v.sort === "adult" ? ADULT_LABEL[m.adult?.status || "unverified"] : CATEGORY_LABEL[m.category]}</h4>`;
        last = group;
      }
      const cost = m.price_out !== undefined ? `US$ ${m.price_in}/${m.price_out} per 1M tokens (in/out, provider price)` : "price not reported";
      // one <span> per fact, so the interface language layer translates each one
      const used = m.history?.requests ? `Your use: ${m.history.lines} lines, ${Math.round(m.history.ok / m.history.requests * 100)}% of requests ok` : "";
      const facts = [quality(m), cost, used, m.adult?.restrictions?.[0] || "", m.structured ? "JSON output" : "", m.context ? `${Math.round(m.context / 1000)}k context` : "",
        m.capability === "name" ? "capability not reported by the provider: use Test connection" : "",
        m.unavailable ? "marked unavailable this session" : ""].filter(Boolean).map(f => `<span>${escapeHtml(f)}</span>`).join(" · ");
      html += `<button type="button" data-pick="${escapeHtml(m.id)}" aria-current="${String(m.id === p.model)}">
        <span class="tp-pos">#${m.position}</span>
        <span class="tp-m">${m.category === "recommended" ? '<span class="tp-star">★</span> ' : ""}${escapeHtml(m.label || m.id)}${m.label && m.label !== m.id ? ` <span class="tp-why">${escapeHtml(m.id)}</span>` : ""}${adultChip(m.adult)}</span>
        <span class="tp-why">${facts}</span></button>`;
    }
    return `${tools}<div class="tp-rank" role="list" aria-label="Translation models, best first">${html}</div>`;
  }

  function renderRouter() {
    if (!router) return;
    const modes = [["auto", "Auto (Smart AI Router)"], ["economy", "Economy"], ["manual", "Manual"]];
    $("[data-tp-mode]").innerHTML = modes.map(([v, label]) =>
      `<label><input type="radio" name="tp-mode" value="${v}" ${router.mode === v ? "checked" : ""}> ${label}</label>`).join("");
    const manual = router.mode === "manual";
    $("[data-tp-router]").innerHTML = router.providers.map((p, i) => `<div class="tp-rt" data-r="${p.id}">
      <label class="tp-name"><input type="checkbox" data-r-on ${p.enabled ? "checked" : ""} ${p.has_key ? "" : "disabled"}
        aria-label="Use ${escapeHtml(p.label)}"> <b>${escapeHtml(p.label)}</b></label>
      <span class="tp-chip ${p.eligible ? "ok" : ""}">${!p.has_key ? (p.key_missing ? "KEY NOT ON THIS COMPUTER" : "NO KEY") : !p.enabled ? "OFF" : p.eligible ? `#${router.providers.filter(q => q.eligible).indexOf(p) + 1} IN ROUTER` : "CHOOSE A MODEL"}</span>
      ${p.missing && (p.has_key || p.key_missing) ? `<span class="ap-note">${escapeHtml(p.missing)}</span>` : ""}
      ${conn[p.id] ? `<span class="tp-chip ${conn[p.id] === "model_available" || conn[p.id] === "connected" ? "ok" : ""}">${CONN[conn[p.id]] || escapeHtml(conn[p.id])}</span>` : ""}
      <span class="tp-chip">${p.model ? escapeHtml(p.model) : "no model"}</span>
      <span class="tp-chip">${p.price_per_million === null ? "price unknown" : `~US$ ${Number(p.price_per_million).toFixed(2)} / 1M ${p.unit === "characters" ? "chars" : "tokens (in+out)"}`}</span>
      <button type="button" class="ap-btn" data-r-up aria-label="Move ${escapeHtml(p.label)} up (higher priority)" ${i === 0 || manual ? "disabled" : ""}>▲</button>
      <button type="button" class="ap-btn" data-r-down aria-label="Move ${escapeHtml(p.label)} down (lower priority)" ${i === router.providers.length - 1 || manual ? "disabled" : ""}>▼</button>
      <button type="button" class="ap-btn" data-r-test ${p.has_key ? "" : "disabled"} title="Translates two short lines (a real, tiny request)">Test</button>
    </div>`).join("")
      + (router.unavailable.length ? `<div class="tp-rt"><span class="ap-note">Marked unavailable this session: ${router.unavailable.map(u => `${escapeHtml(u.provider)} · ${escapeHtml(u.model)} (${escapeHtml(u.code)})`).join(", ")}. A new test or key/model change clears it.</span></div>` : "");
  }

  async function saveRouter(patch) {
    try { router = await api.saveTranslationRouter(patch); renderRouter(); syncEngineOptions(); }
    catch (error) { onError(error, "AI Manager"); refresh(); }
  }

  host.addEventListener("click", async event => {
    const rowEl = event.target.closest("[data-r]");
    if (!rowEl || !router) return;
    const id = rowEl.dataset.r;
    const order = router.priority.slice();
    const at = order.indexOf(id);
    if (event.target.closest("[data-r-up],[data-r-down]")) {
      const to = at + (event.target.closest("[data-r-up]") ? -1 : 1);
      if (to < 0 || to >= order.length) return;
      [order[at], order[to]] = [order[to], order[at]];
      await saveRouter({ priority: order });
    } else if (event.target.closest("[data-r-test]")) {
      const button = event.target.closest("[data-r-test]");
      button.disabled = true;
      try {
        conn[id] = (await api.testTranslationProvider(id, { target: settings.get("translateTarget") || "pt-BR" })).state;
      } catch (error) { conn[id] = error.details?.state || "error"; }
      renderRouter();
    }
  });
  host.addEventListener("change", event => {
    if (event.target.matches("[data-r-on]")) saveRouter({ enabled: { [event.target.closest("[data-r]").dataset.r]: event.target.checked } });
    else if (event.target.matches('[name="tp-mode"]')) saveRouter({ mode: event.target.value });
  });

  function syncEngineOptions() {
    // "Your API key · <provider>" entries in the Translation engine select, for every provider with a key.
    const select = engineSelect();
    if (!select || !state) return;
    select.querySelectorAll("option[data-tp]").forEach(o => o.remove());
    if (router && router.mode !== "manual" && router.providers.some(p => p.eligible)) {
      const auto = document.createElement("option");
      auto.value = "api:auto";
      auto.dataset.tp = "1";
      auto.textContent = `AI Manager · ${router.mode === "economy" ? "Economy" : "Auto"} (Smart AI Router)`;
      select.append(auto);
    }
    for (const p of state.providers.filter(p => p.has_key)) {
      const option = document.createElement("option");
      option.value = `api:${p.id}`;
      option.dataset.tp = "1";
      option.textContent = `Your API key · ${p.label}${p.model ? ` (${p.model})` : ""}`;
      select.append(option);
    }
    select.value = String(settings.get("translateEngine"));
    if (select.value !== String(settings.get("translateEngine"))) select.value = "api";
  }

  function render() {
    if (!state) return;
    $("[data-tp-backend]").textContent = { windows: "Windows Credential Manager", keyring: "the system keyring",
      file: "a private file in the data folder (no system keyring found)" }[state.secret_backend] || state.secret_backend;
    $("[data-tp-list]").innerHTML = state.providers.map(row).join("");
    syncEngineOptions();
  }

  async function refresh() {
    try {
      router = await api.translationRouter();
      state = await api.translationProviders(); render(); renderRouter();
    } catch (error) { onError(error, "Translation providers"); }
  }

  async function refreshUsage() {
    try {
      const u = await api.translationUsage(15);
      const totals = u.totals.length ? `<table><tr><th>Provider · model</th><th>Requests</th><th>Tokens in / out</th><th>Characters</th><th>Cost</th><th>Errors</th></tr>
        ${u.totals.map(t => `<tr><td>${escapeHtml(t.provider)}${t.model ? ` · ${escapeHtml(t.model)}` : ""}</td><td>${n(t.requests)}</td>
          <td>${n(t.input_tokens)} / ${n(t.output_tokens)}</td><td>${n(t.characters)}</td><td>${money(t.cost)}</td><td>${n(t.errors)}</td></tr>`).join("")}</table>` : "";
      const recent = u.recent.length ? `<table><tr><th>When</th><th>Provider · model</th><th>Lines</th><th>Tokens in / out</th><th>Cost</th><th></th></tr>
        ${u.recent.map(e => `<tr><td>${new Date(e.ts * 1000).toLocaleString()}</td><td>${escapeHtml(e.provider)}${e.model ? ` · ${escapeHtml(e.model)}` : ""} → ${escapeHtml(e.target || "")}</td>
          <td>${n(e.lines)}</td><td>${n(e.input_tokens)} / ${n(e.output_tokens)}${e.characters && !e.input_tokens ? ` · ${n(e.characters)} chars` : ""}</td>
          <td>${money(e.cost, e.cost_source)}</td><td>${e.ok ? "" : `<span style="color:#e0674f">${escapeHtml(e.error || "error")}</span>`}</td></tr>`).join("")}</table>` : "";
      $("[data-tp-usage]").innerHTML = (u.count ? `${totals}<b>Last requests</b>${recent}` : '<span class="ap-note">No external translation yet.</span>')
        + `<div class="tp-acts"><span class="ap-note">Cost is shown only when the provider reports it, its price list is known
          (OpenRouter) or you entered your own prices; otherwise “not available”.</span>
          ${u.count ? '<button type="button" class="ap-btn" data-a="clear-usage">Clear history</button>' : ""}</div>`;
    } catch (error) { onError(error, "Usage history"); }
  }

  function fields(rowEl) {
    const get = name => rowEl.querySelector(`[data-f="${name}"]`);
    const body = { model: get("model")?.value.trim() ?? "" };
    if (get("api_key")?.value.trim()) body.api_key = get("api_key").value.trim();
    if (get("base_url")) body.base_url = get("base_url").value.trim();
    for (const name of ["price_in", "price_out"]) if (get(name)) body[name] = get(name).value.trim().replace(",", ".");
    return body;
  }

  function show(id, html, error = false) { outputs[id] = { html, error }; }

  $("[data-tp-list]").addEventListener("change", event => {
    const filter = event.target.closest("[data-adult-filter]"), sort = event.target.closest("[data-adult-sort]");
    if (!filter && !sort) return;
    const id = (filter || sort).dataset.adultFilter || (filter || sort).dataset.adultSort;
    view[id] = { ...(view[id] || { adult: "all", sort: "rank" }), ...(filter ? { adult: filter.value } : { sort: sort.value }) };
    render();
  });

  $("[data-tp-list]").addEventListener("click", async event => {
    const pick = event.target.closest("[data-pick]");
    if (pick) {                          // fills the field only: the saved model changes when the user presses Save
      const input = pick.closest("[data-p]").querySelector('[data-f="model"]');
      input.value = pick.dataset.pick;
      pick.parentElement.querySelectorAll("[data-pick]").forEach(b => b.setAttribute("aria-current", String(b === pick)));
      toast("Model filled in. Test connection, then Save to use it.");
      return;
    }
    const button = event.target.closest("[data-a]");
    if (!button) return;
    const rowEl = button.closest("[data-p]");
    const id = rowEl.dataset.p;
    const p = state.providers.find(x => x.id === id);
    const body = fields(rowEl);
    button.disabled = true;
    try {
      if (button.dataset.a === "save") {
        if (!body.api_key && !p.has_key) { toast("Paste the API key first."); return; }
        state = await api.saveTranslationProvider(id, body);
        show(id, "Saved. The key is stored on this computer only; the page shows just its last characters.");
        toast(`${p.label} saved.`);
      } else if (button.dataset.a === "test") {
        show(id, "Testing…"); render();
        const r = await api.testTranslationProvider(id, { api_key: body.api_key, model: body.model, base_url: body.base_url,
          target: settings.get("translateTarget") || "pt-BR" });
        if (r.state === "key_not_checked") {         // NVIDIA lists models without checking the key (providers.py)
          show(id, `${escapeHtml(r.provider)} checks the key only when it translates. Pick a model (List models) and test again.`);
          return;
        }
        if (r.state === "connected") {
          show(id, `Key accepted by ${escapeHtml(r.provider)}, but no model was tried. Pick a model and test again.`);
          return;
        }
        const u = r.usage || {};
        show(id, `Connected to ${escapeHtml(r.provider)}${r.model ? ` · ${escapeHtml(r.model)}` : ""} in ${r.latency_ms} ms.<br>`
          + r.sample.map((s, i) => `<span class="ap-mono">${escapeHtml(s)}</span> → ${escapeHtml(r.translations[i])}`).join("<br>")
          + `<br>${u.input_tokens ? `${n(u.input_tokens)} input + ${n(u.output_tokens)} output tokens` : `${n(u.characters)} characters`} · cost ${money(u.cost, u.cost_source)}`
          + (body.api_key && !p.has_key ? "<br><b>Not saved yet: press Save to keep this key.</b>" : "")
          + (body.model && body.model !== p.model ? "<br><b>This model is not saved yet: press Save so the Smart AI Router can use it.</b>" : ""));
        refreshUsage();
      } else if (button.dataset.a === "models") {
        const list = await api.translationProviderModels(id, { api_key: body.api_key, base_url: body.base_url });
        models[id] = list;
        const top = list.filter(m => m.category === "recommended").length;
        show(id, `${list.length} models can translate${list.some(m => m.price_in !== undefined) ? " (with the provider's prices)" : ""}`
          + `${top ? `, ${top} recommended` : ""}. Best first below (WMT25 human evaluation, or marked as estimate / no data). `
          + "Pick one or type any model, then Save. Image, audio and video models are left out of this list.");
      } else if (button.dataset.a === "default") {
        state = await api.setDefaultTranslationProvider(id);
        toast(`${p.label} is now the default translation provider.`);
      } else if (button.dataset.a === "remove") {
        if (!await confirmDialog(`Remove the ${p.label} API key from this computer?`, { ok: "Remove", danger: true })) return;
        state = await api.removeTranslationProviderKey(id);
        if (settings.get("translateEngine") === `api:${id}`) settings.set("translateEngine", "api");
        show(id, "Key removed.");
      }
      if (button.dataset.a === "save" || button.dataset.a === "remove") { router = await api.translationRouter(); renderRouter(); }
    } catch (error) {
      const stateText = { not_configured: "No key saved", invalid_key: "Key refused (401)", unauthorized: "Key not authorized (403)",
        model_unavailable: "Model unavailable for this key", temporary_failure: "Temporary failure, try again",
        model_incompatible: "The model answered in a format Toonix cannot read", rate_limited: "Request limit reached, try again shortly",
        no_quota: "No balance or quota left on this key", unreachable: "No connection to the provider" }[error.details?.state];
      show(id, `${stateText ? `<b>${stateText}</b>. ` : ""}${escapeHtml(error.message)}`, true);
      if (!["auth_failed", "quota_exceeded", "rate_limited", "model_not_found", "model_unavailable_for_account", "provider_not_configured", "provider_bad_response", "empty_response"].includes(error.code)) onError(error, p.label);
    } finally {
      button.disabled = false;
      // Re-render, but keep what was typed (a key being tested, a model) unless it was just saved/removed.
      const typed = button.dataset.a === "save" || button.dataset.a === "remove" ? null
        : Object.fromEntries([...rowEl.querySelectorAll("[data-f]")].map(input => [input.dataset.f, input.value]));
      render();
      if (typed) host.querySelectorAll(`[data-p="${id}"] [data-f]`).forEach(input => { input.value = typed[input.dataset.f] ?? input.value; });
    }
  });

  $("[data-tp-usage]").addEventListener("click", async event => {
    if (!event.target.closest('[data-a="clear-usage"]')) return;
    if (!await confirmDialog("Clear the usage history? (Your keys and settings are kept.)", { ok: "Clear history", danger: true })) return;
    try { await api.clearTranslationUsage(); refreshUsage(); } catch (error) { onError(error, "Usage history"); }
  });

  return {
    open() { refresh(); refreshUsage(); },
    close() { host.querySelectorAll('[data-f="api_key"]').forEach(input => { input.value = ""; }); },   // never keep a typed key around
  };
}
