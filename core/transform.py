"""
transform.py - Γεωμετρικοί μετασχηματισμοί.
"""
import numpy as np
import cv2
from typing import Optional, Tuple


def _resize(arr: np.ndarray, w: int, h: int) -> np.ndarray:
    w, h = max(1, int(w)), max(1, int(h))
    if (arr.shape[1], arr.shape[0]) == (w, h):
        return arr
    shrink = w < arr.shape[1]
    interp = cv2.INTER_AREA if shrink else cv2.INTER_LANCZOS4
    if arr.ndim == 3 and arr.shape[2] == 4:
        # premultiplied resize για σωστές άκρες
        a = arr[..., 3:4]
        pm = np.concatenate([arr[..., :3] * a, a], axis=2)
        out = cv2.resize(pm, (w, h), interpolation=interp)
        out = np.clip(out, 0, 1)
        aa = out[..., 3:4]
        rgb = np.where(aa > 1e-4, out[..., :3] / np.maximum(aa, 1e-4), 0)
        return np.concatenate([np.clip(rgb, 0, 1), aa], axis=2).astype(np.float32)
    return np.clip(cv2.resize(arr, (w, h), interpolation=interp), 0, 1).astype(np.float32)


def target_size_px(shape, width_cm: float, height_cm: float, dpi: int) -> Tuple[int, int]:
    h, w = shape[:2]
    px_cm = dpi / 2.54
    if width_cm and height_cm:
        s = min(width_cm * px_cm / w, height_cm * px_cm / h)
    elif width_cm:
        s = width_cm * px_cm / w
    elif height_cm:
        s = height_cm * px_cm / h
    else:
        return w, h
    return max(1, int(round(w * s))), max(1, int(round(h * s)))


def resize_to_cm(rgba: np.ndarray, width_cm: Optional[float] = None,
                 height_cm: Optional[float] = None, dpi: int = 300) -> np.ndarray:
    tw, th = target_size_px(rgba.shape, width_cm or 0, height_cm or 0, dpi)
    return _resize(rgba, tw, th)


def resize_to_pixels(arr: np.ndarray, width: int, height: int) -> np.ndarray:
    return _resize(arr, width, height)


def mirror_horizontal(arr: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(arr[:, ::-1])


def crop_to_content(rgba: np.ndarray, threshold: float = 0.02) -> np.ndarray:
    m = rgba[..., 3] > threshold
    if not m.any():
        return rgba
    ys, xs = np.where(m)
    return rgba[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def pad(arr: np.ndarray, px: int) -> np.ndarray:
    if px <= 0:
        return arr
    if arr.ndim == 3:
        return np.pad(arr, ((px, px), (px, px), (0, 0)))
    return np.pad(arr, ((px, px), (px, px)))
