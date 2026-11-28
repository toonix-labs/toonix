/* Workspace manager: which screen is visible and which AI service may run.
 *
 *   view        | cleaning AI | translation AI | layout
 *   ------------+-------------+----------------+-----------------------------------------
 *   "main"      | running     | stopped        | cleaner only
 *   "plugins"   | PAUSED      | running        | plugins only
 *   "split"     | running     | running        | cleaner 50% | translation 50%
 *   "store"     | running     | stopped        | official plugin store (full screen)
 *   "settings"  | running     | stopped        | settings (full screen)
 *   "home"      | running     | stopped        | projects gallery (start screen)
 *   "tasks"     | running     | stopped        | background tasks (full screen)
 *
 * Services are plain objects { name, activeIn: [...views], start(), stop() } registered by the app.
 * The manager is the single owner of the lifecycle: it diffs the old/new view and calls stop() on
 * services leaving their views BEFORE start() on services entering theirs, so a switch never has
 * both "stopping" and "starting" work of the same service in flight. Transitions are serialised.
 * Exception: `uiOnly: true` services (screens with no AI work) start FIRST, so Settings opens at once even
 * while a plugin is still saving its text on stop().
 * No DOM knowledge besides toggling `ws-<view>` on the root element and an optional switcher. */

export const VIEWS = ["main", "plugins", "split", "store", "settings", "home", "tasks"];
const DEFAULT_LABELS = { main: "Cleaner", plugins: "Plugins", split: "Side by side", store: "Store", settings: "Settings", home: "Projects", tasks: "Tasks" };
const SWITCHER_VIEWS = ["main", "plugins", "split"];   // store/settings have their own top-bar buttons
const LEGACY = { translation: "plugins" };   // saved views from older versions
const KEY = "toonix-workspace";

export function createWorkspace({ root, switcherHost = null, initial = null, labels = DEFAULT_LABELS,
                                  onChange = () => {}, onError = () => {}, beforeViewChange = null }) {
  const LABELS = { ...DEFAULT_LABELS, ...labels };
  const services = [];
  const running = new Set();
  const settled = new Set();     // services whose initial state was applied at least once
  let view = null;
  let queue = Promise.resolve();

  // ---- switcher (segmented control) ----------------------------------------------------------
  let switcher = null;
  if (switcherHost) {
    switcher = document.createElement("div");
    switcher.className = "ws-switcher";
    switcher.setAttribute("role", "tablist");
    switcher.setAttribute("aria-label", "Workspace");
    switcher.innerHTML = SWITCHER_VIEWS.map((id, index) =>
      `<button type="button" role="tab" data-ws="${id}" aria-selected="false" title="${LABELS[id]} (Alt+${index + 1})">${LABELS[id]}</button>`).join("");
    switcherHost.append(switcher);
    switcher.addEventListener("click", event => {
      const button = event.target.closest("[data-ws]");
      if (button) setView(button.dataset.ws);
    });
  }
  window.addEventListener("keydown", event => {
    if (!event.altKey || event.ctrlKey || event.metaKey) return;
    const index = ["1", "2", "3"].indexOf(event.key);
    if (index < 0) return;
    event.preventDefault();
    setView(SWITCHER_VIEWS[index]);
  });

  // ---- lifecycle ------------------------------------------------------------------------------
  async function apply(next) {
    const previous = view;
    view = next;
    for (const id of VIEWS) root.classList.toggle(`ws-${id}`, id === next);
    switcher?.querySelectorAll("[data-ws]").forEach(button =>
      button.setAttribute("aria-selected", String(button.dataset.ws === next)));
    if (SWITCHER_VIEWS.includes(next)) { try { localStorage.setItem(KEY, next); } catch { /* storage blocked */ } }

    const shouldRun = service => service.activeIn.includes(next);
    // 0) UI-only screens (Settings, Store, Projects) open at once: they must not wait for a plugin to save and stop.
    for (const service of services) {
      if (service.uiOnly && !running.has(service) && shouldRun(service)) {
        running.add(service);
        try { await service.start(); } catch (error) { onError(error, `${service.name} could not start`); }
      }
    }
    // 1) stop what must not run in the new view (frees CPU/GPU before anything else starts).
    //    On the first view a service starts in the "stopped" state explicitly (e.g. after a reload
    //    straight into the Translation screen, the cleaning AI must be paused, not just "not started").
    for (const service of services) {
      const first = !settled.has(service);
      if ((running.has(service) || first) && !shouldRun(service)) {
        running.delete(service);
        try { await service.stop(); } catch (error) { onError(error, `${service.name} could not stop`); }
      }
      settled.add(service);
    }
    // 2) start what the new view needs
    for (const service of services) {
      if (!running.has(service) && shouldRun(service)) {
        running.add(service);
        try { await service.start(); } catch (error) { onError(error, `${service.name} could not start`); }
      }
    }
    onChange({ view: next, previous, running: [...running].map(service => service.name) });
  }

  function setView(next) {
    if (!VIEWS.includes(next)) return queue;
    queue = queue.then(async () => {
      if (next === view) return;
      if (view && beforeViewChange && !(await beforeViewChange(next, view))) return;
      return apply(next);
    });
    return queue;
  }

  function register(service) {
    services.push(service);
    if (view && service.activeIn.includes(view)) {      // registered after start-up: sync now
      queue = queue.then(async () => {
        running.add(service);
        try { await service.start(); } catch (error) { onError(error, `${service.name} could not start`); }
      });
    }
    return service;
  }

  let saved = null;
  try { saved = localStorage.getItem(KEY); } catch { /* storage blocked */ }
  saved = LEGACY[saved] || saved;
  // Store/Settings are visits: the app always reopens on a working screen.
  const first = VIEWS.includes(initial) ? initial : SWITCHER_VIEWS.includes(saved) ? saved : "main";

  return {
    register,
    setView,
    /** Apply the initial view once every service is registered. */
    start: () => { queue = queue.then(() => apply(first)); return queue; },
    get view() { return view; },
    isRunning: name => [...running].some(service => service.name === name),
  };
}
