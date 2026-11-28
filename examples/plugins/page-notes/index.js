/* Example Toonix plugin: notes per page.
 * Copy this folder into the "plugins" folder of Toonix (or zip it and use Manage plugins → Install).
 * Everything a plugin may use comes from `ctx` (see docs/plugins.md). */

export function activate(ctx) {
  const style = document.createElement("style");
  style.textContent = `
    .pn { display: grid; grid-template-columns: 220px minmax(0, 1fr); height: 100%; font-size: 12px; }
    .pn-list { overflow-y: auto; border-right: 1px solid var(--line); background: var(--panel); }
    .pn-list button { display: flex; width: 100%; gap: 8px; padding: 8px 10px; border: 0; border-bottom: 1px solid var(--line);
      background: transparent; color: inherit; font: inherit; text-align: left; cursor: pointer; }
    .pn-list button[aria-current="true"] { background: var(--paper); box-shadow: inset 3px 0 0 var(--lime); }
    .pn-list small { margin-left: auto; color: var(--muted); }
    .pn-main { display: grid; grid-template-rows: auto minmax(0, 1fr) auto; min-height: 0; }
    .pn-main header { padding: 10px 12px; border-bottom: 1px solid var(--line); font-weight: 700; }
    .pn-main textarea { margin: 0; padding: 12px; border: 0; resize: none; background: var(--paper); color: inherit; font: 13px/1.5 inherit; }
    .pn-main img { max-height: 160px; max-width: 100%; justify-self: start; margin: 8px 12px; border: 1px solid var(--line); }
    .pn-empty { padding: 24px; color: var(--muted); }`;
  ctx.root.append(style);

  const view = document.createElement("div");
  view.className = "pn";
  ctx.root.append(view);
  let current = 1;
  const key = () => `notes:${ctx.chapter.id()}`;
  const notes = () => ctx.storage.get(key(), {});

  function render() {
    if (ctx.scope === "settings" || !ctx.can("chapter:read")) {
      view.innerHTML = '<div class="pn-empty">Page notes needs “Read the chapter pages”. In Settings → Plugins, set it to '
        + '“All pages” and tick that permission.</div>';
      return;
    }
    const pages = ctx.chapter.pages();
    if (!ctx.chapter.id() || !pages.length) {
      view.innerHTML = '<div class="pn-empty">Clean a chapter first, then write notes for its pages here.</div>';
      return;
    }
    const all = notes();
    view.innerHTML = `
      <div class="pn-list">${pages.map((page, i) => `<button type="button" data-n="${i + 1}" aria-current="${i + 1 === current}">
        ${String(i + 1).padStart(2, "0")} · ${page.file.replace(/</g, "&lt;")}<small>${all[i + 1] ? "●" : ""}</small></button>`).join("")}</div>
      <div class="pn-main">
        <header>Page ${current}</header>
        <textarea placeholder="Notes for this page (glossary, names, things to fix…)"></textarea>
        <img alt="" loading="lazy">
      </div>`;
    const area = view.querySelector("textarea");
    area.value = all[current] || "";
    area.addEventListener("input", () => {
      const saved = notes();
      if (area.value.trim()) saved[current] = area.value; else delete saved[current];
      ctx.storage.set(key(), saved);
      ctx.ui.status(`${Object.keys(saved).length} notes`);
    });
    view.querySelector("img").src = ctx.chapter.pageUrl(current, { original: true });
  }

  view.addEventListener("click", event => {
    const button = event.target.closest("[data-n]");
    if (!button) return;
    current = Number(button.dataset.n);
    render();
  });

  return {
    show() { render(); ctx.ui.status(`${Object.keys(notes()).length} notes`); },
    hide() { view.querySelector("img")?.removeAttribute("src"); },   // free the preview image
    chapterChanged() { current = 1; render(); },
    dispose() { view.remove(); style.remove(); },
  };
}
