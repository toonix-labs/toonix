/* G4: one description of every tool, button and shortcut of the app, for the tooltips (G2) and the Dictionary (G3).
 * Data only: nothing here changes what a key or a button does. tests/test_g4_registry.mjs checks it against the real
 * handlers (index.html, reader-tools.js, workspace.js, project-session.js), so a key changed there fails the test.
 * Plugins declare their own tools in plugin.json ("tools", same shape, validated by toonix/api/plugins.py).
 *
 *   entry = { id, name, uses: [{ where, category, key?, text? }], target?, icon? }
 *   - one entry per tool: the same key in two editors is ONE entry with two uses (Hand: page H, chapter H)
 *   - name/text: the strings the interface shows today (English; PT through i18n-pt.js)
 *   - target: the element (CSS selector) the tooltip of G2 attaches to; icon: the <path d> list of the tool button */

export const CATEGORIES = [
  { id: "page", name: "Retouch on the page" },
  { id: "chapter", name: "Retouch on the chapter" },
  { id: "ai-cleanup", name: "AI cleanup" },
  { id: "navigation", name: "Chapter and navigation" },
  { id: "regions", name: "Translation and regions" },
  { id: "text", name: "Text and balloons" },
];

// where: page = single-page editor · chapter = chapter tools palette · cleaner = Cleaner panels · review = chapter
// review · app = anywhere · translation = Translation plugin
export const PLACES = ["page", "chapter", "cleaner", "review", "app", "translation"];

const page = (key, text) => ({ where: "page", category: "page", key, text });
const chapter = (key, text) => ({ where: "chapter", category: "chapter", key, text });
const cleaner = text => ({ where: "cleaner", category: "ai-cleanup", text });
const nav = (where, key, text) => ({ where, category: "navigation", key, text });

export const TOOLS = [
  // ---- page tools (rail) and chapter tools (floating palette) ----
  { id: "hand", name: "Hand", target: '[data-tool="hand"]',
    icon: ["M8 12V6a1.5 1.5 0 0 1 3 0v5-7a1.5 1.5 0 0 1 3 0v7-5a1.5 1.5 0 0 1 3 0v6-3a1.5 1.5 0 0 1 3 0v6c0 4-2.5 7-6.5 7h-1c-2 0-3.2-.7-4.4-2L4 15.5A1.8 1.8 0 0 1 6.6 13L8 14.3"],
    uses: [page("H", "Hand: drag to pan. Click again to turn off and scroll freely (H)"),
      chapter("H", "Drag the pages to scroll (also works with no tool, or with the middle mouse button).")] },
  { id: "brush", name: "Brush", target: '[data-tool="brush"]', icon: ["m14 6 4 4M4 20c3.2 0 4.8-.8 5.7-3.1L20 6.6 17.4 4 7.1 14.3C4.8 15.2 4 16.8 4 20Z", "M3 21h6"], uses: [page("B", "Paint areas to remove (B)")] },
  { id: "eraser", name: "Eraser", target: '[data-tool="eraser"]', icon: ["m7 7 4-4a2 2 0 0 1 2.8 0l7.2 7.2a2 2 0 0 1 0 2.8l-5 5H9l-6-6a2 2 0 0 1 0-2.8L7 7Z", "m7 7 10 10", "M9 18h10"], uses: [page("E", "Erase areas from the manual mask (E)")] },
  { id: "repair", name: "Repair", target: '[data-tool="repair"]', icon: ["M3 12a9 9 0 1 0 3-6.7", "M3 4v5h5", "M12 8v4l3 2"],
    uses: [page("R", "Repair: paint over the cleaned page to bring back the original pixels (R)"),
      chapter("R", "Paint where the cleaner removed something by mistake. Each stroke is saved right away. Shift+click draws a straight line.")] },
  { id: "ai", name: "AI reconstruct", target: '[data-tool="ai"]', icon: ["m12 3 1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8Z", "m19 15 .9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9Z"],
    uses: [page("A", "AI reconstruct: paint over an object or watermark; the local AI removes it (A)"),
      chapter("A", "Paint over an object, watermark or leftover: the local AI removes it when you release. Shift+click draws a straight line.")] },
  { id: "lasso", name: "AI lasso", uses: [chapter("L", "Draw around an object (watermark, SFX): the local AI regenerates everything inside when you release.")] },
  { id: "paint", name: "Paint colour", uses: [chapter("D", "Fill leftovers on flat balloons with one colour, no AI (instant). Alt+click picks the colour from the page.")] },
  { id: "picker", name: "Eyedropper", target: '[data-tool="picker"]', icon: ["m14 6 4 4", "M17.5 3.5a2.1 2.1 0 0 1 3 3L9 18l-4 1 1-4Z", "M3 21h4"],
    uses: [page("I", "Eyedropper: click to copy a colour (I)"), chapter("I", "Click a pixel to copy its colour (#hex) to the clipboard.")] },
  { id: "mask", name: "Show manual mask overlay", target: "#maskSwitch", uses: [page("M")] },
  { id: "undo", name: "Undo", target: "#undoButton", uses: [page("Ctrl+Z", "Undo last brush stroke (Ctrl+Z)"), chapter("Ctrl+Z")] },
  { id: "redo", name: "Redo", target: "#redoButton", uses: [page("Ctrl+Y / Ctrl+Shift+Z", "Redo (Ctrl+Y)"), chapter("Ctrl+Y / Ctrl+Shift+Z")] },
  { id: "tool-off", name: "Turn off the tool", uses: [page("Esc"), chapter("Esc")] },
  // ---- AI cleanup (Cleaner panels) ----
  { id: "auto-detect", name: "Find text automatically", target: "#autoDetectSwitch", uses: [cleaner()] },
  { id: "free-text", name: "Remove sound effects and captions", target: "#freeTextSwitch", uses: [cleaner()] },
  { id: "scan-only", name: "Scan only, clean later", target: "#scanOnlySwitch", uses: [cleaner()] },
  { id: "advanced", name: "Detection tuning", target: "#advancedToggle", uses: [cleaner()] },
  { id: "clean-page", name: "Clean this page", target: "#cleanButton", uses: [cleaner()] },
  { id: "chapter-folder", name: "Choose chapter folder · any number of pages", target: "#chapterButton", uses: [cleaner()] },
  { id: "process-chapter", name: "Process chapter", uses: [cleaner("AutoPilot: translate, clean, place and letter every page on this computer, then show only the pages that need you")] },
  { id: "resume", name: "Resume", target: "#resumeBatchButton", uses: [cleaner()] },
  { id: "retry-failed", name: "Retry failed pages", target: "#retryFailedButton", uses: [cleaner()] },
  { id: "cancel-chapter", name: "Cancel chapter", target: "#cancelBatchButton", uses: [cleaner()] },
  { id: "discard", name: "Discard", target: "#discardBatchButton", uses: [cleaner()] },
  { id: "clean-again", name: "Clean page again", target: "#batchCleanAgain",
    uses: [{ where: "review", category: "ai-cleanup", text: "Run the automatic cleaning of this page again from its original, with the current settings (undoable, repeatable)" }] },
  { id: "free-ram", name: "Free RAM", target: "#freeMemoryButton", uses: [cleaner("Free the AI models from RAM now (they reload automatically)")] },
  // ---- chapter and navigation ----
  { id: "page-step", name: "Previous page", target: "#batchPreviousPage", uses: [nav("review", "←"), nav("page", "←")] },
  { id: "page-step-next", name: "Next page", target: "#batchNextPage", uses: [nav("review", "→"), nav("page", "→")] },
  { id: "show-original", name: "Show original", target: "#batchPreviewMode", uses: [nav("review")] },
  { id: "compare", name: "Side by side", target: "#batchSideBySide", uses: [nav("review")] },
  { id: "read-chapter", name: "Read chapter", target: "#batchReadingMode", uses: [nav("review")] },
  { id: "exit-reading", name: "Exit Read chapter", uses: [nav("review", "Esc")] },
  { id: "repair-page", name: "Repair this page", target: "#batchRepairPage", uses: [nav("review")] },
  { id: "delete-page", name: "Delete page", target: "#batchDeletePage", uses: [nav("review", undefined, "Delete this image from the project for good (asks first)")] },
  { id: "back-to-review", name: "Back to chapter review", target: "#backToChapterButton", uses: [nav("page")] },
  { id: "save-repair", name: "Save repair to chapter", target: "#saveRepairButton", uses: [nav("page")] },
  { id: "fit", name: "Fit", target: "#fitButton", uses: [nav("page", undefined, "Fit page width")] },
  { id: "zoom", name: "Zoom", uses: [nav("page", "Ctrl+wheel"), nav("review", "Ctrl+wheel")] },
  { id: "zoom-in", name: "Zoom in", target: "#zoomIn", uses: [nav("page")] },
  { id: "zoom-out", name: "Zoom out", target: "#zoomOut", uses: [nav("page")] },
  { id: "screen-cleaner", name: "Cleaner", target: '[data-ws="main"]', uses: [nav("app", "Alt+1")] },
  { id: "screen-plugins", name: "Plugins", target: '[data-ws="plugins"]', uses: [nav("app", "Alt+2")] },
  { id: "screen-split", name: "Side by side", target: '[data-ws="split"]', uses: [nav("app", "Alt+3")] },
  { id: "hide-panels", name: "Hide AI cleanup and Current page", target: "#splitPanelsToggle", uses: [nav("cleaner")] },
  { id: "save-project", name: "Save project", uses: [nav("app", "Ctrl+S")] },
  { id: "diagnostics", name: "Diagnostic report", uses: [nav("app", "Ctrl+Shift+L")] },
  { id: "download-zip", name: "Download chapter ZIP after review", target: "#downloadChapterButton", uses: [nav("review")] },
  { id: "export-strips", name: "Export as long strips", uses: [nav("review")] },
  { id: "projects", name: "Projects", target: "#projectsButton", uses: [nav("app", undefined, "Projects: your saved projects (gallery)")] },
  { id: "tasks", name: "Tasks", target: "#tasksButton", uses: [nav("app")] },
  { id: "store", name: "Store", target: "#storeButton", uses: [nav("app", undefined, "Plugin store (official plugins)")] },
  { id: "layout", name: "Layout", target: "#layoutButton", uses: [nav("app", undefined, "Layout: interface size and panel widths")] },
  { id: "theme", name: "Switch light / dark mode", target: "#themeToggle", uses: [nav("app")] },
  { id: "open-page", name: "Open page", target: "#openFileTop", uses: [nav("app", undefined, "Choose a webtoon page")] },
  { id: "export", name: "Export", target: "#downloadTop", uses: [nav("app", undefined, "Download the cleaned page")] },
  { id: "settings", name: "Settings", target: "#settingsButton", uses: [nav("app")] },
];

/** The app's tools plus those a plugin declares (manifest.tools, already validated by the server). */
export function allTools(plugins = []) {
  return [...TOOLS, ...plugins.flatMap(p => (p.tools || []).map(t => ({ ...t, id: `${p.id}:${t.id}`, plugin: p.id })))];
}
