/* First run + guided tutorial + "Learn to use Toonix" (server: toonix/api/onboarding.py, docs/ONBOARDING.md).
 *
 *   const onboarding = createOnboarding({ api, settings, workspaces, setPerformance, toast, onError });
 *   onboarding.start()          once at boot: recommended settings (new installation only), welcome (once), learning centre
 *   onboarding.open("nvidia")   run a topic (TRACKS in onboarding-content.js); also from the learning centre
 *
 * The tutorial walks the REAL interface: each step opens its screen (workspace view, Settings category), highlights
 * an element and shows a small card next to it. Nothing is clicked or changed for the user, and the page stays usable
 * (the dimming takes no click). Progress is saved on the server at every step, so closing Toonix — or updating it —
 * resumes where it stopped. "Not now" / × never disable the tutorial: it stays on the home screen.
 * No pop-up at later starts: the welcome shows once, and only on a new installation. */
import { STEPS, TRACKS, TOPICS, CHAPTERS, UI } from "./onboarding-content.js";
import { uiLanguage } from "./i18n.js";
import { confirmDialog } from "./dialog.js";

const CSS = `
.ob-welcome { width: min(560px, calc(100vw - 32px)); max-height: calc(100vh - 32px); padding: 0; border: 1px solid var(--line);
  border-radius: var(--radius-md); background: var(--panel); color: var(--ink); box-shadow: var(--shadow-float); overflow: auto; }
.ob-welcome::backdrop { background: rgba(10, 12, 9, .45); }
.ob-welcome .ob-w-head { display: flex; align-items: center; gap: 12px; padding: 22px 24px 0; }
.ob-mark { flex: 0 0 auto; display: grid; place-items: center; width: 40px; height: 40px; border-radius: 9px; transform: rotate(-4deg);
  background: var(--color-accent); color: var(--color-accent-on); font: 800 18px/1 var(--font-display); }
.ob-welcome h2 { margin: 0; font: 650 var(--font-size-title, 20px)/1.2 var(--font-display); }
.ob-welcome .ob-lead { margin: 4px 0 0; color: var(--muted); font-size: 13px; }
.ob-welcome .ob-w-body { padding: 14px 24px 4px; font-size: 13.5px; line-height: 1.55; }
.ob-welcome .ob-w-body p { margin: 0 0 10px; }
.ob-rec { margin: 0 0 10px; padding: 10px 14px; border-left: 3px solid var(--color-accent-line); background: var(--paper); }
.ob-rec b { display: block; margin-bottom: 4px; font-size: 12.5px; }
.ob-rec ul { margin: 0; padding-left: 18px; }
.ob-rec li { margin: 2px 0; }
.ob-rec small { display: block; margin-top: 6px; color: var(--muted); font-family: var(--font-mono); font-size: 11px; }
.ob-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; padding: 12px 24px 20px; }
.ob-btn { min-height: 32px; padding: 0 14px; border: 1px solid var(--line); border-radius: 4px; background: transparent; color: var(--ink);
  font: 650 12.5px/1 var(--font-sans); cursor: pointer; transition: background-color .14s ease-out, border-color .14s ease-out; }
.ob-btn:hover:not(:disabled) { border-color: var(--muted); background: var(--color-surface-hover); }
.ob-btn.primary { background: var(--color-accent); border-color: var(--color-accent); color: var(--color-accent-on); }
.ob-btn.primary:hover:not(:disabled) { background: var(--color-accent-hover); border-color: var(--color-accent-hover); }
.ob-btn:disabled { opacity: .45; cursor: default; }
.ob-btn:focus-visible, .ob-card a:focus-visible, .ob-x:focus-visible { outline: 3px solid var(--color-focus-ring); outline-offset: 2px; }

/* Tour: a highlight ring around the real element + a card beside it. Neither takes a click from the page. */
.ob-dim { position: fixed; inset: 0; z-index: 2147482990; pointer-events: none; background: rgba(10, 12, 9, .32); }
.ob-spot { position: fixed; z-index: 2147482991; pointer-events: none; border-radius: 6px;
  box-shadow: 0 0 0 2px var(--color-accent-line), 0 0 0 6px color-mix(in srgb, var(--color-accent) 22%, transparent), 0 0 0 9999px rgba(10, 12, 9, .32);
  transition: left .2s ease-out, top .2s ease-out, width .2s ease-out, height .2s ease-out; }
.ob-card { position: fixed; z-index: 2147482992; width: min(360px, calc(100vw - 24px)); max-height: calc(100vh - 24px); overflow: auto;
  border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel); color: var(--ink); box-shadow: var(--shadow-float);
  font-size: 13px; line-height: 1.5; animation: ob-in .16s ease-out; }
@keyframes ob-in { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }
.ob-card .ob-c-head { display: flex; align-items: center; gap: 8px; padding: 12px 14px 0; color: var(--muted);
  font: 600 var(--font-size-meta, 11px)/1.2 var(--font-mono); }
.ob-card .ob-count { margin-left: auto; }
.ob-card .ob-x { width: 26px; height: 26px; border: 0; border-radius: 4px; background: transparent; color: var(--muted);
  font-size: 16px; line-height: 1; cursor: pointer; }
.ob-card .ob-x:hover { background: var(--color-surface-hover); color: var(--ink); }
.ob-card h3 { margin: 6px 14px 0; font: 650 15px/1.3 var(--font-display); }
.ob-card .ob-c-body { padding: 6px 14px 4px; }
.ob-card .ob-c-body p { margin: 0 0 8px; }
.ob-card .ob-c-body ol, .ob-card .ob-c-body ul { margin: 0 0 8px; padding-left: 20px; }
.ob-card .ob-c-body li { margin: 2px 0; }
.ob-card .ob-c-body a { color: var(--color-accent-ink, var(--ink)); text-decoration: underline; }
.ob-card .ob-note { margin: 0 14px 6px; padding: 6px 10px; border-left: 3px solid var(--color-info, var(--line)); color: var(--muted); font-size: 12px; }
.ob-progress { display: flex; gap: 3px; padding: 6px 14px 0; }
.ob-progress i { flex: 1; height: 3px; border-radius: 2px; background: var(--line); }
.ob-progress i.done { background: var(--color-accent-line); }
.ob-card .ob-c-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 10px 14px 12px; }
.ob-card .ob-c-actions .ob-later { margin-right: auto; border-color: transparent; color: var(--muted); padding: 0 6px; }
@media (max-width: 600px) { .ob-card { left: 12px !important; right: 12px; top: auto !important; bottom: 12px; width: auto; } }
@media (prefers-reduced-motion: reduce) { .ob-spot { transition: none; } .ob-card { animation: none; } }

/* Learning centre on the home screen: present, quiet (no colour block, one line + small buttons). */
.ob-learn { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px 16px; align-items: center; margin-bottom: 14px;
  padding: 12px 14px; border: 1px solid var(--line); background: var(--panel); font-size: 12px; }
.ob-learn h3 { margin: 0 0 2px; font: 650 13px/1.3 var(--font-display); }
.ob-learn p { margin: 0; color: var(--muted); }
.ob-learn .ob-l-main { display: flex; flex-wrap: wrap; gap: 6px; justify-content: flex-end; }
.ob-learn .ob-topics { grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: 4px 6px; padding-top: 8px; border-top: 1px solid var(--line); }
.ob-learn .ob-topics button { min-height: 26px; padding: 0 9px; border: 1px solid var(--line); border-radius: 4px; background: transparent;
  color: var(--ink); font: 600 var(--font-size-meta, 11px)/1 inherit; cursor: pointer; }
.ob-learn .ob-topics button:hover { border-color: var(--color-accent-line); background: var(--color-surface-hover); }
.ob-learn .ob-topics .ob-restore { margin-left: auto; border-color: transparent; color: var(--muted); }
@media (max-width: 700px) { .ob-learn { grid-template-columns: 1fr; } .ob-learn .ob-l-main { justify-content: flex-start; } }
`;

const STEP_BY_ID = Object.fromEntries(STEPS.map(step => [step.id, step]));
const visible = el => {
  if (!el || !el.isConnected) return false;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden";
};

export function createOnboarding({ api, settings, workspaces, setPerformance = () => {}, toast = () => {}, onError = () => {},
                                   lang = uiLanguage(), doc = document }) {
  const L = lang === "en" ? "en" : "pt";
  const ui = UI[L];
  const style = doc.createElement("style");
  style.textContent = CSS;
  doc.head.append(style);

  let state = null;          // server state (GET /api/onboarding)
  let recommendation = null; // last recommendation shown (welcome)
  let tour = null;           // { track, ids, index, els, timer }

  const save = body => api.saveOnboarding(body).then(next => { state = next; renderLearn(); return next; })
    .catch(error => onError(error, "Tutorial"));

  // ---- recommended settings ------------------------------------------------------------------------
  function userSetClientKeys() {
    try { return new Set(Object.keys(JSON.parse(localStorage.getItem("toonix-settings") || "{}"))); } catch { return new Set(); }
  }
  function hasSavedPerformance() {
    try { return localStorage.getItem("toonix-performance") !== null; } catch { return true; }
  }
  // first_run: only what the user never set; restore: everything (the user asked).
  function applyClient(values, { onlyUnset }) {
    const set = userSetClientKeys();
    for (const [key, value] of Object.entries(values || {})) {
      if (key === "performance") {
        if (!onlyUnset || !hasSavedPerformance()) setPerformance(value);
      } else if (!onlyUnset || !set.has(key)) {
        settings.set(key, value);
      }
    }
  }
  async function applyFirstRun() {
    const out = await api.applyRecommendedSettings("first_run");
    if (out.onboarding) state = out.onboarding;
    recommendation = out;
    if (out.applied) applyClient(out.recommended.client, { onlyUnset: true });
    return out;
  }
  async function restoreRecommended() {
    if (!await confirmDialog(ui.restoreConfirm, { ok: ui.restore })) return;
    try {
      const out = await api.applyRecommendedSettings("restore");
      applyClient(out.recommended.client, { onlyUnset: false });
      if (out.onboarding) state = out.onboarding;
      toast(ui.restored);
    } catch (error) { onError(error, ui.restore); }
  }

  // ---- welcome (first run of a new installation, once) ---------------------------------------
  function openWelcome() {
    const dialog = doc.createElement("dialog");
    dialog.className = "ob-welcome";
    dialog.setAttribute("data-no-i18n", "");
    dialog.setAttribute("aria-labelledby", "ob-w-title");
    const rec = recommendation?.recommended;
    dialog.innerHTML = `
      <div class="ob-w-head"><span class="ob-mark" aria-hidden="true">T.</span>
        <div><h2 id="ob-w-title">${ui.welcomeTitle}</h2><p class="ob-lead">${ui.welcomeLead}</p></div></div>
      <div class="ob-w-body">${ui.welcomeWhat}
        ${rec ? `<div class="ob-rec"><b>${ui.welcomeReady}</b><ul>${ui.recLines(rec).map(line => `<li>${line}</li>`).join("")}</ul>
          <small>${ui.hw(recommendation.hardware || {})}</small></div>` : ""}
        <p>${ui.welcomeNoPaid}</p></div>
      <div class="ob-actions">
        <button type="button" class="ob-btn" data-ob="later">${ui.notNow}</button>
        <button type="button" class="ob-btn primary" data-ob="start">${ui.start}</button></div>`;
    doc.body.append(dialog);
    const close = choice => {
      dialog.close();
      dialog.remove();
      if (choice === "start") open("full", null, { welcome_seen: true });
      else save({ welcome_seen: true, ...(state?.status === "not_started" ? { status: "skipped" } : {}) });
    };
    dialog.querySelector('[data-ob="start"]').addEventListener("click", () => close("start"));
    dialog.querySelector('[data-ob="later"]').addEventListener("click", () => close("later"));
    dialog.addEventListener("cancel", event => { event.preventDefault(); close("later"); });   // Esc = Not now
    dialog.showModal();
    dialog.querySelector('[data-ob="start"]').focus();
    return dialog;
  }

  // ---- the tour ----------------------------------------------------------------------------------
  function open(track = "full", fromStep = null, firstSave = {}) {
    const ids = TRACKS[track] || TRACKS.full;
    const index = Math.max(0, fromStep ? ids.indexOf(fromStep) : 0);
    end({ silent: true });
    tour = { track: TRACKS[track] ? track : "full", ids, index, els: build(), firstSave };
    tour.timer = setInterval(place, 300);          // the layout moves (panels, screens): follow it
    window.addEventListener("resize", place);
    show(index);
  }

  function build() {
    const dim = doc.createElement("div");
    dim.className = "ob-dim";
    const spot = doc.createElement("div");
    spot.className = "ob-spot";
    const card = doc.createElement("section");
    card.className = "ob-card";
    card.setAttribute("role", "dialog");
    card.setAttribute("aria-modal", "false");
    card.setAttribute("aria-labelledby", "ob-c-title");
    card.setAttribute("data-no-i18n", "");          // written in the user's language already (onboarding-content.js)
    card.addEventListener("keydown", event => {
      if (event.key === "Escape") { event.stopPropagation(); pause(); }
    });
    card.addEventListener("click", event => {
      const action = event.target.closest("[data-ob]")?.dataset.ob;
      if (action === "next") next();
      else if (action === "back") show(tour.index - 1);
      else if (action === "later") pause();
      else if (action === "close") closeTour();
    });
    doc.body.append(dim, spot, card);
    return { dim, spot, card, target: null };
  }

  function targetOf(step) {
    for (const selector of step.target || []) {
      const el = [...doc.querySelectorAll(selector)].find(visible);
      if (el) return el;
    }
    return null;
  }

  async function show(index) {
    if (!tour) return;
    tour.index = Math.min(Math.max(index, 0), tour.ids.length - 1);
    const step = STEP_BY_ID[tour.ids[tour.index]];
    save({ ...tour.firstSave, status: "in_progress", track: tour.track, step: step.id });
    tour.firstSave = {};
    try {
      if (step.view && workspaces?.view !== step.view) await workspaces?.workspace?.setView(step.view);
      if (step.cat) workspaces?.settingsPage?.showCategory?.(step.cat);
    } catch (error) { onError(error, "Tutorial"); }
    if (!tour) return;
    await new Promise(resolve => setTimeout(resolve, 120));     // let the screen render before measuring
    if (!tour) return;
    tour.els.target = targetOf(step);
    renderCard(step);
    tour.els.target?.scrollIntoView?.({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    place();
    tour.els.card.querySelector('[data-ob="next"]')?.focus({ preventScroll: true });
  }

  function renderCard(step) {
    const { card } = tour.els;
    const total = tour.ids.length;
    const chapters = [...new Set(tour.ids.map(id => STEP_BY_ID[id].chapter))];
    const chapterIndex = chapters.indexOf(step.chapter) + 1;
    const last = tour.index === total - 1;
    card.innerHTML = `
      <div class="ob-c-head"><span>${chapters.length > 1 ? `${ui.chapterOf(chapterIndex, chapters.length)} · ` : ""}${CHAPTERS[step.chapter][L]}</span>
        <span class="ob-count" aria-label="${ui.stepOf(tour.index + 1, total)}">${tour.index + 1} / ${total}</span>
        <button type="button" class="ob-x" data-ob="close" aria-label="${ui.close}" title="${ui.close}">×</button></div>
      <div class="ob-progress" aria-hidden="true">${tour.ids.map((_, i) => `<i class="${i <= tour.index ? "done" : ""}"></i>`).join("")}</div>
      <h3 id="ob-c-title">${step.title[L]}</h3>
      <div class="ob-c-body" aria-live="polite">${step.body[L]}</div>
      ${step.target?.length && !tour.els.target ? `<p class="ob-note">${ui.missingTarget}</p>` : ""}
      <div class="ob-c-actions">
        <button type="button" class="ob-btn ob-later" data-ob="later">${ui.later}</button>
        <button type="button" class="ob-btn" data-ob="back" ${tour.index === 0 ? "disabled" : ""}>${ui.back}</button>
        <button type="button" class="ob-btn primary" data-ob="next">${last ? ui.finish : ui.next}</button>
      </div>`;
  }

  function place() {
    if (!tour) return;
    const { spot, card, dim } = tour.els;
    let target = tour.els.target;
    if (target && !visible(target)) target = tour.els.target = targetOf(STEP_BY_ID[tour.ids[tour.index]]);
    const vw = window.innerWidth, vh = window.innerHeight, cw = card.offsetWidth || 360, ch = card.offsetHeight || 240, gap = 14;
    if (!target) {
      spot.hidden = true;
      dim.hidden = false;
      card.style.left = `${Math.max(12, (vw - cw) / 2)}px`;
      card.style.top = `${Math.max(12, (vh - ch) / 2)}px`;
      return;
    }
    dim.hidden = true;
    spot.hidden = false;
    const r = target.getBoundingClientRect();
    const pad = 4;
    const box = { left: Math.max(2, r.left - pad), top: Math.max(2, r.top - pad) };
    box.width = Math.min(vw - 4, r.right + pad) - box.left;
    box.height = Math.min(vh - 4, r.bottom + pad) - box.top;
    Object.assign(spot.style, { left: `${box.left}px`, top: `${box.top}px`, width: `${box.width}px`, height: `${box.height}px` });
    // Beside the element when there is room (right, left), else below, else above; always inside the window.
    let left, top;
    if (box.left + box.width + gap + cw <= vw - 12) { left = box.left + box.width + gap; top = box.top; }
    else if (box.left - gap - cw >= 12) { left = box.left - gap - cw; top = box.top; }
    else if (box.top + box.height + gap + ch <= vh - 12) { left = box.left; top = box.top + box.height + gap; }
    else { left = box.left; top = box.top - gap - ch; }
    card.style.left = `${Math.min(Math.max(12, left), vw - cw - 12)}px`;
    card.style.top = `${Math.min(Math.max(12, top), vh - ch - 12)}px`;
  }

  function next() {
    if (tour.index < tour.ids.length - 1) { show(tour.index + 1); return; }
    const track = tour.track;
    end();
    save({ status: "completed", track, step: null });
    toast(ui.learnDone);
  }
  function pause() {
    end();
    toast(ui.paused);
  }
  function closeTour() {
    if (!tour) return;
    const step = tour?.ids[tour.index];
    end();
    save({ status: "skipped", step });      // ended: still available (and resumable) on the home screen
  }
  function end() {
    if (!tour) return;
    clearInterval(tour.timer);
    window.removeEventListener("resize", place);
    for (const el of [tour.els.dim, tour.els.spot, tour.els.card]) el.remove();
    tour = null;
  }

  // ---- learning centre on the home screen ------------------------------------------------------
  function renderLearn() {
    const slot = workspaces?.home?.learnSlot;
    if (!slot || !state) return;
    slot.setAttribute("data-no-i18n", "");
    const step = state.step && STEP_BY_ID[state.step];
    const resumable = step && ["in_progress", "skipped"].includes(state.status);
    const line = resumable ? ui.learnResume(step.title[L]) : state.status === "completed" ? ui.learnDone : ui.learnFirst;
    const main = resumable
      ? `<button type="button" class="ob-btn" data-learn="restart">${ui.restart}</button>
         <button type="button" class="ob-btn primary" data-learn="resume">${ui.resume}</button>`
      : `<button type="button" class="ob-btn ${state.status === "completed" ? "" : "primary"}" data-learn="full">${state.status === "completed" ? ui.restart : ui.startFull}</button>`;
    slot.innerHTML = `<section class="ob-learn" aria-labelledby="ob-l-title">
      <div><h3 id="ob-l-title">${ui.learnTitle}</h3><p>${line}</p></div>
      <div class="ob-l-main">${main}</div>
      <div class="ob-topics" role="group" aria-label="${ui.learnTitle}">${TOPICS.filter(([id]) => id !== "full" || (resumable && state.track !== "full"))
        .map(([id, label]) => `<button type="button" data-learn="${id}">${label[L]}</button>`).join("")}
        <button type="button" class="ob-restore" data-learn="restore">${ui.restore}</button></div></section>`;
  }
  function onLearnClick(event) {
    const action = event.target.closest("[data-learn]")?.dataset.learn;
    if (!action) return;
    if (action === "restore") restoreRecommended();
    else if (action === "resume") open(state.track, state.step);
    else if (action === "restart") open(state.track === "full" ? "full" : state.track);
    else open(action);
  }
  workspaces?.home?.learnSlot?.addEventListener("click", onLearnClick);

  async function start() {
    try {
      state = await api.onboarding();
      // Phone access cannot change settings (403): the computer applies them on its next start.
      if (state.preconfig?.state === "pending") await applyFirstRun().catch(() => null);
      renderLearn();
      if (state.show_welcome) {
        if (!recommendation) recommendation = await api.onboardingRecommendation().catch(() => null);
        openWelcome();
      }
    } catch (error) { onError(error, "Tutorial"); }
  }

  return { start, open, end, restoreRecommended, get state() { return state; }, get running() { return Boolean(tour); } };
}
