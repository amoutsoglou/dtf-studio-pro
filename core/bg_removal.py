"""
bg_removal.py - Removal of a solid-colour background.
Flood-fill from the edges + soft transition (color-to-alpha) at the boundary.
"""
import numpy as np
import cv2
from enum import Enum
from typing import Optional, Union

from core.i18n import tr


class BGMode(Enum):
    NONE = "none"
    AUTO = "auto"
    WHITE = "white"
    BLACK = "black"
    COLOR = "color"


def _parse_hex(hex_str: str) -> np.ndarray:
    hx = hex_str.lstrip("#")
    if len(hx) == 3:
        hx = "".join(c * 2 for c in hx)
    if len(hx) != 6:
        raise ValueError(tr("Invalid colour: {c}", c=hex_str))
    return np.array([int(hx[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], dtype=np.float32)


def _edge_connected(mask: np.ndarray) -> np.ndarray:
    n, labels = cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)
    if n <= 1:
        return np.zeros_like(mask, dtype=bool)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    edge = edge[edge != 0]
    return np.isin(labels, edge)


def remove_background(rgba: np.ndarray,
                      mode: Union[BGMode, str] = BGMode.AUTO,
                      tolerance: float = 0.12,
                      custom_color: Optional[str] = None,
                      feather_mm: float = 0.0,
                      dpi: int = 300) -> np.ndarray:
    mode = BGMode(mode) if isinstance(mode, str) else mode
    if mode == BGMode.NONE:
        return rgba
    rgb = rgba[..., :3]
    tol = max(1e-3, float(tolerance))
    if mode == BGMode.AUTO:
        # Dominant border colours (e.g. white background + black bars
        # touching the edges) - EVERYTHING reachable from the edges is removed.
        border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
        step = max(1, len(border) // 2000)
        samp = border[::step]
        centers, counts = [], []
        for px in samp:
            for i, c in enumerate(centers):
                if np.linalg.norm(px - c) < tol:
                    counts[i] += 1
                    centers[i] = c + (px - c) / counts[i]
                    break
            else:
                centers.append(px.copy())
                counts.append(1)
        cands = [c for c, n in sorted(zip(centers, counts), key=lambda t: -t[1])
                 if n >= max(3, 0.05 * len(samp))][:4]
        if not cands:
            cands = [np.median(border, axis=0)]
        bg_mask = np.zeros(rgb.shape[:2], dtype=bool)
        dist = np.full(rgb.shape[:2], np.inf, np.float32)
        alive = rgba[..., 3] > 0.01
        for c in cands:
            d = np.sqrt(np.sum((rgb - c) ** 2, axis=-1)) / np.sqrt(3.0)
            dist = np.minimum(dist, d)
            bg_mask |= _edge_connected((d < tol) & alive)
    else:
        if mode == BGMode.WHITE:
            bg = np.ones(3, np.float32)
        elif mode == BGMode.BLACK:
            bg = np.zeros(3, np.float32)
        else:
            if not custom_color:
                raise ValueError(tr("A background colour is required (#RRGGBB)"))
            bg = _parse_hex(custom_color)
        dist = np.sqrt(np.sum((rgb - bg) ** 2, axis=-1)) / np.sqrt(3.0)
        bg_mask = _edge_connected((dist < tol) & (rgba[..., 3] > 0.01))

    alpha = rgba[..., 3].copy()
    alpha[bg_mask] = 0.0

    # Soft transition at the boundary (removes anti-aliasing "halo")
    ring_px = max(1, int(round(feather_mm / 25.4 * dpi))) if feather_mm > 0 else 1
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * ring_px + 1, 2 * ring_px + 1))
    ring = (cv2.dilate(bg_mask.astype(np.uint8), k) > 0) & ~bg_mask
    if ring.any():
        soft = np.clip((dist[ring] - tol) / (tol * 1.5 + 1e-6), 0, 1)
        alpha[ring] = np.minimum(alpha[ring], soft)

    out = rgba.copy()
    out[..., 3] = alpha
    return out
