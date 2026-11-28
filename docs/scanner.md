# Region scanner (shared by cleaning and translation)

One detection per page. Cleaning and translation work on the same **regions**.

```
upload ─► detector (RT-DETR ONNX, already used for cleaning) ─► scanner.regions_from_boxes
             │                                                      │
             ├─ cleaning mask (unchanged)                           └─ <batch>/scan/NNN.json
             │                                                           │
             └─ "Scan only, clean later": nothing cleaned yet            ├─ text-areas / OCR / translation
                                                                         └─ clean per region (same mask)
```

## Region

| Field | Meaning |
|---|---|
| `id` | unique (`r` + 8 hex), kept across rescans |
| `kind` | `speech`, `thought`, `narration`, `free` (editable; `detected_kind` keeps the guess) |
| `box`, `contour` | balloon outline (bbox + polygon ≤ 64 points) |
| `text_box`, `text_boxes` | lettering: OCR reads `text_box`, cleaning masks `text_boxes` |
| `area` | rectangle inside the balloon where the translation is placed |
| `text`, `ocr_confidence`, `translation`, `lang`, `engine` | OCR + translation |
| `clean` | `cleaned`, `pending`, `skipped` |
| `translate` | `none`, `read`, `translated`, `edited`, `failed` |
| `source` | `auto` or `manual`; `edited` when the user moved the box |

## How shapes and kinds are found (no extra model)

The detector already returns balloon boxes (class 0) next to the text. Before this change they were dropped
after matching; now `TextBox.bubble` keeps them. Inside that box, `scanner.balloon_shape` samples the fill
colour on a ring around the lettering, keeps the connected area of that colour, and fills the holes left by
the text. The result is the balloon outline. If the ring is textured (std > 14) there is no balloon, and the
region is `free`.

`classify_shape`:
- **narration**: rectangularity ≥ 0.9 and ≤ 6 polygon vertices.
- **thought**: ≥ 6 convexity dents **and** < 25 % straight outline. Clouds are round bumps; jagged shout
  balloons are straight segments. Measured: synthetic cloud 0.07, real jagged balloons 0.47–0.70.
- **speech**: everything else.

YOLO/SAM were not added: the existing detector already finds the balloons, and SAM (375 MB – 2.5 GB) would
only refine an outline that OpenCV gets in a few ms.

Measured on the user's chapter (800 px wide pages, CPU): detection ~140 ms per page, shapes 1–20 ms per page.

## API (`toonix/api/scanner.py`, API_LEVEL 8)

- `GET  /api/batches/{id}/pages/{n}/regions`: scans once if the page has no scan yet (old projects).
- `POST .../pages/{n}/scan`: rescan. Manual and user-edited regions win. Automatic regions that match an old
  one (IoU ≥ 0.6) keep its id, texts and states.
- `POST /api/batches/{id}/scan` `{pages?, force?}`: batch scan.
- `GET /api/batches/{id}/regions/summary`: per-page counts.
- Region editing:
  - `POST .../regions` `{box, kind?}` adds a region;
  - `PATCH .../regions/{rid}` `{box?, kind?, text?, translation?, clean?}` edits it;
  - `DELETE .../regions/{rid}` removes it.
- Work on regions:
  - `POST .../regions/ocr` `{ids?, force?}`;
  - `POST .../regions/translate` `{ids?, engine, source, target, context}` (OCRs unread regions first);
  - `POST .../regions/clean` `{ids?}` (default: pending). Uses the same ink mask as automatic cleaning, built
    on the original lettering and applied to the current page through `edit_page`, so it can be undone.
- The old `text-areas` and `ocr` endpoints now read the regions (no second detection).
- `/api/batches` accepts `scan_only=true`.

Regions are saved with projects (`scan/` folder inside the `.wcu`).

## UI

- Cleaner: **Scan only, clean later** switch.
- Plugins → Translation → **Regions** tab:
  - regions drawn on the page (colour by kind) and selectable there;
  - one row per region: id, kind, coordinates, clean/translation state, translation and original (both
    editable), OCR / ↻ Tr / Clean / Skip / Copy / ×;
  - Edit boxes / + Region, Scan again;
  - Chapter: translate / Chapter: clean.

## Limits

- Kinds are a guess from the outline; the user can change them.
- A balloon cut by the page edge usually has no detector balloon box, so it comes out as `free`
  (it is still cleaned and translated).
