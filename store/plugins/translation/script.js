/* Translation scripts (.txt). Compatible with the Manga Cleaner / Manga Translate Studio format:
 *
 *   ### SERIES TITLE: My Series
 *   <translation>
 *   Image 1 [001.jpg]
 *   - First balloon
 *   - Second balloon//with a manual line break
 *   -                      (empty = leave this balloon without text)
 *   </translation>
 *
 * Also accepted: "Page 3", "Página 3", "Imagem 3", lines without "-", files without <translation>.
 * Only this module knows the format; the typesetter works with {page, file, lines[]} objects. */

const HEADER = /^\s*(?:image|img|page|p[aá]g(?:ina)?|imagem|pg)\.?\s*(\d+)\s*(?:\[([^\]]*)\])?\s*:?\s*$/i;
const FILE_ONLY = /^\s*\[([^\]]+\.(?:png|jpe?g|webp|bmp))\]\s*$/i;

/** Parse a script. Returns [{page: number|null, file: string|null, lines: (string|null)[]}]. */
export function parseScript(text) {
  let body = String(text || "").normalize("NFC").replace(/^\uFEFF/, "").replace(/\r\n?/g, "\n");
  const start = body.search(/<translation>/i);
  if (start >= 0) {
    const end = body.search(/<\/translation>/i);
    body = body.slice(start + "<translation>".length, end > start ? end : undefined);
  }
  const pages = [];
  let current = null;
  for (const raw of body.split("\n")) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const header = line.match(HEADER);
    const fileOnly = !header && line.match(FILE_ONLY);
    if (header || fileOnly) {
      current = {
        page: header ? Number(header[1]) : null,
        file: (header ? header[2] : fileOnly[1])?.trim() || null,
        lines: [],
      };
      pages.push(current);
      continue;
    }
    if (!current) { current = { page: pages.length + 1, file: null, lines: [] }; pages.push(current); }
    const entry = line.startsWith("-") ? line.slice(1).trim() : line;
    current.lines.push(entry ? entry.replace(/\s*\/\/\s*/g, "\n") : null);
  }
  return pages.filter(page => page.lines.length);
}

const stem = name => String(name || "").normalize("NFC").split(/[\\/]/).pop().replace(/\.[^.]+$/, "").toLowerCase();

/** Map script pages onto chapter pages (by [file name] first, then by number). Returns Map(pageNumber -> lines). */
export function matchScript(scriptPages, chapterFiles) {
  const byStem = new Map(chapterFiles.map((file, index) => [stem(file), index + 1]));
  const result = new Map();
  for (const entry of scriptPages) {
    let number = entry.file ? byStem.get(stem(entry.file)) : undefined;
    if (number === undefined && entry.page && entry.page >= 1 && entry.page <= chapterFiles.length) number = entry.page;
    if (number === undefined) continue;
    result.set(number, [...(result.get(number) || []), ...entry.lines]);
  }
  return result;
}

/** Empty script for translators: one "-" per detected balloon, in reading order. */
export function buildTemplate(chapterFiles, balloonCounts, { title = "", chapter = "" } = {}) {
  const out = [`### SERIES TITLE: ${title}`, `### CHAPTER: ${chapter}`, "",
    "# One \"-\" per balloon, in reading order. Leave \"-\" empty to skip a balloon. Use // for a line break.",
    "", "<translation>", ""];
  chapterFiles.forEach((file, index) => {
    out.push(`Image ${index + 1} [${String(file).split(/[\\/]/).pop()}]`);
    const count = Math.max(1, balloonCounts[index] || 0);
    for (let i = 0; i < count; i++) out.push("- ");
    out.push("");
  });
  out.push("</translation>", "");
  return out.join("\r\n");
}
