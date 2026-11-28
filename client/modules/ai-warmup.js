/* Keeps the local AI (LaMa) ready while an AI tool is selected.
 *
 * Why: after the idle release (Settings → "Free the AI models when idle") LaMa needs ~20–30 s to
 * load again. Loading it AFTER the stroke made AI reconstruct look stuck after the first use.
 * Now: picking an AI tool starts the load in the background and renews a keep-alive lease every
 * 4 min while the tool stays selected and the cleaner is on screen; deselecting stops renewing, so
 * the normal idle release applies again. No polling unless a load is in progress.
 *
 *   const warmup = createAiWarmup({ api, isActive, toast });
 *   warmup.setTool(source, tool)   // source: "editor" | "reader"; tool name or null
 *   warmup.loading                 // true while the model loads */

import { t } from "./i18n.js";

const AI_TOOLS = new Set(["ai", "lasso"]);
const KEEP_S = 300;
const RENEW_MS = 240_000;

// CSS text is not reached by the page translation (i18n.js): translated here, quotes escaped for CSS.
const CSS = () => `
html[data-ai-loading] figure[data-page].rt-busy::after { content: ${JSON.stringify(t("Loading the local AI model (20–30 s after idle)…"))}; }
`;

export function createAiWarmup({ api, isActive = () => true, toast = () => {} }) {
  const style = document.createElement("style");
  style.textContent = CSS();
  document.head.append(style);
  const selected = new Map();       // source -> tool
  let renewTimer = 0;
  let pollTimer = 0;
  let loading = false;

  const wanted = () => isActive() && document.visibilityState === "visible"
    && [...selected.values()].some(tool => AI_TOOLS.has(tool));

  function setLoading(on) {
    loading = on;
    document.documentElement.toggleAttribute("data-ai-loading", on);
  }

  async function warm({ announce = false } = {}) {
    if (!wanted()) return;
    try {
      const state = await api.warmModels(KEEP_S);
      if (state.loading && !loading) {
        setLoading(true);
        if (announce) toast("Loading the local AI model (about 20–30 s after it was idle)… you can paint meanwhile.");
        poll();
      }
    } catch { /* the stroke itself reports real errors */ }
  }

  function poll() {
    clearTimeout(pollTimer);
    pollTimer = setTimeout(async () => {
      try {
        const status = await api.status();
        if (status.models_loading) { poll(); return; }
        setLoading(false);
        if (wanted()) toast("Local AI ready.");
      } catch { setLoading(false); }
    }, 1500);
  }

  function sync({ announce = false } = {}) {
    clearInterval(renewTimer);
    renewTimer = 0;
    if (!wanted()) return;
    warm({ announce });
    renewTimer = setInterval(() => warm(), RENEW_MS);
  }

  document.addEventListener("visibilitychange", () => sync());

  return {
    setTool(source, tool) {
      const before = wanted();
      selected.set(source, tool);
      if (wanted() !== before || wanted()) sync({ announce: true });
    },
    /** Call when the cleaner becomes visible/hidden (workspace switch). */
    refresh: () => sync(),
    get loading() { return loading; },
  };
}
