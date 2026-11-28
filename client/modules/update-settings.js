/* Settings → Updates (M12b2): channel, "Check now", release notes and the download with its progress.
 * Server: toonix/api/updates.py (signed manifest, verified download). Nothing is installed from here.
 *
 *   createUpdateSettings({ host, api, toast, onError }) -> { open(), close() } */
import { confirmDialog } from "./dialog.js";

const CHANNELS = { stable: "Stable", beta: "Beta", development: "Development" };
const MB = bytes => (bytes / 1048576).toFixed(1);

export function createUpdateSettings({ host, api, toast = () => {}, onError = () => {} }) {
  host.innerHTML = `
    <section class="ap-section"><h3>Updates</h3>
      <div class="ap-row"><div><b>Installed version</b><small data-up-current>—</small></div></div>
      <div class="ap-row"><div><b>Update channel</b><small>Stable: tested releases only. Beta: also previews of the next
        release. Development: every build, may break. A channel never offers what it does not accept.</small></div>
        <select class="ap-select" data-up-channel aria-label="Update channel">${Object.entries(CHANNELS)
          .map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select></div>
      <div class="ap-row"><div><b>Status</b><small data-up-status>—</small>
          <progress data-up-progress max="100" value="0" hidden style="width:100%;margin-top:6px"></progress></div>
        <div style="display:flex;gap:6px"><button type="button" class="ap-btn" data-up-check>Check now</button>
          <button type="button" class="ap-btn" data-up-download hidden>Download</button>
          <button type="button" class="ap-btn" data-up-install hidden>Install</button></div></div>
      <div class="ap-row" data-up-notes-row hidden><div><b>What's new</b>
        <small data-up-notes data-no-i18n style="white-space:pre-wrap"></small></div></div>
    </section>`;
  const q = sel => host.querySelector(sel);
  let poll = 0, checked = false;

  function statusText(s) {
    if (!s.configured) return "Updates are not configured in this build (no update server).";
    if (!s.supported) return "Running from the source code: update with git, not from here.";
    if (s.state === "checking") return "Checking…";
    if (s.state === "installing") return s.kind === "patch" ? "Updating the changed files… Toonix closes and opens again by itself."
      : "Installing the update… Toonix closes now and opens again by itself when it is done.";
    if (s.state === "failed") return `Failed: ${s.error}`;
    if (s.state === "downloading") {
      return s.total ? `Downloading… ${Math.floor(s.received * 100 / s.total)}% (${MB(s.received)} of ${MB(s.total)} MB)` : "Downloading…";
    }
    if ((s.state === "ready" || s.state === "idle" && s.offer) && s.error) return `Not installed: ${s.error}`;
    if (s.state === "ready") return `Version ${s.offer.version} downloaded and verified. Nothing was installed.`;
    if (s.offer) return `Version ${s.offer.version} (${CHANNELS[s.offer.channel] || s.offer.channel}) is available: ${MB(s.download_size || s.offer.size)} MB, ${s.kind === "patch" ? "only the changed files" : "full package"}.`;
    return checked ? "You have the latest version." : s.notice || "Not checked yet.";
  }

  function render(s) {
    q("[data-up-current]").textContent = `Toonix ${s.current}${s.platform ? ` · ${s.platform}` : ""}`;
    q("[data-up-channel]").value = s.channel;
    q("[data-up-status]").textContent = statusText(s);
    const usable = s.configured && s.supported, busy = ["checking", "downloading", "installing"].includes(s.state);
    q("[data-up-check]").disabled = !usable || busy;
    q("[data-up-download]").hidden = !usable || !s.offer || s.state === "ready";
    q("[data-up-download]").disabled = busy;
    q("[data-up-install]").hidden = !usable || s.state !== "ready";
    const bar = q("[data-up-progress]");
    bar.hidden = s.state !== "downloading";
    bar.value = s.total ? s.received * 100 / s.total : 0;
    q("[data-up-notes-row]").hidden = !s.offer?.notes;
    q("[data-up-notes]").textContent = s.offer?.notes || "";
    clearTimeout(poll);
    if (busy && s.state !== "installing" && host.isConnected) poll = setTimeout(load, 1000);   // installing: the app closes
  }

  async function load() {
    try { render(await api.updateStatus()); } catch (error) { q("[data-up-status]").textContent = error.message; }
  }

  async function check() {
    q("[data-up-check]").disabled = true;
    q("[data-up-download]").hidden = true;
    q("[data-up-status]").textContent = "Checking…";
    try { checked = true; render(await api.checkUpdate()); }
    catch (error) { onError(error, "Update check failed"); load(); }
  }
  q("[data-up-check]").addEventListener("click", check);
  q("[data-up-download]").addEventListener("click", async () => {
    try { render(await api.downloadUpdate()); }
    catch (error) { onError(error, "Update download failed"); load(); }
  });
  q("[data-up-install]").addEventListener("click", async () => {
    let s;
    try { s = await api.updateStatus(); } catch (error) { onError(error, "Update install failed"); return; }
    if (s.state !== "ready") { render(s); return; }
    // .deb: nothing is closed or changed, the server only answers with the apt command to run
    const message = s.kind === "patch"
      ? `Install Toonix ${s.offer.version} now?\n\nToonix replaces only the files that changed, closes and opens again. If anything `
        + "goes wrong, the current version is put back. Your projects, chapters and settings are kept. Unsaved changes in an "
        + "open page may be lost: save first."
      : `Install Toonix ${s.offer.version} now?\n\nToonix closes, the installer runs in the background and Toonix opens `
        + "again when it is done. Your projects, chapters and settings are kept. Unsaved changes in an open page may be lost: "
        + "save first.";
    if (s.platform !== "linux-x64-deb" && !await confirmDialog(message, { ok: "Install now", focusCancel: true })) return;
    try { render(await api.installUpdate(s.offer.version)); }
    catch (error) { onError(error, "Update install failed"); load(); }
  });
  q("[data-up-channel]").addEventListener("change", async event => {
    try {
      await api.setSettings({ update_channel: event.target.value });
      toast("Setting saved.");
    } catch (error) { onError(error, "Setting not saved"); load(); return; }
    // the last offer belonged to the old channel (the server refuses to download it): ask the new one
    const s = await api.updateStatus().catch(() => null);
    if (s?.configured && s.supported && s.state !== "downloading") check(); else if (s) render(s);
  });

  return {
    open() { checked = false; load(); },
    close() { clearTimeout(poll); },
  };
}
