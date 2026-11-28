/* Interface language. The UI is written in English in the code; this layer shows it in Brazilian Portuguese
 * (default) by translating the visible text, tooltips and dialogs from a dictionary (i18n-pt.js).
 *   startI18n()   once, at startup (index.html)
 *   t("Save")     translate one string (for confirm()/alert() and code that builds messages)
 * English stays available: Settings → Language. The choice is kept in localStorage "toonix-settings".uiLanguage.
 * User content is never touched: textarea/input values, contenteditable and anything inside [data-no-i18n]. */
import { PT, PT_PATTERNS } from "./i18n-pt.js";

const ATTRS = ["title", "placeholder", "aria-label", "alt"];
const SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "CODE", "PRE", "NOSCRIPT", "svg"]);
let active = false;

export function uiLanguage() {
  try { return JSON.parse(localStorage.getItem("toonix-settings") || "{}").uiLanguage || "pt-BR"; } catch { return "pt-BR"; }
}

// Message with values inside: the values are translated too (a provider note inside "Billed per token. …").
function pattern(core) {
  for (const [re, rep] of PT_PATTERNS) {
    const m = core.match(re);
    if (m) return rep.replace(/\$(\$|\d+)/g, (_, g) => (g === "$" ? "$" : t(m[+g] ?? "")));
  }
  return undefined;
}

export function t(text) {
  if (!active || typeof text !== "string") return text;
  const core = text.trim();
  if (!core) return text;
  // HTML text often wraps mid-sentence; the dictionary keys use single spaces.
  let out = PT[core] ?? PT[core.replace(/\s+/g, " ")];
  if (out === undefined) out = pattern(core) ?? pattern(core.replace(/\s+/g, " "));
  if (out === undefined) {
    // Tooltips get a shortcut appended in code, e.g. "Paint areas (B)": translate the part before it.
    const m = core.match(/^([\s\S]+?)(\s*\([^()]{1,16}\))$/);
    const head = m && t(m[1]);
    if (head && head !== m[1]) out = head + m[2];
  }
  if (out === undefined || out === core) return text;
  const start = text.indexOf(core);
  return text.slice(0, start) + out + text.slice(start + core.length);
}

const skipped = node => {
  for (let el = node.nodeType === 1 ? node : node.parentElement; el; el = el.parentElement) {
    if (SKIP.has(el.nodeName) || el.isContentEditable || el.hasAttribute("data-no-i18n")) return true;
  }
  return false;
};

function translateText(node) {
  const next = t(node.nodeValue);
  if (next !== node.nodeValue) node.nodeValue = next;
}

function translateAttrs(el) {
  for (const name of ATTRS) {
    const value = el.getAttribute(name);
    if (value) { const next = t(value); if (next !== value) el.setAttribute(name, next); }
  }
  if (el.nodeName === "INPUT" && (el.type === "button" || el.type === "submit") && el.value) el.value = t(el.value);
}

function translateTree(root) {
  if (root.nodeType === 3) { if (!skipped(root)) translateText(root); return; }
  if (root.nodeType !== 1 || skipped(root)) return;
  translateAttrs(root);
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
    acceptNode: n => (n.nodeType === 1 && (SKIP.has(n.nodeName) || n.isContentEditable || n.hasAttribute("data-no-i18n"))
      ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
  });
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (n.nodeType === 3) translateText(n); else translateAttrs(n);
  }
}

export function startI18n(lang = uiLanguage()) {
  document.documentElement.lang = lang === "en" ? "en" : "pt-BR";
  if (lang === "en" || active) return;
  active = true;
  document.title = t(document.title);
  translateTree(document.body);
  new MutationObserver(records => {
    for (const r of records) {
      if (r.type === "childList") r.addedNodes.forEach(translateTree);
      else if (r.type === "characterData") { if (!skipped(r.target)) translateText(r.target); }
      else if (!skipped(r.target)) translateAttrs(r.target);
    }
  }).observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  for (const name of ["alert", "confirm", "prompt"]) {
    const original = window[name].bind(window);
    window[name] = (message, ...rest) => original(t(String(message ?? "")), ...rest);
  }
}
