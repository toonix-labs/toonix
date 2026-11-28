"""Server-side lettering (toonix/core/text_render.py) and POST /api/batches/{id}/typeset/apply."""
import numpy as np

from .test_scanner import run_batch, setup  # noqa: F401  (setup = shared fixture)

from toonix.core.text_render import font_file, layout_text, render_layer, DEFAULT_STYLE


def test_autofit_wraps_and_stays_inside_the_box():
    box = {"id": "b1", "text": "Onde está a minha espada? Precisamos ir agora!", "x": 40, "y": 60, "w": 200, "h": 120}
    size, lines, fits = layout_text(box, dict(DEFAULT_STYLE))
    assert fits and len(lines) > 1 and 6 <= size <= DEFAULT_STYLE["size"]
    layer, report = render_layer(400, 300, [box], {})
    assert layer.shape == (300, 400, 4) and report == {"boxes": 1, "overflow": [], "missing": []}
    ys, xs = np.nonzero(layer[:, :, 3])
    assert len(xs) and xs.min() >= 40 and xs.max() < 240 and ys.min() >= 60 and ys.max() < 180
    assert layer[ys, xs, :3].max() < 60                    # dark text (#111111), BGR order, no stray colour


def test_overflow_unknown_font_stroke_and_empty_boxes():
    tiny = {"id": "t", "text": "Uma frase longa demais para caber aqui", "x": 0, "y": 0, "w": 20, "h": 8}
    blank = {"id": "e", "text": "   ", "x": 0, "y": 0, "w": 50, "h": 50}
    stroked = {"id": "s", "text": "BAM", "x": 100, "y": 100, "w": 120, "h": 60,
               "style": {"font": "CC Wild Words", "strokeWidth": 3, "stroke": "#ff0000"}}
    layer, report = render_layer(300, 200, [tiny, blank, stroked], {})
    assert report["overflow"] == ["t"] and report["missing"] == ["CC Wild Words"] and report["boxes"] == 2
    red = (layer[:, :, 2] > 200) & (layer[:, :, 0] < 60) & (layer[:, :, 3] > 200)
    assert red[100:160, 100:220].any()                     # the red outline is drawn under the text
    assert font_file("Bangers", True)[1] is True and font_file("Comic Neue", True)[1] is False


def test_apply_letters_pages_and_updates_the_doc(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    before = c.get(f"/api/batches/{bid}/pages/1").content
    doc = {"pages": {"1": {"boxes": [{"id": "b1", "text": "OLÁ!", "x": 5, "y": 5, "w": 60, "h": 30}],
                           "applied": False, "dirty": True}}, "style": {"color": "#ff0000"}, "savedAt": 1}
    c.put(f"/api/batches/{bid}/typeset", json=doc)
    assert c.post(f"/api/batches/{bid}/typeset/apply", json={"pages": "1"}).status_code == 422
    out = c.post(f"/api/batches/{bid}/typeset/apply", json={}).json()
    assert out["applied"] == 1 and out["pages"][0]["page"] == 1 and out["pages"][0]["overflow"] == []
    assert c.get(f"/api/batches/{bid}/pages/1").content != before
    saved = c.get(f"/api/batches/{bid}/typeset").json()["doc"]
    assert saved["pages"]["1"]["applied"] is True and saved["pages"]["1"]["dirty"] is False and saved["savedAt"] > 1
    assert c.post(f"/api/batches/{bid}/typeset/apply", json={}).json()["applied"] == 0     # nothing dirty left
    saved["pages"]["1"].update(boxes=[], dirty=True)                                      # text removed -> lettering gone
    c.put(f"/api/batches/{bid}/typeset", json=saved)
    c.post(f"/api/batches/{bid}/typeset/apply", json={})
    assert c.get(f"/api/batches/{bid}/typeset").json()["doc"]["pages"]["1"]["applied"] is False


def test_imported_fonts_live_on_the_server_too(setup):
    """A font imported in the browser is uploaded, so AutoPilot letters with it instead of the default."""
    from pathlib import Path
    from toonix.core import text_render
    c, det, reads = setup
    ttf = (Path(text_render.FONTS_DIR) / "Bangers-Regular.ttf").read_bytes()
    assert c.put("/api/fonts/CC Wild Words", content=b"not a font").status_code == 422
    assert c.put("/api/fonts/CC Wild Words", content=ttf).json() == {"family": "CC Wild Words", "saved": True}
    assert c.get("/api/fonts").json()["fonts"] == ["CC Wild Words"]
    box = {"id": "s", "text": "BAM", "x": 10, "y": 10, "w": 200, "h": 80, "style": {"font": "CC Wild Words"}}
    _, report = render_layer(300, 120, [box], {})
    assert report["missing"] == [] and font_file("CC Wild Words", False)[0].name == "CC Wild Words.font"
    assert c.put("/api/fonts/..%2F..%2Fevil", content=ttf).status_code in (200, 404, 422)   # never outside fonts/
    assert not any(p.name == "evil.font" for p in Path(text_render.USER_FONTS_DIR).parent.glob("**/evil.font")
                   if p.parent != Path(text_render.USER_FONTS_DIR))
    assert c.delete("/api/fonts/CC Wild Words").json()["deleted"] is True
    assert render_layer(300, 120, [box], {})[1]["missing"] == ["CC Wild Words"]
    assert c.delete("/api/fonts/CC Wild Words").status_code == 404


def test_italic_is_slanted_like_the_browser():
    box = {"id": "i", "text": "IIII", "x": 20, "y": 20, "w": 260, "h": 80}
    straight, _ = render_layer(300, 120, [box], {"autoFit": False, "size": 60})
    slanted, _ = render_layer(300, 120, [box], {"autoFit": False, "size": 60, "italic": True})

    def lean(layer):                     # mean x of ink in the top quarter minus the bottom quarter
        ys, xs = np.nonzero(layer[:, :, 3] > 128)
        top, bottom = ys < np.percentile(ys, 25), ys > np.percentile(ys, 75)
        return xs[top].mean() - xs[bottom].mean()
    assert abs(lean(straight)) < 2 and lean(slanted) > 5          # top leans right, as an oblique does


def test_box_crossing_the_seam_is_split_between_the_two_pages(setup):
    """A box of page 1 that passes its bottom edge letters the top of page 2 too (one chapter strip), each file
    keeps its size, and moving the box back re-letters page 2 without the old text."""
    import cv2
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    page = lambda n: cv2.imdecode(np.frombuffer(c.get(f"/api/batches/{bid}/pages/{n}").content, np.uint8), cv2.IMREAD_COLOR)
    clean1, clean2 = page(1), page(2)
    h = clean1.shape[0]
    box = {"id": "b1", "text": "TEXTO NA DIVISÃO", "x": 20, "y": h - 40, "w": 300, "h": 80, "style": {"autoFit": True}}
    doc = {"pages": {"1": {"boxes": [box], "applied": False, "dirty": True}}, "style": {}, "savedAt": 1}
    c.put(f"/api/batches/{bid}/typeset", json=doc)
    out = c.post(f"/api/batches/{bid}/typeset/apply", json={}).json()
    assert sorted(p["page"] for p in out["pages"]) == [1, 2]
    p1, p2 = page(1), page(2)
    assert p1.shape == clean1.shape and p2.shape == clean2.shape                    # sizes kept
    rows1 = np.nonzero((np.abs(p1.astype(int) - clean1).sum(2) > 60).any(1))[0]
    rows2 = np.nonzero((np.abs(p2.astype(int) - clean2).sum(2) > 60).any(1))[0]
    assert len(rows1) and rows1.min() >= h - 40                                      # page 1: only its bottom
    assert len(rows2) and rows2.max() < 40                                           # page 2: only its top
    saved = c.get(f"/api/batches/{bid}/typeset").json()["doc"]
    assert saved["pages"]["2"]["spillFrom"] == [1]
    saved["pages"]["1"]["boxes"][0]["y"] = 100                                     # moved away from the seam
    saved["pages"]["1"]["dirty"] = True
    c.put(f"/api/batches/{bid}/typeset", json=saved)
    out = c.post(f"/api/batches/{bid}/typeset/apply", json={}).json()
    assert sorted(p["page"] for p in out["pages"]) == [1, 2]                        # page 2 re-lettered too
    assert np.array_equal(page(2), clean2)                                           # no leftover text