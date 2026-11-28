/* Settings → Translation memory: look up, edit, approve or remove the lines Toonix learned from your own
 * corrections (server: toonix/core/translation_memory.py). Private: kept in the data folder only.
 *
 *   createTranslationMemoryPage({ host, api, toast, onError }) */
import { confirmDialog } from "./dialog.js";

const CSS = `
.tm-tools { display: flex; gap: 6px; padding: 10px 14px; border-bottom: 1px solid var(--line); }
.tm-tools input { flex: 1; min-width: 0; }
.tm-list { max-height: 420px; overflow-y: auto; }
.tm-row { display: grid; grid-template-columns: 1fr 1fr auto; gap: 8px; align-items: start; padding: 8px 14px; border-bottom: 1px solid var(--line); }
.tm-row small { display: block; color: var(--muted); }
.tm-row textarea { width: 100%; min-height: 34px; resize: vertical; box-sizing: border-box; font: inherit; }
.tm-row .tm-acts { display: flex; flex-direction: column; gap: 4px; }
.tm-row.off { opacity: .55; }
.tm-sep { margin-left: 12px; }   /* space, not "·" (DESIGN.md 13) */
`;

export function createTranslationMemoryPage({ host, api, toast = () => {}, onError = () => {} }) {
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);
  host.innerHTML = `
    <section class="ap-section"><h3>Translation memory</h3>
      <p class="ap-note" style="margin:0;padding:10px 14px;border-bottom:1px solid var(--line)">Lines you corrected by hand or
        approved are remembered per project and language, and reused the next time the same line appears (no AI call).
        AI output is never learned on its own. Private: stored only on this computer.</p>
      <div class="tm-tools"><input type="search" data-tm-q placeholder="Search original or translation" aria-label="Search the translation memory">
        <button type="button" class="ap-btn" data-tm-refresh>Refresh</button></div>
      <div class="tm-list" data-tm-list><span class="ap-note" style="padding:10px 14px;display:block">Loading…</span></div>
    </section>`;
  const list = host.querySelector("[data-tm-list]");
  const search = host.querySelector("[data-tm-q]");
  const esc = text => String(text ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  let entries = [];
  let timer = 0;

  async function load() {
    try { entries = (await api.translationMemory({ q: search.value.trim() || undefined })).entries || []; }
    catch (error) { onError(error, "Could not load the translation memory"); return; }
    render();
  }

  function render() {
    if (!entries.length) {
      list.innerHTML = `<span class="ap-note" style="padding:10px 14px;display:block">${search.value.trim()
        ? "No line matches this search." : "Nothing learned yet: correct a translation in the editor and it is remembered here."}</span>`;
      return;
    }
    list.innerHTML = entries.map(e => `
      <div class="tm-row${e.approved ? "" : " off"}" data-id="${esc(e.id)}">
        <div><span data-no-i18n>${esc(e.source)}</span><small><span>${esc(e.target)}</span><span class="tm-sep">${e.project ? "this project" : "outside projects"}</span></small></div>
        <div><textarea data-tm-text aria-label="Translation">${esc(e.translation)}</textarea>
          <small><span>${e.uses ? `Reused ${e.uses} time(s)` : "Not reused yet"}</span>${e.history?.length ? `<span class="tm-sep">${e.history.length} earlier version(s)</span>` : ""}</small></div>
        <div class="tm-acts">
          <button type="button" class="ap-btn" data-tm="save">Save</button>
          <button type="button" class="ap-btn" data-tm="approve">${e.approved ? "Stop reusing" : "Approve"}</button>
          <button type="button" class="ap-btn" data-tm="delete">Delete</button>
        </div>
      </div>`).join("");
  }

  list.addEventListener("click", async event => {
    const button = event.target.closest("[data-tm]");
    const row = button?.closest("[data-id]");
    if (!row) return;
    const entry = entries.find(e => e.id === row.dataset.id);
    try {
      if (button.dataset.tm === "save") {
        await api.updateTranslationMemory(entry.id, { translation: row.querySelector("[data-tm-text]").value });
        toast("Saved in the translation memory.");
      } else if (button.dataset.tm === "approve") {
        await api.updateTranslationMemory(entry.id, { approved: !entry.approved });
      } else if (button.dataset.tm === "delete") {
        if (!await confirmDialog(`Delete this line from the translation memory?\n\n${entry.source}`, { ok: "Delete", danger: true })) return;
        await api.deleteTranslationMemory(entry.id);
      }
      await load();
    } catch (error) { onError(error, "Could not change the translation memory"); }
  });
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(load, 250); });
  host.querySelector("[data-tm-refresh]").addEventListener("click", load);
  load();
  return { refresh: load };
}
