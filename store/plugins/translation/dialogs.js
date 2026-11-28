/* Toonix's own dialogs for this plugin (app module /modules/dialog.js, E5): same look as the app, translated,
 * Esc cancels. Loaded on demand: on an older Toonix without that module (for example after an app rollback with this
 * plugin still installed) the browser's own confirm()/prompt() are used instead, so the plugin never breaks.
 *   await ask("Delete it?", { ok: "Delete", danger: true })  -> true | false
 *   await askText("Instruction:", "")                         -> string | null */
const appDialogs = import("/modules/dialog.js").catch(() => null);

export async function ask(message, options = {}) {
  const dialogs = await appDialogs;
  return dialogs ? dialogs.confirmDialog(message, options) : confirm(message);
}

export async function askText(message, value = "", options = {}) {
  const dialogs = await appDialogs;
  return dialogs ? dialogs.promptDialog(message, value, options) : prompt(message, value);
}
