// Pure helpers over the JSON of GET /api/batches/{id}/layout (mirror toonix/core/chapter_space.py).
// `layout` is the `pages` array: [{page, w, h, offset, segment}], pages 1-based.

export function pageOf(layout, y) {
  const last = layout[layout.length - 1];
  if (!last || !(y >= 0) || y >= last.offset + last.h) throw new RangeError(`y ${y} outside the chapter`);
  let lo = 0, hi = layout.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (layout[mid].offset <= y) lo = mid; else hi = mid - 1;
  }
  return layout[lo].page;
}

/** Global y -> [page, local y]. */
export function toLocal(layout, y) {
  const page = pageOf(layout, y);
  return [page, y - layout[page - 1].offset];
}

export function toGlobal(layout, page, yLocal) {
  const e = layout[page - 1];
  if (!e) throw new RangeError(`page ${page} not in chapter`);
  if (!(yLocal >= 0 && yLocal < e.h)) throw new RangeError(`y ${yLocal} outside page ${page}`);
  return e.offset + yLocal;
}

/** Pages touched by [y0, y1); must lie in one segment. */
export function pagesIn(layout, y0, y1) {
  if (!(y1 > y0)) throw new RangeError("empty range");
  const a = pageOf(layout, y0), b = pageOf(layout, y1 - 1);
  if (layout[a - 1].segment !== layout[b - 1].segment) throw new RangeError("range crosses segments");
  return layout.slice(a - 1, b).map(e => e.page);
}
