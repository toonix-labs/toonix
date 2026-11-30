/* AutoPilot panel: "Process chapter" in the chapter panel, live progress per step, and the Page Inspector
 * result (only the pages that need a human, each with an Open button). Review mode: "Next page to review" walks the
 * pages still to check; "Mark reviewed" takes a page off that list (saved on the server, kept with the project).
 * Server: toonix/api/autopilot.py. Engine and languages come from Settings → Translation.
 *
 *   createAutopilotPanel({ api, settings, actions, panel, openPage, chapterChanged })
 *   .chapterReady(batchId)   call when a chapter is shown (the button appears, a running/finished run is shown)
 *   .reset()                 call when the chapter is closed */

const CSS = `
.apl-panel { margin-top: 9px; padding-top: 8px; border-top: 1px solid #e3e6da; font-size: var(--font-size-meta); color: #424a34; }
.apl-panel[hidden] { display: none; }
.apl-steps { display: grid; grid-template-columns: repeat(4, 1fr); gap: 4px; margin: 6px 0; }
.apl-step { padding: 4px 5px; border: 1px solid #dce1cf; border-radius: 5px; text-align: center; }
.apl-step b { display: block; font-size: 11px; }
.apl-result { display: flex; flex-wrap: wrap; gap: 4px 10px; margin: 6px 0; font-weight: 700; }
.apl-level-critical { color: #b3261e; } .apl-level-attention { color: #a05a00; } .apl-level-warning { color: #6b5e00; }
.apl-level-approved { color: #2f6b2f; }
.apl-issues { display: flex; flex-direction: column; gap: 4px; max-height: 180px; overflow-y: auto; margin: 0; padding: 0; list-style: none; }
.apl-issues li { display: flex; gap: 6px; align-items: flex-start; }
.apl-issues li span { flex: 1; min-width: 0; }
.apl-error { color: #b3261e; font-weight: 700; }
.apl-i::before { content: " · "; }
.apl-issues li.apl-reviewed { opacity: .55; }
.apl-review-bar { display: flex; gap: 6px; align-items: center; margin: 4px 0 6px; }
`;

const STEPS = [["translate", "Translation"], ["clean", "Cleaning"], ["place", "Text placement"], ["letter", "Lettering"]];
const LEVEL = { critical: "Critical", attention: "Attention", warning: "Warning", approved: "Approved" };

export function createAutopilotPanel({ api, settings, actions, panel, openPage, chapterChanged }) {
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);

  const button = document.createElement("button");
  button.type = "button";
  button.className = "batch-action primary";
  button.dataset.tour = "process-chapter";   // highlighted by the guided tutorial (onboarding-content.js)
  button.hidden = true;
  button.textContent = "Process chapter";
  button.title = "AutoPilot: translate, clean, place and letter every page on this computer, then show only the pages that need you";
  actions.prepend(button);

  const box = document.createElement("div");
  box.className = "apl-panel";
  box.hidden = true;
  box.setAttribute("aria-live", "polite");
  panel.append(box);

  let batchId = null;
  let timer = 0;
  let lastStatus = null;
  let lastOpened = 0;            // page number last opened from the panel: "Next page to review" goes on from here
  let toReview = [];

  const option = (key, fallback) => { try { return settings?.get(key) ?? fallback; } catch { return fallback; } };
  const esc = text => String(text ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

  function stepCounts(state, step) {
    const pages = Object.values(state.pages || {});
    const finished = pages.filter(p => ["done", "warning", "skipped"].includes(p[step])).length;
    if (pages.some(p => p[step] === "running")) return "running";
    if (pages.length && finished === pages.length) return "done";
    return finished ? `${finished}/${pages.length}` : "waiting";
  }

  function render(state) {
    const running = state.status === "running";
    button.disabled = running;
    button.textContent = running ? "Processing…" : state.status === "idle" ? "Process chapter"
      : state.status === "interrupted" || state.status === "cancelled" ? "Resume processing" : "Process chapter again";
    if (state.status === "idle") { box.hidden = true; return; }
    box.hidden = false;
    const p = state.progress || {};
    const percent = p.pages ? Math.round(100 * Object.values(state.pages).reduce(
      (n, page) => n + STEPS.filter(([s]) => ["done", "warning", "skipped", "failed"].includes(page[s])).length, 0) / (p.pages * STEPS.length)) : 0;
    const heading = running ? `Processing the chapter: ${percent}%`
      : state.status === "done" ? "Chapter processed"
      : state.status === "cancelled" ? "Processing stopped" : "Processing interrupted: resume to continue";
    let html = `<strong>${esc(heading)}</strong>`;
    if (state.error) html += `<div class="apl-error">${esc(state.error)}</div>`;
    html += `<div class="apl-steps">${STEPS.map(([s, label]) => `<div class="apl-step">${esc(label)}<b>${esc(statusLabel(stepCounts(state, s)))}</b></div>`).join("")}</div>`;
    if (running) html += `<button type="button" class="batch-action" data-ap="cancel">Stop</button>`;
    const ins = state.inspection;
    if (!running && ins) {
      const c = ins.counts;
      html += `<div class="apl-result"><span>Pages processed: ${p.pages}</span>`
        + `<span class="apl-level-approved">Approved: ${c.approved}</span>`
        + `<span>Pages to review: ${ins.to_review.length}</span>`
        + (c.critical ? `<span class="apl-level-critical">Critical: ${c.critical}</span>` : "")
        + (c.attention ? `<span class="apl-level-attention">Attention: ${c.attention}</span>` : "")
        + (c.warning ? `<span class="apl-level-warning">Warning: ${c.warning}</span>` : "")
        + (c.reviewed ? `<span class="apl-level-approved">Reviewed: ${c.reviewed}</span>` : "") + `</div>`;
      const review = ins.pages.filter(page => page.level !== "approved");
      toReview = ins.to_review;
      if (review.length) {
        html += `<div class="apl-review-bar">` + (toReview.length
          ? `<button type="button" class="batch-action primary" data-ap="next">Next page to review</button>`
          : `<span class="apl-level-approved">All flagged pages reviewed.</span>`) + `</div>`;
        html += `<ul class="apl-issues">${review.map(page => `<li${page.reviewed ? ` class="apl-reviewed"` : ""}><button type="button" class="batch-action" data-ap="open" data-page="${page.page}">Open page ${page.page}</button>`
          // one element per message: the PT-BR dictionary translates whole text nodes
          + `<span><b class="apl-level-${page.level}">${esc(LEVEL[page.level])}</b>${page.issues.map(i => `<span class="apl-i">${esc(i)}</span>`).join("")}</span>`
          + `<button type="button" class="batch-action" data-ap="review" data-page="${page.page}" data-reviewed="${page.reviewed ? "0" : "1"}">${page.reviewed ? "Undo review" : "Mark reviewed"}</button></li>`).join("")}</ul>`;
      } else {
        html += `<div class="apl-level-approved">No problems found: nothing to review.</div>`;
      }
    }
    box.innerHTML = html;
  }

  const statusLabel = value => ({ running: "in progress", done: "done", waiting: "waiting" })[value] || value;

  async function poll() {
    clearTimeout(timer);
    const id = batchId;
    if (!id) return;
    let state;
    try { state = await api.autopilot(id); } catch { timer = setTimeout(poll, 3000); return; }
    if (id !== batchId) return;
    const wasRunning = lastStatus === "running";
    lastStatus = state.status;
    render(state);
    if (state.status === "running") timer = setTimeout(poll, 1000);
    else if (wasRunning) chapterChanged?.(id);          // pages changed on the server: show the new images
  }

  button.addEventListener("click", async () => {
    if (!batchId) return;
    button.disabled = true;
    try {
      await api.startAutopilot(batchId, {
        engine: option("translateEngine", "argos") || "argos", source: option("translateSource", "auto") || "auto",
        target: option("translateTarget", "pt-BR") || "pt-BR", context: option("translateContext", true) !== false,
      });
      lastStatus = "running";
    } catch (error) {
      box.hidden = false;
      box.innerHTML = `<div class="apl-error">${esc(error?.message || error)}</div>`;
      button.disabled = false;
      return;
    }
    poll();
  });

  box.addEventListener("click", event => {
    const target = event.target.closest("[data-ap]");
    if (!target || !batchId) return;
    if (target.dataset.ap === "cancel") api.cancelAutopilot(batchId).catch(() => {});
    if (target.dataset.ap === "open") open(Number(target.dataset.page));
    if (target.dataset.ap === "next" && toReview.length) open(toReview.find(n => n > lastOpened) ?? toReview[0]);
    if (target.dataset.ap === "review") {
      const id = batchId;
      target.disabled = true;
      api.reviewAutopilotPage(id, Number(target.dataset.page), target.dataset.reviewed === "1")
        .then(state => { if (id === batchId) render(state); })
        .catch(error => { target.disabled = false; target.title = String(error?.message || error); });
    }
  });

  function open(page) {
    lastOpened = page;
    openPage(page - 1);
  }

  return {
    chapterReady(id) {
      if (id === batchId) return;
      batchId = id;
      lastStatus = null;
      lastOpened = 0;
      toReview = [];
      button.hidden = !id;
      box.hidden = true;
      if (id) poll();
    },
    reset() { this.chapterReady(null); clearTimeout(timer); },
  };
}
