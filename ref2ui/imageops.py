"""Bildoperationen: Lab-Farbraum, Delta E, Masken, Hintergrund-Platte."""
from __future__ import annotations

import numpy as np
import cv2


def to_float(im) -> np.ndarray:
    a = np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0
    return a


def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """rgb float 0..1 (H,W,3) -> Lab (CIE, D65)."""
    lab = cv2.cvtColor(np.clip(rgb, 0, 1).astype(np.float32), cv2.COLOR_RGB2LAB)
    return lab


def delta_e(a_lab: np.ndarray, b_lab: np.ndarray) -> np.ndarray:
    return np.sqrt(((a_lab - b_lab) ** 2).sum(-1))


def hex_of(rgb) -> str:
    r, g, b = [int(round(max(0, min(1, float(v))) * 255)) for v in rgb]
    return f"#{r:02X}{g:02X}{b:02X}"


def rgb_of(hexs: str) -> np.ndarray:
    return np.array([int(hexs[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.float32) / 255.0


def box_mask(shape, boxes, pad=0) -> np.ndarray:
    m = np.zeros(shape[:2], dtype=bool)
    H, W = shape[:2]
    for x, y, w, h in boxes:
        x0, y0 = max(0, int(x - pad)), max(0, int(y - pad))
        x1, y1 = min(W, int(x + w + pad)), min(H, int(y + h + pad))
        if x1 > x0 and y1 > y0:
            m[y0:y1, x0:x1] = True
    return m


def clip_box(box, W, H):
    x, y, w, h = [int(round(v)) for v in box]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + w), min(H, y + h)
    return x0, y0, max(x0, x1), max(y0, y1)


def background_plate(rgb: np.ndarray, ui_mask: np.ndarray, ignore_mask: np.ndarray) -> np.ndarray:
    """Hintergrund ohne UI: UI- und Störflächen per Inpainting (Telea) aus der Umgebung auffüllen.

    Nur intern als Messhintergrund für Farbmessung und Diff-Schleife; wird nie exportiert.
    """
    m = (ui_mask | ignore_mask).astype(np.uint8) * 255
    m = cv2.dilate(m, np.ones((9, 9), np.uint8))
    # in halber Auflösung inpainten (grosse Flächen), dann hochskalieren und nur in der Maske einsetzen
    H, W = m.shape
    small = cv2.resize((rgb * 255).astype(np.uint8), (W // 2, H // 2), interpolation=cv2.INTER_AREA)
    ms = cv2.resize(m, (W // 2, H // 2), interpolation=cv2.INTER_NEAREST)
    filled = cv2.inpaint(small, ms, 12, cv2.INPAINT_TELEA)
    filled = cv2.GaussianBlur(filled, (0, 0), 6)
    up = cv2.resize(filled, (W, H), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255.0
    out = rgb.copy()
    mm = m > 0
    out[mm] = up[mm]
    return out


def color_field(rgb: np.ndarray, grid=(32, 18)) -> np.ndarray:
    """Niederfrequentes Farbfeld (Verlauf) eines Bildes: nur Farbverteilung, keine Motive."""
    small = cv2.resize(rgb, grid, interpolation=cv2.INTER_AREA)
    return small
