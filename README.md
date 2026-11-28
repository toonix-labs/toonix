# Toonix — Webtoon Cleaner

## Quick start / Início rápido

**Windows:** download the project (green **Code → Download ZIP** button on GitHub, then extract it) and double-click
**`start_windows.bat`**. That's it. The first run does everything automatically:

1. installs Python 3.13 for your user if you don't have Python 3.10–3.13 (via `winget`, or the official python.org installer);
2. creates a private environment (`.venv313`) and installs the packages; if an **NVIDIA GPU** is present it installs
   GPU acceleration (`onnxruntime-gpu` with CUDA/cuDNN from pip, no CUDA Toolkit needed) and verifies it, otherwise the CPU build;
3. downloads and verifies the AI models (~220 MB, only once);
4. starts the server and opens the editor in your browser.

Keep the black window open while you use Toonix; close it to stop. Next time it starts in a few seconds.
To stop every running Toonix server at once (any window, any port), double-click **`stop_windows.bat`**.

**Linux/macOS:** `sh start_linux.sh` (needs Python 3.10–3.13 with `venv`).

> **PT-BR:** baixe o projeto (botão verde **Code → Download ZIP**), extraia e dê dois cliques em **`start_windows.bat`**.
> Na primeira vez ele instala o Python (se precisar), as dependências e os modelos de IA (~220 MB) sozinho e abre o
> editor no navegador. Deixe a janela preta aberta enquanto usa; feche-a para parar o servidor.

### Automatic chapter processing / Processamento automático do capítulo

1. Import the chapter folder (**Choose chapter folder**) and wait for the cleaning to finish.
2. Press **Process chapter**. AutoPilot reads, translates, cleans, places and letters every page on this computer
   (engine and languages: Settings → Translation). No browser tab has to stay open while it runs.
3. When it finishes, only the pages that need you are listed (Critical / Attention / Warning), each with **Open page**.
4. Export.

What it learns and reuses:
* **Translation memory** (Settings → Translation memory): lines you corrected by hand, or AI suggestions you accepted,
  are reused the next time the same line appears in the same project and language. Private, stored only in `data/`.
* **Style Clone**: new text boxes take the colour, outline and size of the original lettering.

**Interface mode** (Settings → Interface): *Automatic* (default) hides the technical cleaning options; *Advanced* shows them.

> **PT-BR:** importe a pasta do capítulo, espere a limpeza, aperte **Processar capítulo** e revise só as páginas
> listadas. A memória de tradução aprende com as suas correções; o Style Clone copia cor, contorno e tamanho do texto
> original. Configurações → Interface troca entre o modo Automático e o Avançado.

---

## About

Clean, modular replacement for the processing + API layer of **Webtoon Cleaner Ultimate / Toonix Editor**.

* **Core engine** (`toonix/core`): pure Python, no web code. Detects text in speech balloons of any shape/colour/gradient
  plus sound effects and captions drawn over the art, builds a letter-shaped mask, and inpaints only those regions
  (LaMa via ONNX, OpenCV fallback). Very tall webtoon strips are processed in overlapping horizontal tiles for
  detection and per-region crops for inpainting, so memory/VRAM stays bounded; results are written at full resolution.
* **Hardware**: NVIDIA GPU (CUDA) is used automatically when available; otherwise the CPU. `TOONIX_DEVICE=cpu` forces the CPU.
* **Robust batches**: a corrupt or unreadable page is kept as its original and reported in `report.json`; the rest of
  the chapter is still cleaned.
* **API** (`toonix/api`): one FastAPI app (replaces the old Flask + FastAPI mix). Job queue with progress, uniform JSON
  errors, request IDs, rotating log file, upload limits, automatic cleanup of old jobs, and sequential chapter jobs.
* **Browser editor** (`client`): a responsive TOONIX workspace with light/dark mode, tall-page preview, manual masks,
  a Repair brush, processing progress, single-page editing, chapter-folder import (any number of images), and ZIP export. The API serves it at `/` by default.

## Requirements

Python 3.10–3.13 (the Windows setup installs 3.13 automatically when needed). Works on Windows, Linux and macOS.
The AI models are downloaded and verified by the setup scripts (`python -m toonix.setup_models`).

## Install

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate        Linux/macOS:  source .venv/bin/activate
pip install -r requirements.txt
python -m toonix.setup_models   # downloads the models (~220 MB)
cp .env.example .env        # Windows: copy .env.example .env   (optional)
```

The base install uses ONNX Runtime and OpenCV. Automatic speech-balloon detection downloads an 11 MB ONNX model on
first use; image pages remain on the user's computer. The app can run without internet after that model is cached.

### Speech-balloon detector

On first automatic cleanup, Toonix downloads the Apache-2.0 RT-DETR model from
[Hugging Face](https://huggingface.co/ogkalu/comic-text-and-bubble-detector). It detects `text_bubble` separately
from `text_free`; the cleaner also checks that each text box sits inside a larger detected bubble box with a small
inset. Text inside balloons is masked letter-by-letter so the balloon fill, gradient or texture is kept. Text outside
balloons (sound effects, captions, notices) is cleaned too when **Remove sound effects & captions** is on (default):
on a flat background only the letters are masked; over artwork the region is regenerated by LaMa. The model was trained
on manga, webtoons, manhua, and western comics. The downloaded weights are checked against a fixed SHA-256 before use.
Set `TOONIX_BUBBLE_MODEL` if you already have a compatible model file.

### LaMa model (recommended)

The setup/start scripts download `lama_fp32.onnx` from [Carve/LaMa-ONNX](https://huggingface.co/Carve/LaMa-ONNX)
(Apache-2.0, 208 MB) into `models/` and verify its SHA-256. Without it Toonix falls back to OpenCV inpainting
(fast, but less reliable on detailed art and gradients). Set `TOONIX_LAMA_MODEL` to use another 512×512 LaMa ONNX
export.

### GPU (NVIDIA CUDA)

`setup_windows.bat` / `setup_linux.sh` run `nvidia-smi`; when an NVIDIA GPU is found they install
`onnxruntime-gpu[cuda,cudnn]` (CUDA and cuDNN come as pip wheels) and run `python -m toonix.gpu_check`. If the GPU cannot
be used (e.g. an old driver; the current build needs a CUDA 13 capable driver) the scripts restore the CPU build. At runtime
any CUDA failure falls back to the CPU automatically. The top bar shows **GPU · CUDA** or **CPU**.

## Run

* Windows: `start_windows.bat` (runs `setup_windows.bat` automatically the first time). `setup_windows.bat` can be run
  again at any time to repair the installation.
* Linux/macOS: `sh start_linux.sh` (runs `setup_linux.sh` the first time).
* Manual: `python -m toonix.setup_models` downloads/verifies the models, `python -m toonix` starts the server
  (set `TOONIX_OPEN_BROWSER=1` to open the browser automatically).

Open `http://127.0.0.1:5000/` for the editor or `/docs` for interactive API docs. The server binds to `127.0.0.1`;
image processing runs on the same computer and pages are not uploaded to a remote service. After the models are
downloaded, processing works offline. GPU is selected when the installed local ONNX runtime exposes a compatible
provider, otherwise processing uses the CPU. If Toonix is already running, starting it again just opens the browser.
Logs go to the console and `toonix.log` in the user's log folder (Windows `%LOCALAPPDATA%\Toonix\logs`, Linux
`~/.local/share/toonix/logs`); every response carries an `X-Request-ID` you can find in the log.

## Configuration (`.env` or environment)

| Variable | Default | Meaning |
|---|---|---|
| `TOONIX_HOST` / `TOONIX_PORT` | `127.0.0.1` / `5000` | bind address |
| `TOONIX_MOBILE_PORT` | port + 1 | phone access listener (only while turned on in Settings) |
| `TOONIX_UPDATE_URL` | `toonix-labs/toonix-releases` release `channels` | signed update manifests; `""` turns updates off (checked only on "Check now") |
| `TOONIX_BUBBLE_MODEL` | `models/comic_bubble_detector.onnx` | local text-in-speech-balloon detector |
| `TOONIX_LAMA_MODEL` | `models/lama_fp32.onnx` | ONNX model path |
| `TOONIX_MAX_UPLOAD_MB` / `TOONIX_MAX_PIXELS` | `60` / `150000000` | reject oversized uploads with a clear 413/400 |
| `TOONIX_MAX_BATCH_PAGES` | `0` | maximum images in one chapter (0 = no limit) |
| `TOONIX_MAX_BATCH_UPLOAD_MB` | `0` | maximum combined upload size for one chapter (0 = no limit) |
| `TOONIX_WORKERS` / `TOONIX_MAX_QUEUE` | `1` / `16` | parallel jobs / max active jobs (429 beyond) |
| `TOONIX_JOB_TTL_SECONDS` | `3600` | how long finished results are kept |
| `TOONIX_FRONTEND_DIR` | bundled `client/` | static frontend folder served at `/`; set to `off` to disable |
| `TOONIX_CORS_ORIGINS` | unset | comma-separated origins, only if the UI is on another origin |
| `TOONIX_DEVICE` | `auto` | `auto` (GPU when available), `cuda`, or `cpu` |
| `TOONIX_OPEN_BROWSER` | unset | `1` opens the editor in the browser when the server is ready (set by the start scripts) |
| `TOONIX_LOG_LEVEL` | `INFO` | |

### Chapters of any size (AI cleaner)

There is no fixed number of pages: a chapter folder with 10, 1,000 or 5,000 images is sent in one go
(the server reads the upload form itself, without Starlette's default 1,000-file cap) and processed in order.

- **Memory is bounded by the work unit, not by the chapter size.** Pages are processed by one worker, in
  groups of neighbouring same-width pages joined up to 100 MP (`STITCH_PIXEL_BUDGET`); each group is freed
  before the next one is read. Uploaded pages wait on disk. The per-page limits (`TOONIX_MAX_UPLOAD_MB`,
  `TOONIX_MAX_PIXELS`) remain: they protect RAM against one gigantic image, not against many images.
- **Errors are per page.** A group that fails is retried page by page; a page that still fails keeps its
  original image and is listed (`errors[]` with `page`, `file`, `message`); the queue continues.
  "Retry failed pages" cleans only those pages again, one at a time, from their originals (undo works).
- **Progress:** `GET /api/batches/{id}?summary=1` returns only the counts (`total`, `succeeded`, `in_progress`,
  `queued`, `failed`, `progress`) for cheap polling; without `summary` the per-page list is included.
- **Cancel:** `DELETE /api/batches/{id}` stops after the current group (checked between pages and inside
  the cleaner).
- File names are zero-padded to the chapter size (`0001_…` past 999 pages) so the ZIP stays in page order.
- `TOONIX_MAX_BATCH_PAGES` / `TOONIX_MAX_BATCH_UPLOAD_MB` can still set a cap for shared servers (0 = none).

## API

| Method & path | Purpose |
|---|---|
| `GET /api/health` | liveness |
| `GET /api/capabilities` | which detector/inpaint engines are available + limits |
| `POST /api/jobs` | multipart: `image` (required), `mask` (optional, white = clean), `auto_detect`, `clean_free_text`, `engine` (`auto`/`lama`/`opencv`), `min_confidence`, `dilate_px`, `margin_px` → `202 {job}` |
| `POST /api/batches` | multipart: repeated `files` images (no limit by default), plus the same detection options → `202 {batch}` |
| `GET /api/batches/{id}` | chapter status, page progress, and any page-level failures |
| `GET /api/batches/{id}/pages/{page_number}` | preview a cleaned page; add `?original=true` to retrieve its source page |
| `GET /api/batches/{id}/result` | ZIP of cleaned pages, unchanged originals for pages that failed, and `report.json` |
| `POST /api/batches/{id}/pages/{page_number}/restore` | JSON `{"strokes": [{"size": px, "points": [[x, y], ...]}]}` in image pixels: copies the original pixels back under the strokes, saves the page and rebuilds the chapter ZIP |
| `POST /api/batches/{id}/pages/{page_number}/reconstruct` | same body: local AI (LaMa) regenerates only the painted area (objects, watermarks, leftovers), saves the page and rebuilds the ZIP |
| `POST /api/batches/{id}/pages/{page_number}/undo` | puts back the version before the last restore/reconstruct (up to 20 steps per page) |
| `DELETE /api/batches/{id}` | cancel a running chapter |
| `GET /api/jobs/{id}` | `{status: queued/running/done/failed/cancelled, progress 0..1, message, stats, error}` |
| `GET /api/jobs/{id}/{original\|result\|mask}` | image bytes (`result`/`mask` only when `done`) |
| `DELETE /api/jobs/{id}` | cancel, and delete files once finished |
| `POST /api/clean` | same inputs, returns the cleaned PNG directly (stats in `X-Toonix-Stats`) |
| `POST /api/batches/{id}/autopilot` | JSON `{"engine", "source"?, "target"?, "restart"?}`: translate, clean, place and letter the whole chapter in the background; starting again resumes |
| `GET /api/batches/{id}/autopilot` | AutoPilot state per page and step; when finished, `inspection` (Page Inspector: `critical`/`attention`/`warning`/`approved` per page, `to_review`) |
| `POST /api/batches/{id}/autopilot/cancel` | stop AutoPilot |
| `POST /api/batches/{id}/autopilot/review` | JSON `{"page", "reviewed"?}`: a human checked the page; it leaves `to_review` (kept with the project; 409 while running; a page run again loses the mark) |
| `GET`/`PUT /api/batches/{id}/typeset` | the chapter's text boxes (`scan/typeset.json`); PUT with `baseSavedAt` answers `409 conflict` if AutoPilot changed them |
| `POST /api/batches/{id}/typeset/apply` | JSON `{"pages"?: [n]}`: letter pages on the server from the text boxes |
| `POST /api/projects/{id}/series` | JSON `{"series"}` (`""` removes it): projects of the same series (case ignored) reuse each other's approved Translation Memory lines; the project's own line wins; kept in `.wcu` and on Duplicate. With an AI engine (`api:*`), approved lines of the project/series that share words with the lines being translated go to the model as `approved_examples` (reference for names and terms). The chapter glossary is completed with the terms saved in the other projects of the series (the chapter's own term wins) |
| `GET /api/mobile`, `POST /api/mobile/enable` `{"hours"}`, `POST /api/mobile/disable` | phone access on the home network (off by default, HTTP, pairing link with a secret kept only in memory, turns off after 1-12 h; from the phone: no diagnostics and no changes to settings, keys, updates, store, plugins, fonts or models). `GET /api/mobile/qr.svg`: QR code of the pairing link. This computer only |
| `GET /api/translation-memory?project=&target=&q=` | learned lines; `PATCH /api/translation-memory/{id}` `{translation?, approved?}`; `DELETE` removes |

Errors always look like `{"error": {"code", "message", "details", "request_id"}}` with a matching HTTP status
(`invalid_image`, `payload_too_large`, `model_unavailable`, `queue_full`, `job_not_found`, ...).

## Frontend

The bundled TOONIX editor opens at `http://127.0.0.1:5000/` when the server starts. It includes a tall-page preview,
zoom and pan, manual brush and eraser masks, an **AI reconstruct** brush (local LaMa removes anything you paint), an **Eyedropper**
(copies a pixel's #hex), tools that toggle off with a second click, a **Repair** brush that paints the original pixels back wherever the cleaner
made a mistake (kept in the exported PNG, and saved into the chapter ZIP from chapter review), speech-balloon detection
and inpainting options, job progress and cancellation, PNG exports, and chapter-folder import with ZIP export. Choose a folder containing any number of PNG, JPG,
WEBP, or BMP pages, or drop a folder onto the editor; pages are sorted naturally and processed one at a time. This
keeps image-model memory use bounded. After processing, review pages in the editor with Previous/Next, toggle
between the original and cleaned page, open both side by side, or read all pages in upload order as one continuous
chapter preview (**Read chapter** shows a floating palette with Repair, AI reconstruct, Eyedropper, Undo and Save that work
directly on the pages); pages that fail cleanup appear as their originals. Choose to download the ZIP only after review;
the ZIP is fetched only on request. The preview is
capped to keep browser canvas memory predictable; a manual mask
is resized to the source dimensions by the API before cleaning.

**Chapter tools** (Read chapter and Side by side palette):

| Key | Tool |
| --- | --- |
| `H` | Hand: drag to scroll (also with no tool, or the middle mouse button) |
| `R` | Repair: paint the original pixels back; Save writes them into the chapter |
| `A` | AI reconstruct brush (local LaMa) |
| `L` | AI lasso: draw around a watermark/object, the AI regenerates the inside |
| `D` | Paint colour: fill leftovers on flat balloons with one colour, no AI; `Alt`+click picks the colour |
| `I` | Eyedropper (also sets the paint colour) |
| `Shift`+click | Straight line from the previous click (Repair, AI, Paint) |
| `Ctrl+Z` / `Ctrl+Shift+Z` (`Ctrl+Y`) | Undo / redo the page edits saved on the server |

**Workspaces** (switcher in the top bar, `Alt+1/2/3`):

| Workspace | Screen | Cleaning AI | Plugin (e.g. Translation) |
| --- | --- | --- | --- |
| Cleaner | cleaner only | runs | stopped |
| Plugins | plugin area only | **paused** | selected plugin runs |
| Side by side | cleaner 50% · plugin 50% | runs | selected plugin runs |

On the Plugins screen automatic cleaning stops at its next checkpoint (next detector tile or balloon region,
usually under a second) and uses no CPU until you leave it. The pause is a renewable 90 s lease
(`POST /api/cleaning/pause`, `/api/cleaning/resume`), so a closed browser can never leave cleaning stuck.
**← Cleaner tools** (left of the plugin tabs, or `Alt+1`) always returns to the cleaner.

**Settings** (gear at the far right of the top bar; Esc or *← Cleaner tools* returns): one tab for everything that costs resources.

| Section | Option | Default |
| --- | --- | --- |
| Cleaner images | Cleaner loads only original pages while a plugin is open | on |
| Viewer | Hide the page controls when clicking beside the page (fade out; click again or Esc) | on |
| Plugins | Scope (All pages / Settings tab only) and permissions per plugin | official: all asked; sideloaded: none |
| Performance | Processing speed (Eco / Balanced / Fast) · free AI models when idle (never…30 min) · free now | Balanced · 5 min |
| Background work | Live memory indicator (polls every 20 s) | off |
| Background work | Pre-detect balloons of every page (Translation) | off: on demand |
| Background work | Request log (one log line per HTTP request; errors always logged) | off |
| Plugins · developer | Allow sideloaded plugins | off |

Browser options are stored in `localStorage`, server options in `data/app-settings.json` (`GET/POST /api/settings`).

**Store** (top bar): official plugins only (`store/catalog.json`, publisher policy in `toonix/store/`). The official
Translation plugin is listed there. Opening the Store or Settings stops the open plugin; a running cleanup continues.

**Plugins**: the translator is an official Store plugin (source `store/plugins/translation/`, package `store/packages/`); install it from *Store* or the button in the empty Plugins area. new plugins come from the Store; *Manage plugins*
enables/disables and removes them. Zip/folder plugins need *Settings → Allow sideloaded plugins*. How to write one: `docs/plugins.md`,
example: `examples/plugins/page-notes/`.

**AI tools stay ready**: LaMa takes 20–30 s to load after the idle release. Selecting *AI reconstruct* or *Lasso* now
starts that load immediately and keeps the model loaded while the tool stays selected (renewed lease, expires on its
own), so every stroke runs in ~2 s; *Free memory now* still frees it at once.

**OCR review → OK** (Translation plugin → *OCR*): 1 · *Edit boxes* shows the AI boxes on the page (drag to move, corners
to resize, × to delete, *+ Box* to draw one; a changed box is read again). 2 · fix the text of any line. 3 · *OK · translate
this page*: only now the reviewed lines go to the translation step and are placed as text boxes in the editor at the
reviewed positions (no machine-translation engine is bundled: you type the translation over them, then Apply).

**Download** (Translation header): *Download page* saves the page in view (cleaned + your text) as PNG; *Download all*
saves every finished page in a ZIP. Pending text is applied first.

**OCR** (Translation plugin → *OCR* tab): the original text of the page in view, one line per balloon in reading
order, next to the image: copy a line, the page, the page as a script block, or *Fill balloons* with the source text to
translate in place. Source *Cleaner* follows the page open in the cleaner and outlines the balloon on the cleaner's image (click a line to scroll to it); *View* follows the translation view. Hovering a line outlines its balloon. Engine: RapidOCR (PaddleOCR ONNX models in the `rapidocr`
wheel, no download); reads Latin/English and Chinese text.

**Translation** (Plugins → Translation): load a translation script (`.txt`) and click **Auto-place**: each line goes into the
detected balloons in reading order, sized automatically to fit the free space inside the balloon. Or click any
balloon and type. Each text box can be moved, resized and styled (font, size or auto-fit, bold, italic, UPPERCASE,
colour, outline). **Script template** downloads an empty script with one `-` per detected balloon for translators.
Script format (compatible with Manga Cleaner / Manga Translate Studio):

```text
<translation>
Image 1 [001.png]
- First balloon
- Second balloon//with a manual line break
-                (empty: leave this balloon blank)
</translation>
```

Text is drawn in the browser and saved into the pages (ZIP and strips include it). The server keeps a text-free
copy of each page, so applying a corrected translation replaces the old text instead of stacking it, and repairs
made afterwards are kept. Text boxes are remembered in this browser while the chapter is open. Bundled fonts:
eight free comic/manga lettering fonts (see `docs/model-licenses.md`); **+ Font** imports your own `.ttf/.otf`
(e.g. scanlation fonts), kept in the browser. **Read Chapter** (translation screen) shows the final pages without
editing outlines; **Page size** sliders on both screens resize the pages. Entering the Cleaner (or Side by side)
shows every chapter page **original** by default; "Show cleaned" switches back (nothing is discarded).

**Export as long strips** joins the reviewed chapter into tall images (lossless PNG or JPG 100% 4:4:4): a fixed number
of pages per strip, N strips for the whole chapter, or a maximum height. Pages are streamed one at a time, so memory
stays bounded even on 100-page chapters. The ZIP includes `stitch.json` with the pages of each strip.
API: `GET /api/batches/{id}/stitched?mode=pages|files|height&value=10&max_height=0&format=png|jpg`.

**Processing speed** (left panel): *Eco* (low priority, a quarter of the CPU), *Balanced* (default) or *Fast*
(two AI passes at once and small balloons batched together, about 20% faster; two CPU threads stay free).
AI models are freed from RAM after 5 idle minutes (`TOONIX_IDLE_UNLOAD_SECONDS`) and reload automatically.
**Layout** (top bar): interface size and panel widths; panel edges can also be dragged.

The detector uses comic page features rather than color thresholds, so rectangular, oval, jagged, solid-color, and
gradient balloons do not need separate color rules. It selects detected lettering inside speech balloons and skips
the model's free-text class. Inpainting fills the text area while keeping the balloon around it. Best results use the
local LaMa model; OpenCV is a lightweight fallback.

`client/toonix-api.js` is a dependency-free browser module that wraps the API (submit → poll → blobs, typed errors,
cancel via `AbortSignal`, a clear message when the server is unreachable). Typical use in your page:

```js
import { ToonixApi } from "/client/toonix-api.js";
const api = new ToonixApi();
const { resultBlob, maskBlob, stats } = await api.clean(file, { maskBlob: brushMask, onProgress: (p, m) => ... });
```

Set `TOONIX_FRONTEND_DIR` to another static folder to replace the bundled editor, or `off` to leave the API-only
server. The folder is served as static files, so Jinja tags (`{{ ... }}`, `{% ... %}`) left over from Flask templates
must be removed first. The editor calls `/api/jobs` for one page and `/api/batches` for chapters, reporting progress
and allowing cancellation without blocking the browser.

## Tests

```bash
pip install -e ".[dev]"
pytest -v
```

`tests/test_core.py` covers tiling, dedupe, masks, ROI grouping, decoding errors, manual-only mode, OCR failure,
LaMa→OpenCV fallback and cancellation, using a fake detector (no model downloads). `tests/test_api.py` covers the HTTP
lifecycle and the error envelope.

## Layout

```
toonix/
  config.py  errors.py  logging_setup.py  __main__.py  setup_models.py
  gpu_check.py
  core/   imageio.py  detector.py  mask.py  inpaint.py  pipeline.py  factory.py  restore.py  runtime.py
  core/   strokes.py
  api/    app.py  jobs.py  batches.py  page_tools.py
client/index.html  client/toonix-api.js
client/modules/  eyedropper.js  reconstruct.js  reader-tools.js
tests/
```

## Troubleshooting

* **`Could not bind 127.0.0.1:5000`**: another program (e.g. the old Flask app) is using it. Stop it or set `TOONIX_PORT`.
* **Speech-bubble model unavailable**: automatic cleanup needs a one-time 11 MB model download; set `TOONIX_BUBBLE_MODEL`
  to an existing compatible model file if the computer is offline.
* **`model_unavailable` for `engine=lama`**: the ONNX file isn't at `TOONIX_LAMA_MODEL`. Use `engine=auto` to fall back.
* **Windows `charmap` errors**: logging and `.env` reading are explicitly UTF-8.
* **Results look smeared on large bubbles**: LaMa runs at 512×512, so very large regions are downscaled. Lower
  `margin_px`, or clean large areas in several strokes.

## Known limitations

* The detector can miss very stylised hand-painted sound effects (e.g. brush-stroke SFX that look like part of the
  art) or mistake a region; review results on unfamiliar artwork. Paint missed areas with the Brush and clean again.
  The single-page brush can correct missed areas, and the Repair brush (single page or chapter review) restores
  areas that were cleaned by mistake.
* Jobs live in memory/on disk of one process and are lost on restart (by design for a local tool).
* This replaces the processing and API layers only. Old OCR engines (Paddle, Tesseract), the Flask editor backend
  (Editor Pro, port 5002) and the launcher/updater are not ported.
