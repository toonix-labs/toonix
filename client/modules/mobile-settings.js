/* Settings → Phone access: turn the home-network listener on/off and show the pairing link.
 * Server: toonix/api/mobile.py (off by default; secret only in memory; turns itself off after the chosen hours).
 * The QR code (server: GET /api/mobile/qr.svg) carries the same pairing link; never cached.
 *
 *   createMobileSettings({ host, api, toast, onError }) */

export function createMobileSettings({ host, api, toast = () => {}, onError = () => {} }) {
  host.innerHTML = `
    <section class="ap-section"><h3>Phone access</h3>
      <div class="ap-row"><div><b>Open Toonix on your phone</b><small>Same Wi-Fi only. Off by default. The phone opens
        the pairing link once; settings, API keys, updates, store and plugins stay on this computer. Traffic is not
        encrypted inside your home network: turn it on only on a network you trust. Windows may ask to allow
        Python on the firewall.</small></div>
        <div style="display:flex;gap:6px;align-items:center">
          <select class="ap-select" data-mb-hours aria-label="Turn off after">
            ${[1, 2, 4, 8, 12].map(h => `<option value="${h}" ${h === 4 ? "selected" : ""}>${h} h</option>`).join("")}</select>
          <button type="button" class="ap-btn" data-mb-on>Turn on</button>
          <button type="button" class="ap-btn" data-mb-off hidden>Turn off</button></div></div>
      <div class="ap-row" data-mb-link-row hidden><div><b>Pairing link</b>
        <small>Scan the QR code with the phone camera, or type or send this link to the phone. Turning on again makes a new link (phones paired before must
        pair again).</small><input class="ap-select" data-mb-link data-no-i18n readonly style="width:100%;margin-top:6px"
        aria-label="Pairing link"><small data-mb-until></small></div>
        <div style="display:flex;flex-direction:column;gap:6px;align-items:center">
          <img data-mb-qr alt="QR code of the pairing link" width="168" height="168" style="background:#fff;border-radius:6px">
          <button type="button" class="ap-btn" data-mb-copy>Copy</button></div></div>
    </section>`;
  const q = sel => host.querySelector(sel);

  function render(s) {
    q("[data-mb-on]").hidden = s.enabled;
    q("[data-mb-off]").hidden = !s.enabled;
    q("[data-mb-hours]").disabled = s.enabled;
    q("[data-mb-link-row]").hidden = !s.enabled;
    q("[data-mb-link]").value = s.url || "";
    const qr = q("[data-mb-qr]");
    if (s.enabled) qr.src = `/api/mobile/qr.svg?t=${Date.now()}`;      // new link = new image
    else qr.removeAttribute("src");
    q("[data-mb-until]").textContent = s.enabled
      ? `On until ${new Date(s.expires_at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : "";
  }
  async function run(button, call) {
    button.disabled = true;
    try { render(await call()); } catch (error) { onError(error, "Phone access failed"); } finally { button.disabled = false; }
  }
  q("[data-mb-on]").addEventListener("click", event => run(event.currentTarget, () => api.enableMobile(Number(q("[data-mb-hours]").value))));
  q("[data-mb-off]").addEventListener("click", event => run(event.currentTarget, () => api.disableMobile()));
  q("[data-mb-copy]").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(q("[data-mb-link]").value); toast("Link copied."); }
    catch { q("[data-mb-link]").select(); }
  });
  api.mobileStatus().then(render).catch(() => { host.hidden = true; });   // opened from the phone: not offered
}
