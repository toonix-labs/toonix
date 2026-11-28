/* Stitched export: download the reviewed chapter joined into long vertical strips (webtoon
 * format). Idea from Manga Cleaner Studio's Stitcher. Independent module; the editor calls
 *   createStitchExport({ api, anchorButton, getBatchId, getName, exportBlob, toast, onError })
 * The button shows/hides together with `anchorButton` (the "Download chapter ZIP" button). */

const KEY = "toonix-stitch";
const DEFAULTS = { mode: "pages", value: 10, maxHeight: 0, format: "png" };

const CSS = `
.stitch-dialog { position: fixed; z-index: 70; inset: 0; display: grid; place-items: center; background: #0007; }
.stitch-dialog[hidden] { display: none; }
.stitch-card { width: min(92vw, 360px); padding: 16px; border: 1px solid #3a3e35; border-radius: 14px; background: #191b17;
  color: #e8eae3; box-shadow: 0 18px 50px #0009; font-size: 12px; }
.stitch-card h3 { margin: 0 0 4px; font-size: 14px; }
.stitch-card p { margin: 0 0 12px; color: #a2a69c; line-height: 1.45; }
.stitch-card label { display: block; margin: 10px 0 5px; color: #c0c4ba; font-weight: 650; }
.stitch-card select, .stitch-card input { width: 100%; box-sizing: border-box; min-height: 32px; padding: 0 8px; border: 1px solid #3a3e35;
  border-radius: 8px; background: #20231e; color: #eef0e8; font: inherit; }
.stitch-card .st-row { display: flex; gap: 8px; margin-top: 16px; }
.stitch-card button { flex: 1; min-height: 34px; border: 1px solid #3a3e35; border-radius: 8px; background: #20231e; color: #e3e6dc;
  cursor: pointer; font: inherit; font-weight: 700; }
.stitch-card button.primary { background: var(--color-accent); border-color: var(--color-accent); color: var(--color-accent-text); }
.stitch-card button:disabled { opacity: .5; cursor: wait; }
`;

const HINTS = {
  pages: "Pages per strip",
  files: "Number of strips for the whole chapter",
  height: "Pages are added until this height is reached",
};

function load() {
  try { return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { return { ...DEFAULTS }; }
}

export function createStitchExport({ api, anchorButton, getBatchId, getName = () => "chapter",
                                     exportBlob, toast = () => {}, onError = () => {} }) {
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.append(style);

  const button = document.createElement("button");
  button.type = "button";
  button.className = anchorButton.className.replace("primary", "").trim();
  button.textContent = "Export as long strips";
  button.title = "Join the cleaned pages into long vertical images (lossless PNG or JPG 100%)";
  button.hidden = anchorButton.hidden;
  anchorButton.after(button);
  new MutationObserver(() => { button.hidden = anchorButton.hidden; })
    .observe(anchorButton, { attributes: true, attributeFilter: ["hidden"] });

  const dialog = document.createElement("div");
  dialog.className = "stitch-dialog";
  dialog.hidden = true;
  dialog.innerHTML = `
    <div class="stitch-card" role="dialog" aria-label="Export as long strips">
      <h3>Export as long strips</h3>
      <p>Joins the reviewed pages top to bottom without quality loss. All your repairs and AI edits are included.</p>
      <label for="stMode">Group pages</label>
      <select id="stMode">
        <option value="pages">Fixed pages per strip</option>
        <option value="files">Split into N strips</option>
        <option value="height">By maximum height</option>
      </select>
      <label for="stValue" data-st="value-label">Pages per strip</label>
      <input id="stValue" type="number" min="1" max="10000" step="1">
      <label for="stHeight" data-st="height-label">Maximum strip height (px, 0 = no limit)</label>
      <input id="stHeight" type="number" min="0" max="200000" step="500">
      <label for="stFormat">Format</label>
      <select id="stFormat">
        <option value="png">PNG (lossless)</option>
        <option value="jpg">JPG 100% 4:4:4 (smaller)</option>
      </select>
      <div class="st-row"><button type="button" data-st="cancel">Cancel</button><button type="button" class="primary" data-st="go">Download strips</button></div>
    </div>`;
  document.body.append(dialog);
  const q = selector => dialog.querySelector(selector);

  function syncForm() {
    const mode = q("#stMode").value;
    q('[data-st="value-label"]').textContent = HINTS[mode];
    q("#stValue").hidden = q('[data-st="value-label"]').hidden = mode === "height";
    q('[data-st="height-label"]').textContent = mode === "height"
      ? "Maximum strip height (px)" : "Maximum strip height (px, 0 = no limit)";
    if (mode === "height" && Number(q("#stHeight").value) < 1000) q("#stHeight").value = "15000";
  }

  function open() {
    const prefs = load();
    q("#stMode").value = prefs.mode;
    q("#stValue").value = String(prefs.value);
    q("#stHeight").value = String(prefs.maxHeight);
    q("#stFormat").value = prefs.format;
    syncForm();
    dialog.hidden = false;
  }

  async function run() {
    const prefs = {
      mode: q("#stMode").value,
      value: Math.max(1, Number(q("#stValue").value) || 1),
      maxHeight: Math.max(0, Number(q("#stHeight").value) || 0),
      format: q("#stFormat").value,
    };
    try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch { /* storage blocked */ }
    const go = q('[data-st="go"]');
    go.disabled = true;
    go.textContent = "Joining pages…";
    try {
      const blob = await api.stitchedChapter(getBatchId(), prefs);
      const base = String(getName() || "chapter").replace(/\.zip$/i, "");
      exportBlob(blob, `${base}-strips.zip`);
      toast("Long strips ready. Each strip and a stitch.json with the page list are in the ZIP.");
      dialog.hidden = true;
    } catch (error) {
      onError(error, "Strip export failed");
    } finally {
      go.disabled = false;
      go.textContent = "Download strips";
    }
  }

  button.addEventListener("click", () => { if (getBatchId()) open(); });
  q("#stMode").addEventListener("change", syncForm);
  q('[data-st="cancel"]').addEventListener("click", () => { dialog.hidden = true; });
  q('[data-st="go"]').addEventListener("click", run);
  dialog.addEventListener("pointerdown", event => { if (event.target === dialog) dialog.hidden = true; });
  document.addEventListener("keydown", event => { if (event.key === "Escape") dialog.hidden = true; });
  return { open, button };
}
