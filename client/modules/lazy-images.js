/* Reliable lazy loading for long chapter views (Read Chapter, side by side).
 *
 * Bug fixed: native `loading="lazy"` images inside the scrolling page viewer sometimes never start
 * loading (no request, `complete === false` while on screen), e.g. when the view was built while
 * hidden. Pages further down then stayed blank, and an AI edit on such a page waited forever for
 * the image to reload, so the page looked frozen.
 *
 * This module watches the lazy images of a container with our own IntersectionObserver (root = the
 * real scroller, generous margin) and switches each one to `loading="eager"` as it approaches the
 * viewport, which makes the browser fetch it immediately. Images that are already loaded are left
 * alone. Cheap: one observer, no polling.
 *
 *   const lazy = watchLazyImages({ container, scroller });
 *   lazy.load(img)   // force one image now (used before re-loading an edited page) */

export function watchLazyImages({ container, scroller, margin = "1500px 0px" }) {
  const io = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (entry.isIntersecting) load(entry.target);
    }
  }, { root: scroller, rootMargin: margin });

  function load(img) {
    io.unobserve(img);
    if (img.loading === "lazy") img.loading = "eager";
  }

  function scan(root) {
    const images = root instanceof HTMLImageElement ? [root] : root.querySelectorAll?.("img[loading=lazy]") || [];
    for (const img of images) if (img.loading === "lazy") io.observe(img);
  }

  new MutationObserver(mutations => {
    for (const mutation of mutations) {
      for (const node of mutation.addedNodes) if (node.nodeType === 1) scan(node);
      if (mutation.type === "attributes" && mutation.target instanceof HTMLImageElement) scan(mutation.target);
    }
  }).observe(container, { childList: true, subtree: true, attributes: true, attributeFilter: ["src"] });
  scan(container);

  // Virtualisation: a decoded 1000-page chapter would not fit in memory. Pages more than ~3 screens
  // away drop their pixels (src -> 1px placeholder, real URL kept in data-lazy-src) and get them
  // back when they come near. Only images with a known aspect-ratio (setLayout) are dropped, so
  // the scroll height never jumps; figures with drawing layers or a running edit are never dropped.
  const BLANK = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==";
  const far = new IntersectionObserver(entries => {
    for (const { target: img, isIntersecting } of entries) {
      if (isIntersecting) {
        // src changed while dropped (page reloaded after an edit/undo): keep the newer one.
        if (img.dataset.lazySrc) { if (img.src === BLANK) img.src = img.dataset.lazySrc; delete img.dataset.lazySrc; }
      } else if (img.style.aspectRatio && img.complete && img.naturalWidth > 1 && img.src && !img.dataset.lazySrc
          && !img.closest("figure")?.matches(".rt-busy, :has(.rt-layer)")) {
        img.dataset.lazySrc = img.src;
        img.src = BLANK;
      }
    }
  }, { root: scroller, rootMargin: "300% 0px" });
  for (const img of container.querySelectorAll("img")) far.observe(img);
  new MutationObserver(mutations => {
    for (const mutation of mutations) for (const node of mutation.addedNodes) {
      if (node.nodeType === 1) (node.matches("img") ? [node] : node.querySelectorAll("img")).forEach(img => far.observe(img));
    }
  }).observe(container, { childList: true, subtree: true });

  /** layout = `pages` of GET /api/batches/{id}/layout: reserve each page's height before it loads. */
  function setLayout(layout) {
    for (const e of layout) {
      const img = container.querySelector(`figure[data-page="${e.page}"] img`);
      if (!img) continue;
      img.style.aspectRatio = `${e.w} / ${e.h}`;
      img.style.minHeight = "0";   // the 70vh placeholder height would fight the ratio
    }
  }

  return { load, setLayout };
}

/** Wait until `img` shows its current src (load or error), at most `timeout` ms. Never hangs. */
export function imageSettled(img, timeout = 20_000) {
  if (img.loading === "lazy") img.loading = "eager";   // a lazy image off screen would never fire
  return new Promise(resolve => {
    let timer = 0;
    const done = ok => {
      clearTimeout(timer);
      img.removeEventListener("load", onLoad);
      img.removeEventListener("error", onError);
      resolve(ok);
    };
    const onLoad = () => done(true);
    const onError = () => done(false);
    img.addEventListener("load", onLoad);
    img.addEventListener("error", onError);
    timer = setTimeout(() => done(img.complete && img.naturalWidth > 0), timeout);
  });
}
