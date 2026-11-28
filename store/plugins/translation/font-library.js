/* Font library for typeset translations.
 *
 * Bundled: free comic / manga lettering fonts (SIL OFL or Apache 2.0, see client/fonts/).
 * Imported: the user's own .ttf/.otf/.woff/.woff2 files (e.g. scanlation fonts like CC Wild Words or
 * Anime Ace that cannot be redistributed with Toonix). They are kept in this browser (IndexedDB), so
 * they survive reloads, and are registered with the FontFace API before any text is drawn. */

export const BUNDLED_FONTS = [
  { family: "Comic Neue", role: "Dialogue (default)", files: [["ComicNeue-Regular.ttf", "400"], ["ComicNeue-Bold.ttf", "700"]] },
  { family: "Patrick Hand", role: "Dialogue, handwritten", files: [["PatrickHand-Regular.ttf", "400"]] },
  { family: "Kalam", role: "Thoughts / narration", files: [["Kalam-Regular.ttf", "400"], ["Kalam-Bold.ttf", "700"]] },
  { family: "Gochi Hand", role: "Whispers / asides", files: [["GochiHand-Regular.ttf", "400"]] },
  { family: "Bangers", role: "Shouts / SFX", files: [["Bangers-Regular.ttf", "400"]] },
  { family: "Luckiest Guy", role: "Titles / SFX", files: [["LuckiestGuy-Regular.ttf", "400"]] },
  { family: "Bubblegum Sans", role: "Cute / light SFX", files: [["BubblegumSans-Regular.ttf", "400"]] },
  { family: "Permanent Marker", role: "Signs / notes", files: [["PermanentMarker-Regular.ttf", "400"]] },
];

export const SYSTEM_FONTS = ["Comic Sans MS", "Arial", "Arial Black", "Impact", "Verdana", "Trebuchet MS", "Tahoma", "Georgia"];

const DB = "toonix-fonts";
const STORE = "fonts";
const MAX_FONT_BYTES = 20 * 1024 * 1024;

function openDb() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE, { keyPath: "family" });
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function tx(mode, fn) {
  const db = await openDb();
  try {
    return await new Promise((resolve, reject) => {
      const t = db.transaction(STORE, mode);
      const result = fn(t.objectStore(STORE));
      t.oncomplete = () => resolve(result?.result ?? result);
      t.onerror = () => reject(t.error);
    });
  } finally { db.close(); }
}

const userFamilies = new Set();
let ready = null;
let server = null;          // the app API: imported fonts are copied to the server for AutoPilot

/** Keep imported fonts on the server too (AutoPilot letters on the server). Uploads the ones it lacks. */
export async function useFontServer(api) {
  if (typeof api?.uploadFont !== "function" || server) return;
  server = api;
  try {
    await loadFonts();
    const have = new Set((await api.fontList()).fonts || []);
    const saved = await tx("readonly", store => store.getAll());
    for (const item of saved || []) if (!have.has(item.family)) await toServer(item.family, item.data);
  } catch { /* offline or storage blocked: tried again next time */ }
}

async function toServer(family, data) {
  // .woff2 is refused by the server renderer: the browser still uses it, AutoPilot falls back and says so
  try { await server?.uploadFont(family, data); } catch { /* see above */ }
}

/** Register bundled + imported fonts once. Resolves to the catalog. */
export function loadFonts(baseUrl = new URL("/fonts/", import.meta.url)) {   // app fonts: client/fonts/
  if (!ready) {
    ready = (async () => {
      await Promise.all(BUNDLED_FONTS.flatMap(font => font.files.map(async ([file, weight]) => {
        try { document.fonts.add(await new FontFace(font.family, `url(${new URL(file, baseUrl)})`, { weight }).load()); }
        catch { /* the fallback font is used instead */ }
      })));
      try {
        const saved = await tx("readonly", store => store.getAll());
        for (const item of saved || []) await registerUserFont(item.family, item.data);
      } catch { /* IndexedDB blocked: imported fonts only live for this session */ }
      return catalog();
    })();
  }
  return ready;
}

async function registerUserFont(family, data) {
  const face = new FontFace(family, data);
  document.fonts.add(await face.load());
  userFamilies.add(family);
}

/** Import a font file. Returns the family name to use. */
export async function importFontFile(file) {
  if (!/\.(ttf|otf|woff2?)$/i.test(file.name)) throw new Error("Choose a .ttf, .otf, .woff or .woff2 font file.");
  if (file.size > MAX_FONT_BYTES) throw new Error("This font file is too large (max 20 MB).");
  const data = await file.arrayBuffer();
  const family = file.name.replace(/\.[^.]+$/, "").replace(/[-_]+/g, " ").replace(/\s+/g, " ").trim();
  await registerUserFont(family, data);        // throws if the file is not a valid font
  try { await tx("readwrite", store => store.put({ family, data, added: Date.now() })); } catch { /* session only */ }
  await toServer(family, data);
  return family;
}

export async function removeUserFont(family) {
  userFamilies.delete(family);
  for (const face of [...document.fonts]) if (face.family.replace(/"/g, "") === family) document.fonts.delete(face);
  try { await tx("readwrite", store => store.delete(family)); } catch { /* ignore */ }
  try { await server?.deleteFont(family); } catch { /* not on the server */ }
}

export function isUserFont(family) { return userFamilies.has(family); }

export function catalog() {
  return {
    bundled: BUNDLED_FONTS.map(({ family, role }) => ({ family, role })),
    user: [...userFamilies].sort().map(family => ({ family, role: "Imported" })),
    system: SYSTEM_FONTS.map(family => ({ family, role: "System" })),
  };
}
