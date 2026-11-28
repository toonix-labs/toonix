/* Text layout and drawing for typeset translations. The same function draws the on-screen preview
 * and the layer that is saved into the page, so what you see is exactly what gets exported.
 * Boxes and sizes are in page (image) pixels. */

import { loadFonts } from "./font-library.js";

export const DEFAULT_STYLE = Object.freeze({
  font: "Comic Neue", size: 34, autoFit: true, bold: true, italic: false, uppercase: false,
  color: "#111111", stroke: "#ffffff", strokeWidth: 0, align: "center", lineHeight: 1.15,
});

/** Register the bundled and imported fonts (see font-library.js). Kept for existing callers. */
export const loadBundledFonts = () => loadFonts();

export function fontString(style, size) {
  return `${style.italic ? "italic " : ""}${style.bold ? 700 : 400} ${Math.max(1, Math.round(size))}px "${style.font}", "Comic Neue", sans-serif`;
}

/** Make sure a (system or bundled) font is ready before measuring text with it. */
export function ensureFont(style) {
  return document.fonts.load(fontString(style, 20)).catch(() => []);
}

function breakWord(ctx, word, width) {
  const parts = [];
  let current = "";
  for (const char of word) {
    if (current && ctx.measureText(current + char).width > width) { parts.push(current); current = char; }
    else current += char;
  }
  if (current) parts.push(current);
  return parts;
}

/** Greedy word wrap; manual line breaks ("\n") are kept; words wider than the box are split. */
export function wrapText(ctx, text, width) {
  const lines = [];
  for (const paragraph of String(text).split("\n")) {
    const words = paragraph.split(/\s+/).filter(Boolean);
    if (!words.length) { lines.push(""); continue; }
    let line = "";
    for (const word of words) {
      const candidate = line ? `${line} ${word}` : word;
      if (ctx.measureText(candidate).width <= width) { line = candidate; continue; }
      if (line) lines.push(line);
      if (ctx.measureText(word).width <= width) line = word;
      else {
        const pieces = breakWord(ctx, word, width);
        lines.push(...pieces.slice(0, -1));
        line = pieces[pieces.length - 1] || "";
      }
    }
    lines.push(line);
  }
  return lines;
}

/** Font size and wrapped lines for a box. With autoFit, `style.size` is the largest size used. */
export function layoutText(ctx, box, style) {
  const text = style.uppercase ? String(box.text || "").toLocaleUpperCase() : String(box.text || "");
  const inset = style.strokeWidth || 0;
  const width = Math.max(4, box.w - inset * 2);
  const height = Math.max(4, box.h - inset * 2);
  const measure = size => {
    ctx.font = fontString(style, size);
    const lines = wrapText(ctx, text, width);
    const widest = Math.max(0, ...lines.map(line => ctx.measureText(line).width));
    return { size, lines, fits: lines.length * size * style.lineHeight <= height && widest <= width + 0.5 };
  };
  if (!style.autoFit) return measure(style.size);
  let low = 6, high = Math.max(6, Math.round(style.size)), best = measure(low);
  while (low <= high) {                       // binary search the largest size that fits
    const mid = (low + high) >> 1;
    const attempt = measure(mid);
    if (attempt.fits) { best = attempt; low = mid + 1; } else high = mid - 1;
  }
  return best;
}

/** Draw one text box (stroke under fill, vertically centred). */
export function drawTextBox(ctx, box, baseStyle) {
  const style = { ...DEFAULT_STYLE, ...baseStyle, ...(box.style || {}) };
  if (!String(box.text || "").trim()) return;
  const { size, lines } = layoutText(ctx, box, style);
  const lineStep = size * style.lineHeight;
  const inset = style.strokeWidth || 0;
  let y = box.y + (box.h - lines.length * lineStep) / 2 + lineStep / 2;
  const x = style.align === "left" ? box.x + inset : style.align === "right" ? box.x + box.w - inset : box.x + box.w / 2;
  ctx.save();
  ctx.font = fontString(style, size);
  ctx.textAlign = style.align;
  ctx.textBaseline = "middle";
  ctx.lineJoin = "round";
  ctx.miterLimit = 2;
  for (const line of lines) {
    if (style.strokeWidth > 0) {
      ctx.strokeStyle = style.stroke;
      ctx.lineWidth = style.strokeWidth * 2;
      ctx.strokeText(line, x, y);
    }
    ctx.fillStyle = style.color;
    ctx.fillText(line, x, y);
    y += lineStep;
  }
  ctx.restore();
}

export function drawTextBoxes(ctx, boxes, style) {
  for (const box of boxes) drawTextBox(ctx, box, style);
}
