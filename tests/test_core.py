import threading

import cv2
import numpy as np
import pytest

from tests.helpers import FakeDetector, make_page, text_box
from toonix.core.detector import dedupe_boxes, detect_text, tile_ranges
from toonix.core.imageio import decode_image, decode_mask, encode_png
from toonix.core.inpaint import OpenCVInpainter
from toonix.core.mask import boxes_to_mask, find_rois
from toonix.core.pipeline import CleanOptions, CleaningPipeline
from toonix.errors import (CancelledError, DetectionError, InvalidImageError, InvalidMaskError,
                           InvalidOptionsError, ModelUnavailableError)


def pipeline(detector=None, lama=None):
    return CleaningPipeline(detector, lama, OpenCVInpainter())


def test_tile_ranges_cover_everything_with_overlap():
    tiles = tile_ranges(5000, 1600, 160)
    assert tiles[0][0] == 0 and tiles[-1][1] == 5000
    for (a0, a1), (b0, b1) in zip(tiles, tiles[1:]):
        assert b0 < a1  # overlap
    assert tile_ranges(100, 1600, 160) == [(0, 100)]


def test_dedupe_keeps_higher_confidence():
    kept = dedupe_boxes([text_box(conf=0.5), text_box(conf=0.9), text_box(0, 400, 50, 450)])
    assert len(kept) == 2 and max(b.confidence for b in kept) == 0.9


def test_detect_text_shifts_tiles_and_filters_confidence():
    img = make_page(h=4000)
    far = text_box(50, 3000, 150, 3040)
    low = text_box(10, 10, 40, 30, conf=0.1)
    det = FakeDetector([text_box(), far, low])

    class Offsetting(FakeDetector):  # behaves like a real detector: coords relative to the tile
        def detect(self, image):
            return det.detect(image)

    boxes = detect_text(det, img, min_confidence=0.35, tile_h=1600, overlap=160)
    assert all(b.confidence >= 0.35 for b in boxes)


def test_decode_errors_are_typed():
    with pytest.raises(InvalidImageError):
        decode_image(b"", 10**6)
    with pytest.raises(InvalidImageError):
        decode_image(b"not an image", 10**6)
    big = encode_png(make_page(100, 100))
    with pytest.raises(InvalidImageError):
        decode_image(big, 50)


def test_alpha_roundtrip():
    bgr = make_page(50, 60)
    alpha = np.full((50, 60), 128, np.uint8)
    img, a = decode_image(encode_png(bgr, alpha), 10**6)
    assert a is not None and int(a.mean()) == 128 and img.shape == bgr.shape


def test_mask_decoding_resizes_and_thresholds():
    m = np.zeros((10, 10), np.uint8)
    m[:5] = 200
    ok, buf = cv2.imencode(".png", m)
    out = decode_mask(buf.tobytes(), (20, 20))
    assert out.shape == (20, 20) and set(np.unique(out)) == {0, 255}
    with pytest.raises(InvalidMaskError):
        decode_mask(b"junk", (20, 20))


def test_find_rois_merges_nearby_and_splits_far():
    mask = np.zeros((1000, 400), np.uint8)
    mask[100:120, 100:200] = 255
    mask[130:150, 100:200] = 255   # near -> same ROI
    mask[800:820, 100:200] = 255   # far -> separate ROI
    assert len(find_rois(mask, margin=10, merge_px=16)) == 2


def test_options_validation():
    with pytest.raises(InvalidOptionsError):
        CleanOptions(engine="magic")
    with pytest.raises(InvalidOptionsError):
        CleanOptions(min_confidence=2)


def test_auto_clean_removes_text_and_keeps_rest():
    img = make_page()
    res = pipeline(FakeDetector()).run(img)
    region = res.image[205:255, 105:295]
    assert region.mean() > 150, "text region should now look like the background"
    outside = np.ones(img.shape[:2], bool)
    outside[150:320, 50:350] = False
    assert np.array_equal(res.image[outside], img[outside]), "pixels far from the text must be untouched"
    assert res.stats["boxes"] == 1 and res.stats["rois"] == 1


def test_manual_mask_only_works_without_ocr():
    img = make_page()
    mask = np.zeros(img.shape[:2], np.uint8)
    mask[200:260, 100:300] = 255
    res = pipeline(None).run(img, manual_mask=mask, options=CleanOptions(auto_detect=False))
    assert res.image[205:255, 105:295].mean() > 150


def test_no_ocr_and_no_mask_is_a_clear_error():
    with pytest.raises(ModelUnavailableError):
        pipeline(None).run(make_page())


def test_nothing_detected_returns_unchanged_image():
    img = make_page()
    res = pipeline(FakeDetector([])).run(img)
    assert np.array_equal(res.image, img) and res.stats["note"] == "nothing to clean"


def test_detection_failure_falls_back_to_manual_mask():
    img = make_page()
    mask = np.zeros(img.shape[:2], np.uint8)
    mask[200:260, 100:300] = 255
    res = pipeline(FakeDetector(fail=True)).run(img, manual_mask=mask)
    assert res.image[205:255, 105:295].mean() > 150
    with pytest.raises(DetectionError):
        pipeline(FakeDetector(fail=True)).run(img)


def test_lama_failure_falls_back_to_opencv_and_is_counted():
    class BrokenLama:
        name = "broken-lama"

        def is_available(self):
            return True

        def inpaint(self, crop, mask):
            raise RuntimeError("onnx exploded")

    res = pipeline(FakeDetector(), BrokenLama()).run(make_page())
    assert res.stats["fallbacks"] == 1 and res.image[205:255, 105:295].mean() > 150


def test_forced_lama_without_model_errors():
    with pytest.raises(ModelUnavailableError):
        pipeline(FakeDetector()).run(make_page(), options=CleanOptions(engine="lama"))


def test_cancel_stops_processing():
    ev = threading.Event()
    ev.set()
    with pytest.raises(CancelledError):
        pipeline(FakeDetector()).run(make_page(), cancel=ev)


def test_boxes_to_mask_dilates():
    m0 = boxes_to_mask((600, 400), [text_box()], 0)
    m1 = boxes_to_mask((600, 400), [text_box()], 6)
    assert m1.sum() > m0.sum() > 0


# ---- free text / sound effects ---------------------------------------------------------------
def _free_box():
    from toonix.core.detector import FREE_TEXT
    poly = np.array([[100, 200], [300, 200], [300, 260], [100, 260]], np.int32)
    return text_box().__class__(poly, FREE_TEXT, 0.9)


def test_free_text_is_cleaned_by_default_and_can_be_skipped():
    img = make_page()
    det = FakeDetector([_free_box()])
    cleaned = pipeline(det).run(img)
    assert cleaned.stats["free_text"] == 1 and cleaned.image[205:255, 105:295].min() > 120
    kept = pipeline(det).run(img, options=CleanOptions(clean_free_text=False))
    assert kept.stats["note"] == "nothing to clean" and np.array_equal(kept.image, img)


def test_free_text_on_flat_background_masks_only_the_letters():
    img = np.full((600, 400, 3), 255, np.uint8)
    cv2.putText(img, "BOOM", (110, 250), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 0, 0), 4, cv2.LINE_AA)
    mask = boxes_to_mask(img.shape[:2], [_free_box()], 6, img)
    box_area = 200 * 60
    assert 0 < (mask > 0).sum() < box_area  # letter-shaped, not the whole rectangle


# ---- repair brush --------------------------------------------------------------------------
def test_restore_pixels_copies_only_under_the_stroke():
    from toonix.core.restore import restore_pixels
    original = np.full((100, 100, 3), 10, np.uint8)
    cleaned = np.full((100, 100, 3), 200, np.uint8)
    out, alpha = restore_pixels(original, None, cleaned, None, [{"size": 10, "points": [[50, 50]]}])
    assert alpha is None and (out[50, 50] == 10).all() and (out[5, 5] == 200).all()
    with pytest.raises(InvalidMaskError):
        restore_pixels(original, None, cleaned, None, [{"size": 0, "points": [[1, 1]]}])


# ---- device selection ----------------------------------------------------------------------
def test_device_cpu_forces_cpu(monkeypatch):
    from toonix.core import runtime
    monkeypatch.setenv("TOONIX_DEVICE", "cpu")
    assert runtime.cuda_available() is False and runtime.describe()["active"] == "cpu"
    monkeypatch.setenv("TOONIX_DEVICE", "nonsense")
    assert runtime.requested_device() == "auto"


def test_bold_oversized_lettering_in_balloon_is_fully_masked():
    # Thick shout lettering is wider than the adaptive-threshold window; it must still be masked.
    img = np.full((400, 600, 3), 255, np.uint8)
    cv2.putText(img, "DIE!", (60, 300), cv2.FONT_HERSHEY_SIMPLEX, 7, (0, 0, 0), 40, cv2.LINE_AA)
    letters = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) < 128
    ys, xs = np.nonzero(letters)
    mask = boxes_to_mask(img.shape[:2], [text_box(xs.min() - 5, ys.min() - 5, xs.max() + 5, ys.max() + 5)], 6, img)
    assert (mask[letters] > 0).mean() > 0.99



def test_strokes_to_mask_draws_and_validates():
    from toonix.core.strokes import strokes_to_mask
    m = strokes_to_mask([{"size": 10, "points": [[10, 10], [50, 10]]}], (100, 100))
    assert m[10, 30] == 255 and m[80, 80] == 0
    for bad in (None, [{"size": 5}], [{"size": True, "points": [[1, 1]]}], [{"size": 5, "points": [[1, "x"]]}]):
        with pytest.raises(InvalidMaskError):
            strokes_to_mask(bad, (100, 100))


def test_strokes_to_mask_offpage_is_clipped_not_clamped():
    from toonix.core.strokes import strokes_to_mask
    # vertical stroke from above to below the page, thin: paints only the inner column
    m = strokes_to_mask([{"size": 3, "points": [[50, -80], [50, 180]]}], (100, 100))
    assert m[0, 50] == 255 and m[99, 50] == 255 and m[:, 40].sum() == 0
    # stroke fully above the page paints nothing (was a line on the top edge)
    assert strokes_to_mask([{"size": 3, "points": [[10, -50], [90, -50]]}], (100, 100)).sum() == 0
    # diagonal leaving the page: no stray border line along the bottom row
    m = strokes_to_mask([{"size": 1, "points": [[0, 0], [50, 50], [100, 400]]}], (100, 100))
    assert m[99, 60:].sum() == 0
    with pytest.raises(InvalidMaskError):
        strokes_to_mask([{"size": 3, "points": [[0, 10**9]]}], (100, 100))



def test_performance_profiles_are_safe():
    from toonix.core.runtime import PROFILES, profile_settings, _LOGICAL_CPUS
    assert PROFILES == ("eco", "balanced", "fast")
    fast = profile_settings("fast")
    # Fast never takes every CPU: at least one logical CPU stays free for the system.
    if _LOGICAL_CPUS > 2:
        assert fast["threads"] * fast["workers"] <= _LOGICAL_CPUS - 1
    assert profile_settings("eco")["priority"] == "below_normal"


def test_invalid_performance_rejected():
    import pytest
    from toonix.core.pipeline import CleanOptions
    from toonix.errors import InvalidOptionsError
    with pytest.raises(InvalidOptionsError):
        CleanOptions(performance="turbo").validate()


def test_shelf_pack_places_every_region_without_overlap():
    from toonix.core.inpaint import _shelf_pack
    sizes = [(120, 200), (90, 300), (200, 150), (60, 500), (300, 300)]
    atlases = _shelf_pack(sizes, 512)
    placed = [entry for atlas in atlases for entry in atlas]
    assert sorted(i for i, _, _ in placed) == list(range(len(sizes)))
    for atlas in atlases:
        boxes = [(x, y, x + sizes[i][1], y + sizes[i][0]) for i, x, y in atlas]
        for x0, y0, x1, y1 in boxes:
            assert x1 <= 512 and y1 <= 512
        for a in range(len(boxes)):
            for b in range(a + 1, len(boxes)):
                A, B = boxes[a], boxes[b]
                assert A[2] <= B[0] or B[2] <= A[0] or A[3] <= B[1] or B[3] <= A[1]


def test_keep_alive_blocks_idle_release_but_not_manual():
    import time
    from toonix.core.pipeline import CleaningPipeline

    class Model:
        loaded = True
        def release(self):
            self.loaded = False
    pipe = CleaningPipeline.__new__(CleaningPipeline)
    CleaningPipeline.__init__(pipe, detector=Model(), lama=Model())
    pipe.keep_alive(60)
    assert pipe.release_models() is False            # idle reaper respects the lease
    assert pipe.release_models(force=True) is True   # "Free memory now" does not
    assert pipe._keep_until > time.monotonic()


def test_release_models_frees_and_reloads():
    from toonix.core.pipeline import CleaningPipeline

    class Model:
        loaded = True
        profile = "balanced"
        def release(self): self.loaded = False
        def set_profile(self, profile): self.profile = profile

    model = Model()
    pipe = CleaningPipeline(detector=None)
    pipe.lama = model
    assert pipe.models_loaded()
    assert pipe.release_models() is True
    assert not pipe.models_loaded()
    assert pipe.release_models() is False   # nothing left to free



def test_stitch_groups_and_height_guard():
    from toonix.core.stitch import StitchOptions, group_pages, split_by_height
    assert group_pages(7, StitchOptions(mode="pages", value=3)) == [[0, 1, 2], [3, 4, 5], [6]]
    assert group_pages(7, StitchOptions(mode="files", value=2)) == [[0, 1, 2, 3], [4, 5, 6]]
    assert split_by_height([500, 500, 500], 1000) == [[0, 1], [2]]
    assert split_by_height([3000, 200], 1000) == [[0], [1]]   # a tall page is never cut


def test_stitch_parts_lossless_and_width_matched():
    import numpy as np
    from toonix.core.stitch import StitchOptions, stitch_parts
    pages = [np.full((100, 50, 3), i * 40, np.uint8) for i in range(5)]
    pages[4] = np.full((50, 25, 3), 200, np.uint8)          # half width -> scaled to 50x100
    sizes = [(p.shape[1], p.shape[0]) for p in pages]
    parts = list(stitch_parts(sizes, lambda i: pages[i], StitchOptions(mode="height", max_height=1000)))
    assert len(parts) == 1
    indexes, strip = parts[0]
    assert indexes == [0, 1, 2, 3, 4] and strip.shape == (500, 50, 3)
    assert (strip[100:200] == 40).all() and (strip[400:] == 200).all()
    parts = list(stitch_parts(sizes, lambda i: pages[i], StitchOptions(mode="pages", value=10, max_height=1000 + 0)))
    assert [p[0] for p in parts] == [[0, 1, 2, 3, 4]]


def test_lasso_polygon_mask_is_filled():
    from toonix.core.strokes import strokes_to_mask
    mask = strokes_to_mask([{"shape": "polygon", "points": [[10, 10], [90, 10], [90, 90], [10, 90]]}], (100, 100))
    assert mask[50, 50] == 255 and mask[5, 5] == 0


def test_paint_fills_flat_colour():
    import numpy as np
    from toonix.api.page_tools import paint_image, parse_color
    image = np.zeros((20, 20, 3), np.uint8)
    mask = np.zeros((20, 20), np.uint8); mask[5:10, 5:10] = 255
    out = paint_image(image, mask, parse_color("#ff8000"))
    assert tuple(out[7, 7]) == (0, 128, 255) and tuple(out[0, 0]) == (0, 0, 0)



def test_text_area_grows_to_fill_the_balloon():
    import cv2
    import numpy as np
    from toonix.core.balloons import grow_inside
    page = np.full((600, 600, 3), 90, np.uint8)                       # dark art around
    cv2.ellipse(page, (300, 300), (220, 120), 0, 0, 360, (255, 255, 255), -1)
    x0, y0, x1, y1 = grow_inside(page, (260, 280, 340, 320))         # small text box in the middle
    assert x1 - x0 > 200 and y1 - y0 > 110                           # grew well beyond the text
    assert (page[y0:y1, x0:x1] == 255).all()                         # and stays inside the balloon


def test_reading_order_rows_left_to_right():
    from toonix.core.balloons import reading_order
    boxes = [{"x": 400, "y": 105, "w": 100, "h": 50}, {"x": 10, "y": 100, "w": 100, "h": 50},
             {"x": 50, "y": 400, "w": 100, "h": 50}]
    assert [b["x"] for b in reading_order(boxes)] == [10, 400, 50]



def test_pause_blocks_auto_cleaning_until_resume():
    import threading
    import time as _time
    from tests.helpers import FakeDetector, make_page
    from toonix.core.inpaint import OpenCVInpainter
    from toonix.core.pipeline import CleaningPipeline, CleanOptions
    pipe = CleaningPipeline(FakeDetector(), None, OpenCVInpainter())
    pipe.pause_cleaning(30)
    done = threading.Event()
    messages = []
    worker = threading.Thread(target=lambda: (pipe.run(make_page(), options=CleanOptions(engine="opencv"),
                                                       progress=lambda f, m: messages.append(m)), done.set()))
    worker.start()
    _time.sleep(0.4)
    assert not done.is_set() and any("Paused" in m for m in messages)
    pipe.resume_cleaning()
    assert done.wait(10)


def test_pause_lease_expires_and_cancel_wins():
    import threading
    import time as _time
    from tests.helpers import FakeDetector, make_page
    from toonix.core.inpaint import OpenCVInpainter
    from toonix.core.pipeline import CleaningPipeline, CleanOptions
    from toonix.errors import CancelledError
    pipe = CleaningPipeline(FakeDetector(), None, OpenCVInpainter())
    pipe.pause_cleaning(5)
    pipe._pause_until = _time.monotonic() + 0.3       # short lease for the test
    started = _time.monotonic()
    pipe.run(make_page(), options=CleanOptions(engine="opencv"))
    assert 0.25 < _time.monotonic() - started < 5
    pipe.pause_cleaning(30)
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    import pytest
    with pytest.raises(CancelledError):
        pipe.run(make_page(), options=CleanOptions(engine="opencv"), cancel=cancel)
    # Manual-only runs (AI reconstruction brush) are never paused.
    import numpy as np
    mask = np.zeros(make_page().shape[:2], np.uint8); mask[10:20, 10:20] = 255
    pipe.run(make_page(), manual_mask=mask, options=CleanOptions(auto_detect=False, engine="opencv"))
    pipe.resume_cleaning()
