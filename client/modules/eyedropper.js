/* Eyedropper: read the exact colour of a pixel from an image/canvas and copy it.
 * Independent utility: no access to editor state. */

const probe = document.createElement("canvas");
probe.width = probe.height = 1;
const probeCtx = probe.getContext("2d", { willReadFrequently: true });

const hex2 = value => value.toString(16).padStart(2, "0");

/** Colour at (x, y) in the source's own pixel coordinates (natural size for images). */
export function sampleColor(source, x, y) {
  const px = Math.max(0, Math.floor(x));
  const py = Math.max(0, Math.floor(y));
  probeCtx.clearRect(0, 0, 1, 1);
  probeCtx.drawImage(source, px, py, 1, 1, 0, 0, 1, 1);
  const [r, g, b, a] = probeCtx.getImageData(0, 0, 1, 1).data;
  return { r, g, b, a, hex: `#${hex2(r)}${hex2(g)}${hex2(b)}`.toUpperCase(), rgb: `rgb(${r}, ${g}, ${b})` };
}

/** Map a pointer event on a displayed element to the source's natural pixel coordinates. */
export function eventToSourcePoint(event, element, naturalWidth, naturalHeight) {
  const rect = element.getBoundingClientRect();
  return {
    x: (event.clientX - rect.left) * naturalWidth / rect.width,
    y: (event.clientY - rect.top) * naturalHeight / rect.height,
  };
}

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = document.createElement("textarea");
    area.value = text;
    area.style.cssText = "position:fixed;opacity:0";
    document.body.append(area);
    area.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch { ok = false; }
    area.remove();
    return ok;
  }
}

/** Show a picked colour in a swatch element: <span class="color-chip"><i></i><b></b></span>. */
export function showSwatch(element, color) {
  if (!element) return;
  element.hidden = false;
  element.classList.remove("hidden");
  element.style.setProperty("--picked", color.hex);
  element.title = `${color.hex} · ${color.rgb} — click to copy again`;
  element.dataset.hex = color.hex;
  const label = element.querySelector("b");
  if (label) label.textContent = color.hex;
}

export async function pickAndCopy(source, x, y, swatch) {
  const color = sampleColor(source, x, y);
  showSwatch(swatch, color);
  color.copied = await copyText(color.hex);
  return color;
}
