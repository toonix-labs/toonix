export function activate(ctx) {
  ctx.root.textContent = "slow-hide plugin";
  const mark = (k) => document.documentElement.dataset[k] = String(performance.now());
  return { show() {}, async hide() { mark("hideStarted"); await new Promise(r => setTimeout(r, 3000)); mark("hideDone"); } };
}
