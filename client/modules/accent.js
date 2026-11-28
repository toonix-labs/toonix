/* Theme colour (Settings -> Appearance): exactly five accents, purple by default. The palettes are in theme.css
 * ([data-accent]); this module only names them, sets <html data-accent> and keeps the browser-tab logo (favicon) in
 * the chosen colour. The choice is a client setting (localStorage "toonix-settings".accentColor, see settings.js);
 * index.html applies it before the first paint, so the page never flashes another colour. */

export const ACCENTS = { purple: "Purple", blue: "Blue", green: "Green", orange: "Orange", pink: "Pink" };
export const DEFAULT_ACCENT = "purple";

// Same drawing as client/favicon.svg (the "T." mark), filled with the current palette.
const logo = (fill, ink) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><g transform="rotate(-4 32 32)">`
  + `<rect x="4" y="4" width="56" height="56" rx="16" fill="${fill}"/><text x="31" y="45" font-family="Arial Black,Arial,sans-serif" `
  + `font-size="36" font-weight="900" fill="${ink}" text-anchor="middle" letter-spacing="-4">T.</text></g></svg>`;

export function applyAccent(name) {
  const id = Object.hasOwn(ACCENTS, name) ? name : DEFAULT_ACCENT;
  const root = document.documentElement;
  root.dataset.accent = id;
  const css = getComputedStyle(root);
  const icon = document.querySelector('link[rel="icon"][type="image/svg+xml"]');
  if (icon) icon.href = `data:image/svg+xml,${encodeURIComponent(logo(css.getPropertyValue("--color-accent").trim(),
    css.getPropertyValue("--color-accent-text").trim()))}`;
  return id;
}
