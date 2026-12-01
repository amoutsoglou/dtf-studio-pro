"""
screen.py - Image halftone: breaks the colours of the image itself into dots.

Modes (JobSettings.hti_mode):
  none : off (colours stay continuous, the RIP screens them)
  cmyk : 4 AM screens, one per CMYK plate, at classic angles relative to K
         (C = K-30, M = K+30, Y = K-45 -> 15/75/0/45 for K=45)
  fm   : 4 stochastic (blue-noise) plates, shifted per channel
  mono : one plate from the luminance, in one ink colour (comic / vintage)

The result is pre-screened: every CMYK value is exactly 0 or 100 %. The PDF
writes it as DeviceCMYK so the RIP does not convert it again.
"""
from dataclasses import dataclass

import numpy as np

from core.halftone import (HalftoneShape, _am_threshold, _blue_noise, _tile,
                           compensate_dot_gain)

# angle offset of each plate relative to the K angle
PLATE_OFFSETS = (-30.0, 30.0, -45.0, 0.0)          # C, M, Y, K
# process ink colours (for the on-screen simulation only)
INK_RGB = np.array([[0.00, 0.62, 0.88],            # C
                    [0.88, 0.05, 0.47],            # M
                    [1.00, 0.93, 0.00],            # Y
                    [0.10, 0.10, 0.11]], np.float32)  # K


@dataclass
class ScreenResult:
    cmyk: np.ndarray        # uint8 (H,W,4), only 0 or 255
    rgb: np.ndarray         # float (H,W,3) simulation of the printed dots
    ink: np.ndarray         # bool (H,W): any ink


def _contrast(c, k):
    if not k:
        return c
    return np.clip((c - 0.5) * (1.0 + k / 100.0) + 0.5, 0, 1)


def _to_cmyk(rgb):
    from rip_export.pdf import rgb_to_cmyk
    u8 = (np.clip(rgb, 0, 1) * 255 + 0.5).astype(np.uint8)
    return rgb_to_cmyk(np.ascontiguousarray(u8)).astype(np.float32) / 255.0


def _plate(cov, s, angle, idx, h, w):
    if s.hti_mode == "fm":
        bn = _tile(_blue_noise(), h + 64, w + 64)
        th = np.roll(bn, (idx * 17, idx * 29), (0, 1))[:h, :w]
    else:
        th = _am_threshold(h, w, float(s.hti_lpi), angle, HalftoneShape(s.hti_shape), s.dpi,
                           float(s.hti_roughness), 50 + idx * 7)
        th = _equalize(th, idx)
    return cov > th


def _equalize(th, idx):
    """Uniform threshold distribution -> plate coverage = requested tone at any angle.
    Tiny jitter breaks ties (axis-aligned cells have many equal values)."""
    rng = np.random.default_rng(1234 + idx)
    th = th.astype(np.float32) + rng.random(th.shape, dtype=np.float32) * 1e-3
    flat = th.ravel()
    step = max(1, flat.size // 200000)
    q = np.quantile(flat[::step], np.linspace(0, 1, 1025))
    return np.interp(th, q, np.linspace(0, 1, 1025)).astype(np.float32)


def simulate(cmyk_bool: np.ndarray, colors=INK_RGB) -> np.ndarray:
    """Subtractive simulation of binary plates on white."""
    out = np.ones(cmyk_bool.shape[:2] + (3,), np.float32)
    for i in range(cmyk_bool.shape[2]):
        p = cmyk_bool[..., i:i + 1].astype(np.float32)
        out *= 1 - p * (1 - colors[i])
    return out


def screen_image(rgb: np.ndarray, alpha: np.ndarray, s) -> ScreenResult:
    """rgb (H,W,3) 0..1, alpha (H,W) 0..1 (semi-transparency also becomes dots)."""
    h, w = rgb.shape[:2]
    a = np.clip(alpha, 0, 1).astype(np.float32)
    gain = float(s.dot_gain) / 100.0
    min_dot = float(s.hti_min_dot) / 100.0
    k_ang = float(s.hti_angle)

    if s.hti_mode == "mono":
        from core.retro import hex_rgb
        L = rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722
        cov = _contrast(1.0 - L, s.hti_contrast) * a
        if min_dot > 0:
            cov = np.where(cov < min_dot, 0, cov)
        cov = compensate_dot_gain(cov, gain)
        m = _plate(cov, s, k_ang, 3, h, w)
        col = hex_rgb(s.hti_color)
        if float(col.max() - col.min()) < 0.12:
            plates = np.array([0, 0, 0, 1], bool)          # neutral -> K only (no rich black)
        else:
            plates = _to_cmyk(col.reshape(1, 1, 3))[0, 0] >= 0.5
            if not plates.any():
                plates[3] = True
        cmyk = (m[..., None] & plates[None, None, :]).astype(np.uint8) * 255
        sim = np.ones((h, w, 3), np.float32)
        sim[m] = col
        return ScreenResult(cmyk, sim, m)

    cov4 = _to_cmyk(rgb)
    planes = np.zeros((h, w, 4), bool)
    for i in range(4):
        c = _contrast(cov4[..., i], s.hti_contrast) * a
        if min_dot > 0:
            c = np.where(c < min_dot, 0, c)
        c = compensate_dot_gain(c, gain)
        planes[..., i] = _plate(c, s, k_ang + PLATE_OFFSETS[i], i, h, w)
    cmyk = planes.astype(np.uint8) * 255
    return ScreenResult(cmyk, simulate(planes), planes.any(-1))
