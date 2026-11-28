/* Page size slider (shared by the Cleaner review and the Translation screen).
 *
 *   createSizeSlider({ host, key, label, min, max, step, value, unit, onChange })
 *
 * Renders a compact labelled range input with a numeric readout and a reset button, remembers the
 * value in localStorage under `key`, and calls onChange(value) on input and once at start. */

const CSS = `
.size-slider { display: inline-flex; align-items: center; gap: 8px; min-width: 0; font-size: var(--font-size-meta); font-weight: 650; color: inherit; }
.size-slider label { white-space: nowrap; opacity: .75; }
.size-slider input[type=range] { width: 120px; accent-color: var(--color-accent-strong); }
.size-slider output { min-width: 40px; text-align: right; font: 600 var(--font-size-meta)/1 var(--font-mono); }
.size-slider button { min-height: 22px; padding: 0 6px; border: 1px solid currentColor; border-radius: 3px; background: transparent;
  color: inherit; font: inherit; opacity: .7; cursor: pointer; }
.size-slider button:hover { opacity: 1; }
`;
let styled = false;

export function createSizeSlider({ host, key, label = "Page size", min = 40, max = 200, step = 5, value = 100,
                                   unit = "%", title = "", onChange = () => {} }) {
  if (!styled) {
    const style = document.createElement("style");
    style.textContent = CSS;
    document.head.append(style);
    styled = true;
  }
  const id = `size-${key.replace(/[^a-z0-9]+/gi, "-")}`;
  const wrap = document.createElement("div");
  wrap.className = "size-slider";
  if (title) wrap.title = title;
  wrap.innerHTML = `<label for="${id}">${label}</label>
    <input id="${id}" type="range" min="${min}" max="${max}" step="${step}" aria-label="${label}">
    <output for="${id}"></output>
    <button type="button" title="Reset to ${value}${unit}">Reset</button>`;
  host.append(wrap);
  const input = wrap.querySelector("input");
  const output = wrap.querySelector("output");
  const clamp = v => Math.min(max, Math.max(min, Number(v) || value));

  function set(v, { save = true, notify = true } = {}) {
    const next = clamp(v);
    input.value = String(next);
    output.textContent = `${next}${unit}`;
    if (save) { try { localStorage.setItem(key, String(next)); } catch { /* storage blocked */ } }
    if (notify) onChange(next);
    return next;
  }

  input.addEventListener("input", () => set(input.value));
  wrap.querySelector("button").addEventListener("click", () => set(value));
  let saved = value;
  try { saved = localStorage.getItem(key) ?? value; } catch { /* storage blocked */ }
  set(saved, { save: false });

  return {
    element: wrap,
    input,
    set: (v, opts) => set(v, opts),
    get value() { return Number(input.value); },
    setDisabled(disabled) { input.disabled = disabled; wrap.querySelector("button").disabled = disabled; },
  };
}
