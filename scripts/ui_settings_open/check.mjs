export default async function run(page) {
  await page.evaluate(() => localStorage.setItem("toonix-plugin-active", "slow-hide"));
  await page.reload(); await page.waitForSelector("#settingsButton"); await page.waitForTimeout(1500);
  const timeTo = async (ws) => {
    await page.evaluate(w => document.querySelector(`[data-ws="${w}"]`).click(), ws);
    await page.waitForFunction(w => document.querySelector(`[data-ws="${w}"]`).getAttribute("aria-selected") === "true"
      && document.querySelector(".plugin-area")?.innerText.includes("slow-hide plugin"), ws, { timeout: 15000 });
    await page.waitForTimeout(800);
    const pausedInPlugins = (await page.evaluate(async () => (await (await fetch("/api/status")).json()).cleaning_paused));
    const ms = await page.evaluate(async () => {
      const filled = () => { const el = document.querySelector("[data-ocr-status]"); return el && el.closest(".app-page.open") && el.textContent.trim(); };
      const t0 = performance.now(); document.querySelector("#settingsButton").click();
      while (!filled()) await new Promise(r => setTimeout(r, 5));
      return Math.round(performance.now() - t0);
    });
    await page.waitForTimeout(3500);   // plugin hide (3 s) + cleaning resume
    const pausedAfter = (await page.evaluate(async () => (await (await fetch("/api/status")).json()).cleaning_paused));
    await page.evaluate(() => document.querySelector("#settingsButton").click());
    await page.waitForTimeout(500);
    return { from: ws, settings_ms: ms, cleaning_paused_before: pausedInPlugins, cleaning_paused_after: pausedAfter };
  };
  return [await timeTo("plugins"), await timeTo("split")];
}
