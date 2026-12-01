"""
masks.py - Masks: choke/spread, sticker shape, cut contour (vector).
All distances in mm, converted using DPI.
"""
import numpy as np
import cv2
from typing import List


def mm_to_px(mm: float, dpi: int) -> float:
    return float(mm) / 25.4 * dpi


def _disk(r: int) -> np.ndarray:
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def apply_choke(mask: np.ndarray, choke_mm: float, dpi: int) -> np.ndarray:
    """Choke with exact distance (distance transform, not a square kernel)."""
    r = mm_to_px(choke_mm, dpi)
    if r <= 0.25:
        return mask.astype(bool)
    m = mask.astype(np.uint8)
    m = np.pad(m, 1)  # image edges count as a boundary
    d = cv2.distanceTransform(m, cv2.DIST_L2, 5)[1:-1, 1:-1]
    return d > r


def apply_spread(mask: np.ndarray, spread_mm: float, dpi: int) -> np.ndarray:
    r = mm_to_px(spread_mm, dpi)
    if r <= 0.25:
        return mask.astype(bool)
    inv = (~mask.astype(bool)).astype(np.uint8)
    d = cv2.distanceTransform(inv, cv2.DIST_L2, 5)
    return d <= r


def fill_holes(mask: np.ndarray) -> np.ndarray:
    m = mask.astype(np.uint8)
    h, w = m.shape
    ff = np.pad(m, 1).copy()
    cv2.floodFill(ff, None, (0, 0), 2)
    outside = ff[1:-1, 1:-1] == 2
    return ~outside


def remove_specks(mask: np.ndarray, min_area_mm2: float, dpi: int) -> np.ndarray:
    """Removes islands smaller than min_area (noise, isolated dots)."""
    if min_area_mm2 <= 0:
        return mask
    min_px = min_area_mm2 * (dpi / 25.4) ** 2
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    keep = np.zeros(n, bool)
    keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= min_px
    return keep[lab]


def sticker_shape(alpha: np.ndarray, border_mm: float, dpi: int,
                  smooth_mm: float = 1.0, threshold: float = 0.05) -> np.ndarray:
    """
    Sticker shape: outline around the design, without holes,
    with rounded recesses (closing) so it cuts cleanly.
    The image must have a margin >= border_mm (see pipeline).
    """
    m = alpha > threshold
    if not m.any():
        return m
    m = fill_holes(m)
    grown = apply_spread(m, border_mm, dpi)
    if smooth_mm > 0:
        r = max(1, int(round(mm_to_px(smooth_mm, dpi))))
        grown = cv2.morphologyEx(grown.astype(np.uint8), cv2.MORPH_CLOSE, _disk(r)) > 0
        grown = cv2.GaussianBlur(grown.astype(np.float32), (0, 0), r / 2) > 0.5
    # keep only the largest connected piece + anything else that is large
    n, lab, stats, _ = cv2.connectedComponentsWithStats(grown.astype(np.uint8), connectivity=8)
    if n > 2:
        areas = stats[1:, cv2.CC_STAT_AREA]
        keep = np.zeros(n, bool)
        keep[1:] = areas >= areas.max() * 0.02
        grown = keep[lab]
    return fill_holes(grown)


def contour_paths(mask: np.ndarray, dpi: int, simplify_mm: float = 0.05) -> List[np.ndarray]:
    """
    Vector contours (for CutContour). Returns a list of [N, 2] points in mm,
    origin top-left (y pointing down).
    """
    m = mask.astype(np.uint8)
    contours, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    eps = mm_to_px(simplify_mm, dpi)
    out = []
    for c in contours:
        if len(c) < 8:
            continue
        c = cv2.approxPolyDP(c, eps, True) if eps > 0 else c
        pts = c.reshape(-1, 2).astype(np.float64) * 25.4 / dpi
        out.append(pts)
    return out
