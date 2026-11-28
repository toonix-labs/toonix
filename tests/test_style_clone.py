"""Toonix Style Clone (toonix/core/style_clone.py): colour, outline and size of the original lettering."""
import cv2
import numpy as np

from toonix.core.style_clone import estimate_style


def _page(bg, text_bgr, outline_bgr=None, scale=1.4, lines=("WHERE IS", "MY SWORD?")):
    img = np.full((260, 420, 3), bg, np.uint8)
    mask = np.zeros(img.shape[:2], np.uint8)
    for i, line in enumerate(lines):
        cv2.putText(mask, line, (30, 90 + i * 70), cv2.FONT_HERSHEY_SIMPLEX, scale, 255, 4, cv2.LINE_AA)
    if outline_bgr is not None:                     # outline = the letters grown by 3 px
        img[cv2.dilate(mask, np.ones((7, 7), np.uint8)) > 127] = outline_bgr
    a = (mask.astype(np.float32) / 255)[..., None]
    return (img * (1 - a) + np.array(text_bgr, np.float32) * a + 0.5).astype(np.uint8)


def _rgb(hexstr):
    return tuple(int(hexstr[i:i + 2], 16) for i in (1, 3, 5))


def _near(hexstr, rgb, tol=40):
    return all(abs(a - b) <= tol for a, b in zip(_rgb(hexstr), rgb))


def test_black_text_on_white_has_no_outline():
    s = estimate_style(_page((255, 255, 255), (0, 0, 0)), (10, 30, 410, 250))
    assert _near(s["color"], (0, 0, 0)) and "stroke" not in s          # anti-aliasing is not an outline


def test_coloured_text_keeps_its_colour():
    s = estimate_style(_page((245, 245, 245), (30, 30, 210)), (10, 30, 410, 250))   # red in BGR
    assert _near(s["color"], (210, 30, 30)) and "stroke" not in s


def test_white_text_with_black_outline_on_blue():
    s = estimate_style(_page((200, 120, 40), (255, 255, 255), outline_bgr=(0, 0, 0)), (10, 30, 410, 250))
    assert _near(s["color"], (255, 255, 255)) and _near(s["stroke"], (0, 0, 0)) and 2 <= s["strokeWidth"] <= 4    # drawn 3 px wide


def test_size_follows_the_original_line_height():
    small = estimate_style(_page((255, 255, 255), (0, 0, 0), scale=0.9), (10, 30, 410, 250))["size"]
    big = estimate_style(_page((255, 255, 255), (0, 0, 0), scale=1.8), (10, 30, 410, 250))["size"]
    assert 15 <= small < big <= 90 and big / small > 1.5


def test_empty_or_tiny_box_returns_nothing():
    assert estimate_style(np.full((100, 100, 3), 255, np.uint8), (10, 10, 90, 90)) == {}
    assert estimate_style(np.zeros((100, 100, 3), np.uint8), (10, 10, 13, 13)) == {}
