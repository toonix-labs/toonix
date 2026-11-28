# Toonix plugins

Plugins add tabs to the **Plugins** area of the cleaner (top bar → *Plugins*, or *Side by side* for the cleaner and a
plugin together). The translator itself is an official Store plugin: source in `store/plugins/translation/`, package in
`store/packages/` (installed from *Store* or the *Install Translation* button in the empty Plugins area).

## Store (official plugins)

The **Store** (top bar, or *Plugins → Store*) lists only plugins from official publishers. The list comes from
`store/catalog.json`; `toonix/store/catalog.py` drops every entry whose publisher is not official or does not own that
plugin id, and `toonix/store/permissions.py` verifies packages (SHA-256 from the catalog). The official Translation
plugin is downloaded from there: *Install* verifies the package SHA-256 and unpacks it into `plugins/translation/`.

After editing a Store plugin's source run `python -m toonix.store.build` (rebuilds the zip deterministically and
updates the SHA-256 in the catalog; `--check` fails if a package is stale — a test runs it).

Publish permissions are behind the `PublishPolicy` interface: today `LocalPublishPolicy` (bundled catalog);
`RemotePublishPolicy` is the placeholder for the online check (`TOONIX_STORE_POLICY=remote`), not implemented yet and
it refuses everything until it is.

Catalog entry for a packaged plugin:

```json
{ "id": "my-plugin", "name": "My plugin", "version": "1.0.0", "publisher": "toonix-official",
  "source": "package", "package": "packages/my-plugin-1.0.0.zip", "sha256": "<sha256 of the zip>",
  "summary": "...", "permissions": ["chapter:read", "pages:write", "ocr", "ai:detect", "storage"] }
```

## Sideloading (plugin developers)

Off by default. *Settings → Plugins · developer → Allow sideloaded plugins* enables:

- **From a .zip:** *Plugins → Manage plugins → Install plugin (.zip)*. The zip contains `plugin.json` at its root or
  inside one folder.
- **From a folder:** copy the plugin folder into `plugins/` (next to `start_windows.bat`; change it with
  `TOONIX_PLUGINS_DIR`) and reopen *Manage plugins*.

With the option off, sideloaded plugins are not listed as tabs and their files are not served.

> Plugins are JavaScript that runs inside Toonix with access to your chapters through the local API. Install only
> plugins from people you trust.

## Create a plugin

```
plugins/
  my-plugin/
    plugin.json
    index.js
```

`plugin.json`:

```json
{
  "id": "my-plugin",
  "name": "My plugin",
  "version": "1.0.0",
  "entry": "index.js",
  "icon": "★",
  "author": "you",
  "toonix": ">=0.2",
  "description": "What it does, in one line."
}
```

`id`: 2–41 characters, lowercase letters, digits and `-`, equal to the folder name.

`index.js` is an ES module that exports `activate(ctx)`:

```js
export function activate(ctx) {
  ctx.root.innerHTML = "<p>Hello!</p>";
  return {
    show() { /* the tab became visible: start work (timers, AI requests…) */ },
    hide() { /* hidden: stop work, free memory */ },
    chapterChanged() { /* a new chapter was cleaned or the chapter was closed */ },
    dispose() { /* disabled or removed: undo everything */ },
  };
}
```

- `activate` runs once, the first time the tab is opened (plugins cost nothing until used).
- Every hook is optional and may be `async`. Errors stay inside the plugin's tab.
- **Lifecycle:** only the selected plugin of a visible Plugins area is between `show()` and `hide()`. While the Plugins
  screen is open alone, the cleaning AI is paused; in Side by side both run. Do heavy work only between `show` and `hide`.

### Permissions and scope

Declare what the plugin needs in `plugin.json`; the user grants each permission and picks the scope in
*Settings → Plugins · scope and permissions*. Official plugins start with what they ask for; sideloaded plugins start
with nothing.

```json
"permissions": ["chapter:read", "pages:write", "ocr", "ai:detect", "cleaner:read", "app:navigate", "storage"],
"scopes": ["app", "settings"]
```

| Permission | Unlocks |
| --- | --- |
| `chapter:read` | `ctx.chapter.*`, `api.batchPage`, `api.batchPageUrl`, `api.textBase` |
| `pages:write` | `api.typesetPage`, `removeTypeset`, `paintBatchPage`, `restoreBatchPage`, `reconstructBatchPage`, `undoBatchPage`, `redoBatchPage` |
| `ocr` | `api.pageOcr` |
| `ai:detect` | `api.textAreas` |
| `cleaner:read` | `ctx.cleaner` (page open in the cleaner, page changes, outline a box on the cleaner's image) |
| `app:navigate` | `ctx.app.setView(...)` (`ctx.app.openCleaner()` is always allowed) |
| `storage` | `ctx.storage` (always granted to official plugins that declare it) |

Aliases accepted in `plugin.json`: `canvas:read` = `chapter:read`, `limpador:access` = `cleaner:read`.

Scope `app` = a tab in the Plugins area (and Side by side). Scope `settings` = the plugin runs only inside the
Settings tab, while it is open, and keeps only `storage` there. A missing permission throws
`PluginPermissionError` (or the member is `null`, like `ctx.cleaner`). Check with `ctx.can("ocr")`.

This is a capability model enforced by the plugin host; plugins still run in the page itself, so only install
plugins you trust (sideloading stays a developer option).

### `ctx`

| Member | Description |
| --- | --- |
| `ctx.id`, `ctx.manifest` | the plugin's id and manifest |
| `ctx.root` | the element of the plugin's tab (fills the area; style it with your own CSS) |
| `ctx.baseUrl` | URL of the plugin folder, for its own files (`new URL("icon.png", ctx.baseUrl)`) |
| `ctx.api` | Toonix API client (`client/toonix-api.js`): pages, OCR, text areas, typesetting, edits… |
| `ctx.chapter.id()` / `.pages()` / `.name()` | current cleaned chapter (`null` / `[]` when none) |
| `ctx.chapter.pageUrl(n, { original })` | URL of page `n` (cleaned, or original) |
| `ctx.ui.toast(text)` / `.error(err, title)` | messages |
| `ctx.ui.download(blob, name)` | save a file |
| `ctx.ui.status(text, tone)` | short state shown on the tab and in the top bar (`tone`: idle, run, busy, pause) |
| `ctx.ui.sizeSlider({ host, label, min, max, value, onChange })` | the shared page-size slider |
| `ctx.storage.get(key, fallback)` / `.set(key, value)` | per-plugin storage (JSON, this browser) |
| `ctx.scope`, `ctx.permissions`, `ctx.can(id)` | where it runs and what it was granted |
| `ctx.cleaner.currentPage()` / `.onPageChange(fn)` / `.highlight(page, box)` / `.reveal(page, box)` | cleaner integration (`cleaner:read`) |
| `ctx.app.openCleaner()` / `.setView("main" \| "plugins" \| "split" \| "store" \| "settings")` | navigation |
| `ctx.settings.get(key)` | read-only app settings (e.g. `balloonPrefetch`) |

Useful API calls for plugins: `api.batchPage(id, n, { original })`, `api.pageOcr(id, n)`, `api.textAreas(id, n)`,
`api.typesetPage(id, n, pngBlob)`, `api.paintBatchPage(…)`, `api.reconstructBatchPage(…)`, `api.undoBatchPage(id, n)`.

### Style

Use the app's CSS variables so the plugin follows light/dark mode: `--paper`, `--panel`, `--ink`, `--muted`,
`--line`, `--lime`, `--lime-ink`. Prefer 1px borders and small radii (≤ 4px), like the rest of Toonix.

## Example

`examples/plugins/page-notes/` is a complete small plugin (notes per page). Copy it into `plugins/` to try it.
