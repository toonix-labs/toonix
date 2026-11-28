/* Local AI reconstruction (LaMa inpainting running on this PC through the Toonix server).
 * Paint over anything unwanted (objects, watermarks, leftovers); only those pixels are regenerated
 * from their surroundings. Independent service: callers pass images, strokes and the API client. */

/** Full-resolution black/white mask canvas from strokes [{size, points:[{x,y}|[x,y]]}] in image pixels. */
export function strokesToMaskCanvas(strokes, width, height) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, width, height);
  ctx.strokeStyle = ctx.fillStyle = "#fff";
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  for (const stroke of strokes) {
    const points = stroke.points.map(point => Array.isArray(point) ? { x: point[0], y: point[1] } : point);
    if (!points.length) continue;
    ctx.lineWidth = stroke.size;
    ctx.beginPath();
    ctx.moveTo(points[0].x, points[0].y);
    for (const point of points.slice(1)) ctx.lineTo(point.x, point.y);
    ctx.stroke();
    for (const point of [points[0], points[points.length - 1]]) {
      ctx.beginPath();
      ctx.arc(point.x, point.y, stroke.size / 2, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  return canvas;
}

export const canvasToBlob = (canvas, type = "image/png") =>
  new Promise((resolve, reject) => canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error("Could not encode the image.")), type));

export async function sourceToBlob(source) {
  if (source instanceof HTMLCanvasElement) return canvasToBlob(source);
  const canvas = document.createElement("canvas");
  canvas.width = source.naturalWidth || source.width;
  canvas.height = source.naturalHeight || source.height;
  canvas.getContext("2d").drawImage(source, 0, 0);
  return canvasToBlob(canvas);
}

export class ReconstructService {
  constructor(api) {
    this.api = api;
  }

  /** Single page: returns {resultBlob} with the painted area regenerated. */
  async reconstructImage(source, strokes, { engine = "auto", signal, onProgress } = {}) {
    const width = source.naturalWidth || source.width;
    const height = source.naturalHeight || source.height;
    const [imageBlob, maskBlob] = await Promise.all([
      sourceToBlob(source),
      canvasToBlob(strokesToMaskCanvas(strokes, width, height)),
    ]);
    const file = new File([imageBlob], "page.png", { type: "image/png" });
    const { resultBlob } = await this.api.clean(file, {
      maskBlob, autoDetect: false, engine, dilatePx: 0, signal, onProgress,
    });
    return { resultBlob };
  }

  /** Chapter page: the server regenerates the painted area, saves the page and updates the ZIP. */
  reconstructBatchPage(batchId, pageNumber, strokes) {
    return this.api.reconstructBatchPage(batchId, pageNumber, toWireStrokes(strokes));
  }
}

export function toWireStrokes(strokes) {
  return strokes.map(stroke => ({
    size: stroke.size,
    ...(stroke.shape ? { shape: stroke.shape } : {}),   // "polygon" = filled lasso selection
    points: stroke.points.map(point => Array.isArray(point) ? point : [point.x, point.y]),
  }));
}
