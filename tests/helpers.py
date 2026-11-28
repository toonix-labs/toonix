import cv2
import numpy as np

from toonix.core.detector import TextBox


def make_page(h=600, w=400):
    """Smooth gradient background with black lettering inside (100,200)-(300,260)."""
    col = np.linspace(180, 220, w, dtype=np.uint8)
    img = np.tile(col, (h, 1))
    img = np.dstack([img, img, img]).copy()
    cv2.putText(img, "TEXT", (110, 250), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 0, 0), 4, cv2.LINE_AA)
    return img


def text_box(x0=100, y0=200, x1=300, y1=260, conf=0.9):
    poly = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.int32)
    return TextBox(poly, "TEXT", conf)


class FakeDetector:
    name = "fake"

    def __init__(self, boxes=None, fail=False):
        self.boxes = boxes if boxes is not None else [text_box()]
        self.fail = fail

    def detect(self, image):
        if self.fail:
            raise RuntimeError("boom")
        h = image.shape[0]
        return [b for b in self.boxes if b.bbox[1] < h]
