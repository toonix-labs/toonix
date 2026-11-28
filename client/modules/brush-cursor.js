/* Brush preview: a circle that follows the pointer and shows exactly the area the brush
 * will touch. Independent utility; callers give screen position and on-screen diameter. */

const COLORS = {
  brush: ["#ff745e", "rgba(255,116,94,.16)"],
  eraser: ["#ffffff", "rgba(255,255,255,.08)"],
  repair: ["#5fd38a", "rgba(95,211,138,.16)"],
  ai: ["#ff3b2f", "rgba(255,59,47,.16)"],
  paint: ["#4fb3ff", "rgba(79,179,255,.16)"],
};

export function createBrushCursor() {
  const el = document.createElement("div");
  el.className = "brush-cursor";
  el.setAttribute("aria-hidden", "true");
  el.style.cssText = [
    "position:fixed", "left:0", "top:0", "z-index:45", "pointer-events:none", "display:none",
    "border-radius:50%", "box-sizing:border-box", "transform:translate(-50%,-50%)",
    "border:1.5px solid #fff", "box-shadow:0 0 0 1px rgba(0,0,0,.7), inset 0 0 0 1px rgba(0,0,0,.45)",
  ].join(";");
  const dot = document.createElement("i");
  dot.style.cssText = "position:absolute;left:50%;top:50%;width:3px;height:3px;margin:-1.5px 0 0 -1.5px;border-radius:50%;background:#fff;box-shadow:0 0 0 1px #000a";
  el.append(dot);
  document.body.append(el);

  let last = null;
  return {
    /** clientX/Y: pointer position; diameter: brush size in screen pixels; kind: tool name. */
    show(clientX, clientY, diameter, kind = "brush") {
      const [stroke, fill] = COLORS[kind] || COLORS.brush;
      const size = Math.max(4, diameter);
      el.style.display = "block";
      el.style.width = el.style.height = `${size}px`;
      el.style.left = `${clientX}px`;
      el.style.top = `${clientY}px`;
      el.style.borderColor = stroke;
      el.style.background = fill;
      last = { clientX, clientY, diameter, kind };
    },
    hide() {
      el.style.display = "none";
      last = null;
    },
    /** Re-show at the last position with a new diameter (e.g. when the size slider moves). */
    resize(diameter) {
      if (last) this.show(last.clientX, last.clientY, diameter, last.kind);
    },
    get visible() { return last !== null; },
    element: el,
  };
}
