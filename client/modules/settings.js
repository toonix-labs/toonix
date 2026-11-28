/* Browser-side settings (localStorage "toonix-settings"). Server-side ones live in /api/settings.
 *   const settings = createSettingsStore();
 *   settings.get(key); settings.set(key, value); settings.onChange((key, value) => ...);
 * Defaults favour minimal background work: optional extras stay OFF until the user turns them on. */

const KEY = "toonix-settings";

export const CLIENT_SETTINGS = {
  uiLanguage: {
    default: "pt-BR",
    label: "Interface language",
    help: "Language of menus, buttons and messages. The page reloads to apply it.",
    choices: { "pt-BR": "Português (Brasil)", en: "English" },
  },
  // Settings -> Appearance; the five palettes are in theme.css, the names in accent.js. Applied by accent.js.
  accentColor: { default: "purple", label: "Theme colour" },
  cleanerOriginalsWithPlugins: {
    default: true,
    label: "Cleaner loads only original pages on the Plugins screen",
    help: "On the Plugins screen the cleaner downloads only the ORIGINAL pages, and entering the Cleaner starts on the "
      + "originals. Side by side always shows original and cleaned, with the repair tools. Off: the cleaner loads the cleaned pages again.",
  },
  hideControlsOnOutsideClick: {
    default: true,
    label: "Hide the page controls when clicking beside the page",
    help: "A click on the empty area next to the page fades out the toolbar, tool palette and progress card floating "
      + "over the pages. Click beside the page again (or Esc) to bring them back.",
  },
  chapterView: {
    default: "separate",
    label: "Chapter view",
    help: "How a chapter opens in the review: one page at a time, or all pages in one continuous scroll (Read chapter). "
      + "You can still switch with the button; masks, translations and edits are kept either way.",
    choices: { separate: "Separate images", continuous: "Continuous" },
  },
  pageNavigation: {
    default: "arrows",
    label: "Page navigation",
    help: "Arrows: Previous and Next (and the ← → keys) move between the pages of the chapter. Click: also a click on the "
      + "left third of the page or of the free area around it goes back, on the right third goes on; only while no tool "
      + "is active (a tool always keeps its clicks; controls and dragging never change page).",
    choices: { arrows: "Arrows", click: "Arrows + click on the image" },
  },
  cleanerLayout: {
    default: "classic",
    label: "Cleaner interface",
    help: "Classic: cleaning options on the left, tools on the right. Text editor style: the page in the middle and one "
      + "panel on the right with tabs (AI cleaning, Tools), like the Translation editor. Same tools, settings and work in both.",
    choices: { classic: "Classic", dock: "Text editor style" },
  },
  cleanStrategy: {
    default: "joined",
    label: "Chapter cleaning",
    help: "Joined: neighbouring pages of the same width are detected and cleaned as one strip, so balloons and "
      + "text cut by the division between two images are seen whole; each page is then saved back as its own file, "
      + "same size and order. One page at a time: every image alone, only its own borders. Applies to the next chapter you clean.",
    choices: { joined: "Joined pages (default)", single: "One page at a time" },
  },
  autosave: {
    default: true,
    label: "Autosave projects",
    help: "Saves the open project in the background (pages, text and position), without interrupting your work. "
      + "Every save is kept as a version you can restore from the project gallery.",
  },
  autosaveInterval: {
    default: "60",
    label: "Autosave every",
    help: "How often the open project is saved. Nothing is written when nothing changed.",
    choices: { 30: "30 seconds", 60: "1 minute", 120: "2 minutes", 300: "5 minutes", 600: "10 minutes" },
  },
  translateEngine: {
    default: "argos",
    label: "Translation engine",
    help: "Offline engines run on this computer (CPU only, no GPU needed, free) and translate English → Português (Brasil). "
      + "Their model is downloaded once, after you confirm the size. Online (Google) handles any language but needs internet.",
    choices: {
      argos: "Argos Translate · offline (recommended)", "opus-light": "OPUS-MT light · offline",
      "opus-big": "OPUS-MT big · offline (slower)", online: "Online · Google Translate",
      api: "Your API key · default provider (Settings → AI providers)",
    },
  },
  translateContext: {
    default: true,
    label: "Use context between nearby balloons",
    help: "Short lines like “It's broken.” are translated together with the line before, so gender and pronouns match "
      + "(“Está quebrada”). Used by the OPUS-MT engines; Argos translates line by line (it scored better that way).",
  },
  typesetFont: {
    default: "Comic Neue",
    label: "Main font (translated text)",
    help: "Font used for new translated text boxes. You can still change the font of any single balloon "
      + "in the Regions/Editor panel; that does not change the others. Imported fonts also appear here after you add them.",
    choices: {
      "Comic Neue": "Comic Neue (dialogue)", "Patrick Hand": "Patrick Hand (handwritten)", "Kalam": "Kalam (thoughts)",
      "Gochi Hand": "Gochi Hand (whispers)", "Bangers": "Bangers (shouts)", "Luckiest Guy": "Luckiest Guy (titles)",
      "Bubblegum Sans": "Bubblegum Sans", "Permanent Marker": "Permanent Marker",
    },
  },
  typesetBold: { default: true, label: "Bold by default", help: "New translated text boxes start bold." },
  typesetItalic: { default: false, label: "Italic by default", help: "New translated text boxes start italic." },
  typesetAlign: {
    default: "center", label: "Text alignment", help: "Default alignment of new translated text.",
    choices: { center: "Center", left: "Left", right: "Right" },
  },
  autoTranslate: {
    default: true,
    label: "Translate automatically after OCR",
    help: "The text read from each balloon is translated right away and placed on the page. Off: OCR only; press "
      + "Translate when you are ready.",
  },
  translateSource: {
    default: "auto",
    label: "Source language",
    help: "Language of the original text. Automatic detects it per page. Korean, Japanese and Chinese are read with "
      + "the advanced OCR for that language (downloaded once, Settings → Translation).",
    choices: {
      auto: "Detect automatically", en: "English", ja: "Japanese", ko: "Korean", "zh-CN": "Chinese (simplified)",
      "zh-TW": "Chinese (traditional)", es: "Spanish", fr: "French", id: "Indonesian", ru: "Russian", th: "Thai", vi: "Vietnamese",
    },
  },
  translateTarget: {
    default: "pt-BR",
    label: "Translate to",
    help: "Language of the translated text placed in the balloons.",
    choices: {
      "pt-BR": "Português (Brasil)", en: "English", es: "Español", fr: "Français", de: "Deutsch", it: "Italiano",
      id: "Bahasa Indonesia", ru: "Русский", ja: "日本語", ko: "한국어", "zh-CN": "中文",
    },
  },
  interfaceMode: {
    default: "auto",
    label: "Interface mode",
    help: "Automatic: import a chapter, press Process chapter and review only the pages that need you; technical "
      + "cleaning options are hidden (their current values still apply). Advanced: every option and tuning control.",
    choices: { auto: "Automatic · recommended", advanced: "Advanced · every option" },
  },
  statusPolling: {
    default: false,
    label: "Live memory indicator",
    help: "Asks the server every 20 s how much RAM the AI uses (footer). Off: updated only after a job and when you open Settings.",
  },
  balloonPrefetch: {
    default: false,
    label: "Pre-detect balloons of every page (Translation)",
    help: "While the Translation plugin is open, detects the balloons of all pages in the background so Auto-place is "
      + "instant. Off: balloons are detected only when a page needs them.",
  },
};

export function createSettingsStore() {
  let values = {};
  try { values = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch { values = {}; }
  const listeners = [];
  const get = key => (key in values ? values[key] : CLIENT_SETTINGS[key]?.default);
  function set(key, value) {
    if (get(key) === value) return;
    values[key] = value;
    try { localStorage.setItem(KEY, JSON.stringify(values)); } catch { /* storage blocked */ }
    listeners.forEach(fn => fn(key, value));
  }
  return { get, set, onChange: fn => listeners.push(fn) };
}
