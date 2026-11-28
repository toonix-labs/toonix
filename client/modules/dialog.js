/* Toonix's own modal dialogs, replacing the browser's confirm()/prompt() (E5): same look as the app, translated,
 * visible in screenshots. Built on <dialog>.showModal(): the page behind is inert, Esc cancels, focus returns to
 * where it was. All return Promises (callers must await):
 *   await confirmDialog("Delete it?", { ok: "Delete", danger: true })            -> true | false
 *   await promptDialog("Project name", "Chapter 1")                               -> string | null
 *   await chooseDialog("Merge?", [{ value: "merge", label: "Merge", primary: true }, ...]) -> value | null (Esc)
 * Text goes through t() whole, like the native dialogs did (i18n.js), and is set with textContent, never as HTML:
 * messages carry user data (names, lines). Blank lines in a message become paragraphs. */
import { t } from "./i18n.js";

const CSS = `
.tx-dialog { width: min(460px, calc(100vw - 32px)); padding: 0; border: 1px solid var(--line); border-radius: var(--radius-md);
  background: var(--panel); color: var(--ink); box-shadow: var(--shadow); font-size: var(--font-size-body); }
.tx-dialog::backdrop { background: rgba(10, 12, 9, .45); }
.tx-dialog .tx-body { padding: 18px 18px 4px; }
.tx-dialog p { margin: 0 0 10px; line-height: 1.5; white-space: pre-line; overflow-wrap: anywhere; }
.tx-dialog p:first-child { font-weight: 650; }
.tx-dialog input { width: 100%; box-sizing: border-box; min-height: 34px; margin: 2px 0 10px; padding: 0 10px; border: 1px solid var(--line);
  border-radius: var(--radius-xs); background: var(--paper); color: var(--ink); font: inherit; }
.tx-dialog .tx-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: var(--space-sm); padding: 10px 18px 16px; }
.tx-dialog button { min-height: 32px; padding: 0 14px; border: 1px solid var(--line); border-radius: var(--radius-xs); background: var(--paper);
  color: var(--ink); font: inherit; font-weight: 650; cursor: pointer; }
.tx-dialog button:hover { border-color: var(--color-accent-border); }
.tx-dialog button.primary { background: var(--lime); border-color: var(--lime); color: var(--lime-ink); }
.tx-dialog button.danger { background: var(--coral); border-color: var(--coral); color: var(--color-danger-text); }
.tx-dialog :focus-visible { outline: 3px solid var(--color-focus-ring); outline-offset: 2px; }
`;
let styled = false;

export function chooseDialog(message, choices, { input = null } = {}) {
  if (!styled) {
    const style = document.createElement("style");
    style.textContent = CSS;
    document.head.append(style);
    styled = true;
  }
  return new Promise(resolve => {
    const opener = document.activeElement;
    const dialog = document.createElement("dialog");
    dialog.className = "tx-dialog";
    dialog.setAttribute("data-no-i18n", "");          // already translated here; user data inside must stay as typed
    const body = document.createElement("div");
    body.className = "tx-body";
    for (const text of t(String(message ?? "")).split(/\n{2,}/)) {
      const p = document.createElement("p");
      p.textContent = text;
      body.append(p);
    }
    let field = null;
    if (input !== null) {
      field = document.createElement("input");
      field.type = "text";
      field.value = String(input);
      field.spellcheck = false;
      field.setAttribute("aria-label", t(String(message ?? "")).split("\n")[0]);
      body.append(field);
    }
    const actions = document.createElement("div");
    actions.className = "tx-actions";
    let result = null;
    let first = null;
    for (const choice of choices) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = t(choice.label);
      if (choice.primary) button.className = "primary";
      if (choice.danger) button.className = "danger";
      button.addEventListener("click", () => {
        result = field && choice.value !== null ? field.value : choice.value;
        dialog.close();
      });
      if (choice.focus || (!first && choice.primary)) first = button;
      actions.append(button);
    }
    dialog.append(body, actions);
    // Keys stay inside: global shortcuts (brush, delete…) must not run behind the dialog. Esc still cancels (native).
    dialog.addEventListener("keydown", event => {
      event.stopPropagation();
      if (event.key === "Enter" && event.target === field) {
        event.preventDefault();
        actions.querySelector("button.primary, button.danger")?.click();
      }
    });
    dialog.addEventListener("close", () => {
      dialog.remove();
      if (opener?.isConnected) opener.focus?.({ preventScroll: true });
      resolve(result);
    });
    document.body.append(dialog);
    dialog.showModal();
    (field || first || actions.querySelector("button"))?.focus();
    if (field) field.select();
  });
}

// Destructive questions (danger: true) start on Cancel, so Enter never deletes by accident. focusCancel does the same
// without the red button: consent to send data, run third-party code, spend money or close the app.
export function confirmDialog(message, { ok = "OK", cancel = "Cancel", danger = false, focusCancel = false } = {}) {
  return chooseDialog(message, [
    { value: false, label: cancel, focus: danger || focusCancel },
    { value: true, label: ok, primary: !danger, danger },
  ]).then(value => value === true);
}

export function promptDialog(message, value = "", { ok = "OK", cancel = "Cancel" } = {}) {
  return chooseDialog(message, [{ value: null, label: cancel }, { value: "ok", label: ok, primary: true }], { input: value });
}
