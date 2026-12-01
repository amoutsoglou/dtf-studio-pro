"""
halftone.py - Halftoning (vectorized, fast at 720 DPI).

Usage: converts coverage 0..1 (e.g. alpha / white / varnish) into 0/1 dots.
- AM: classic dots with LPI/angle/shape (round, ellipse, square, line)
- FM: stochastic with a blue-noise tile (no banding)
- BAYER: ordered dither
- THRESHOLD: simple threshold
Dot gain compensation: the printed dot grows, so the nominal coverage is
reduced to make the result come out right.
"""
import numpy as np
import cv2
from enum import Enum
from typing import Union


class HalftoneMode(Enum):
    NONE = "none"
    AM = "am"
    FM = "fm"
    BAYER = "bayer"
    THRESHOLD = "threshold"


class HalftoneShape(Enum):
    ROUND = "round"
    ELLIPSE = "ellipse"
    SQUARE = "square"
    LINE = "line"
    CROSS = "cross"          # crossed lines (crosshatch)
    DASH = "dash"            # dashed lines
    WAVE = "wave"            # waves
    CROSSWAVE = "crosswave"  # crossed waves
    DASHWAVE = "dashwave"    # dashed waves
    CIRCLES = "circles"      # concentric circles from the centre


# (value, English label) - labels are translated with tr() where displayed
SHAPE_LABELS = [("round", "Round"), ("ellipse", "Ellipse"), ("square", "Square"),
                ("line", "Lines"), ("cross", "Crosshatch"), ("dash", "Dashed lines"),
                ("wave", "Waves"), ("crosswave", "Cross waves"), ("dashwave", "Dashed waves"),
                ("circles", "Concentric circles")]

# pattern period along the u axis (in cells) - for correct equalisation
_U_PERIOD = {HalftoneShape.WAVE: 4.0, HalftoneShape.CROSSWAVE: 4.0, HalftoneShape.DASHWAVE: 4.0,
             HalftoneShape.DASH: 2.0}


def compensate_dot_gain(cov: np.ndarray, gain: float) -> np.ndarray:
    """
    Model: printed = c + 4*g*c*(1-c)  (g = dot gain at 50%, e.g. 0.12).
    Returns c such that printed == cov.
    """
    g = float(gain)
    if g <= 1e-6:
        return cov
    p = np.clip(cov, 0, 1)
    a = 4 * g
    b = 1 + 4 * g
    disc = np.maximum(b * b - 4 * a * p, 0)
    return np.clip((b - np.sqrt(disc)) / (2 * a), 0, 1).astype(np.float32)


def _bayer(n: int) -> np.ndarray:
    m = np.array([[0]], dtype=np.float32)
    while m.shape[0] < n:
        m = np.block([[4 * m, 4 * m + 2], [4 * m + 3, 4 * m + 1]])
    return (m + 0.5) / m.size


_BLUE = None


def _blue_noise(size: int = 64, seed: int = 7) -> np.ndarray:
    """
    Blue-noise tile using simplified void-and-cluster (toroidal Gaussian).
    Computed once (~0.5s) and cached in memory.
    """
    global _BLUE
    if _BLUE is not None and _BLUE.shape[0] == size:
        return _BLUE
    rng = np.random.default_rng(seed)
    n = size * size
    sigma = 1.5
    ax = np.minimum(np.arange(size), size - np.arange(size)).astype(np.float32)
    kern = np.exp(-(ax[:, None] ** 2 + ax[None, :] ** 2) / (2 * sigma * sigma))
    K = np.fft.rfft2(kern)

    def energy(bits):
        return np.fft.irfft2(np.fft.rfft2(bits) * K, s=bits.shape)

    bits = (rng.random((size, size)) < 0.1).astype(np.float32)
    # Balance the initial pattern
    for _ in range(n):
        e = energy(bits)
        cluster = np.argmax(np.where(bits > 0, e, -np.inf))
        bits.flat[cluster] = 0
        e = energy(bits)
        void = np.argmin(np.where(bits == 0, e, np.inf))
        if void == cluster:
            bits.flat[cluster] = 1
            break
        bits.flat[void] = 1
    rank = np.zeros(n, dtype=np.int32)
    proto = bits.copy()
    ones = int(proto.sum())
    # Phase 1: remove from clusters
    b = proto.copy()
    for r in range(ones - 1, -1, -1):
        e = energy(b)
        idx = np.argmax(np.where(b > 0, e, -np.inf))
        b.flat[idx] = 0
        rank[idx] = r
    # Phase 2: fill voids
    b = proto.copy()
    for r in range(ones, n):
        e = energy(b)
        idx = np.argmin(np.where(b == 0, e, np.inf))
        b.flat[idx] = 1
        rank[idx] = r
    _BLUE = ((rank.reshape(size, size) + 0.5) / n).astype(np.float32)
    return _BLUE


def _tile(th: np.ndarray, h: int, w: int) -> np.ndarray:
    ty, tx = th.shape
    return np.tile(th, (h // ty + 1, w // tx + 1))[:h, :w]


def smooth_noise(h: int, w: int, period_px: float, seed: int = 0) -> np.ndarray:
    """Smooth noise ~N(0,1) with characteristic length period_px (fast: small grid + bicubic)."""
    gh = max(2, int(np.ceil(h / max(1.0, period_px))) + 3)
    gw = max(2, int(np.ceil(w / max(1.0, period_px))) + 3)
    g = np.random.default_rng(seed).standard_normal((gh, gw)).astype(np.float32)
    big = cv2.resize(g, (int(gw * period_px), int(gh * period_px)), interpolation=cv2.INTER_CUBIC)
    big = big[:h, :w]
    if big.shape != (h, w):
        big = cv2.resize(big, (w, h), interpolation=cv2.INTER_LINEAR)
    sd = float(big.std()) or 1.0
    return ((big - big.mean()) / sd).astype(np.float32)


def _am_threshold(h: int, w: int, lpi: float, angle: float, shape: HalftoneShape, dpi: int,
                  roughness: float = 0.0, seed: int = 0) -> np.ndarray:
    """
    Threshold map (0..1, flat histogram) for an AM screen / pattern.
    roughness 0..100: coordinate distortion with smooth noise -> organic dot
    edges (vintage). Equalisation keeps the tone correct.
    """
    cell = max(2.0, dpi / max(1.0, lpi))
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    if roughness > 0:
        # small scale = ragged edges, large scale = slightly "wavy" position
        r = float(roughness) / 100.0
        fine, coarse = max(2.0, cell * 0.35), max(4.0, cell * 3.0)
        a_f, a_c = cell * 0.10 * r, cell * 0.12 * r
        xx = xx + smooth_noise(h, w, fine, seed + 11) * a_f + smooth_noise(h, w, coarse, seed + 13) * a_c
        yy = yy + smooth_noise(h, w, fine, seed + 23) * a_f + smooth_noise(h, w, coarse, seed + 29) * a_c
    if shape == HalftoneShape.CIRCLES:
        # concentric circles from the image centre
        u = np.zeros_like(xx)
        v = np.hypot(xx - w / 2.0, yy - h / 2.0) / cell
        fn = _spot_fn(HalftoneShape.LINE)
        pu, pv = 1.0, 1.0
    else:
        t = np.deg2rad(angle)
        u = (xx * np.cos(t) + yy * np.sin(t)) / cell
        v = (-xx * np.sin(t) + yy * np.cos(t)) / cell
        fn = _spot_fn(shape)
        pu = _U_PERIOD.get(shape, 1.0)
        pv = 4.0 if shape == HalftoneShape.CROSSWAVE else 1.0
    del xx, yy
    raw = fn(u, v)
    del u, v
    # Equalisation: coverage c -> exactly c ink (sampled over the full pattern period)
    nu, nv = int(256 * pu), int(256 * pv)
    gu, gv = np.meshgrid((np.arange(nu, dtype=np.float32) + 0.5) / nu * pu,
                         (np.arange(nv, dtype=np.float32) + 0.5) / nv * pv)
    ref = np.sort(fn(gu, gv).ravel())
    return np.interp(raw, ref, np.linspace(0, 1, ref.size)).astype(np.float32)


def _line(v):
    return (np.cos(2 * np.pi * v) + 1) / 2


def _wave(u, v, period=4.0, amp=0.35):
    return _line(v + amp * np.sin(2 * np.pi * u / period))


def _dashes(u):
    # period of 2 cells: dash around even u, gap around odd u
    return 0.55 + 0.45 * np.cos(np.pi * u)


def _spot_fn(shape: HalftoneShape):
    """Cell ranking function: small = prints first (dot centre)."""
    def f(u, v):
        if shape == HalftoneShape.LINE:
            spot = _line(v)
        elif shape == HalftoneShape.CROSS:
            spot = np.maximum(_line(v), _line(u))
        elif shape == HalftoneShape.DASH:
            spot = _line(v) * _dashes(u)
        elif shape == HalftoneShape.WAVE:
            spot = _wave(u, v)
        elif shape == HalftoneShape.CROSSWAVE:
            spot = np.maximum(_wave(u, v), _wave(v, u))
        elif shape == HalftoneShape.DASHWAVE:
            spot = _wave(u, v) * _dashes(u)
        elif shape == HalftoneShape.SQUARE:
            fu = np.abs(u - np.floor(u) - 0.5)
            fv = np.abs(v - np.floor(v) - 0.5)
            spot = 1 - 2 * np.maximum(fu, fv)
        elif shape == HalftoneShape.ELLIPSE:
            spot = (np.cos(2 * np.pi * u) + 0.6 * np.cos(2 * np.pi * v) + 1.6) / 3.2
        else:  # ROUND (euclidean-like)
            spot = (np.cos(2 * np.pi * u) + np.cos(2 * np.pi * v) + 2) / 4
        return 1.0 - spot
    return f


def apply_halftone(cov: np.ndarray,
                   mode: Union[HalftoneMode, str] = HalftoneMode.AM,
                   lpi: float = 45,
                   angle: float = 22.5,
                   shape: Union[HalftoneShape, str] = HalftoneShape.ROUND,
                   dpi: int = 720,
                   dot_gain: float = 0.0,
                   threshold: float = 0.5,
                   min_dot: float = 0.0,
                   solid_above: float = 1.0,
                   roughness: float = 0.0,
                   seed: int = 0) -> np.ndarray:
    """
    cov: coverage [H, W] 0..1. Returns bool [H, W] (True = ink).
    min_dot: below this coverage -> nothing (clean edges)
    solid_above: above this coverage -> solid (strong underbase)
    """
    mode = HalftoneMode(mode) if isinstance(mode, str) else mode
    shape = HalftoneShape(shape) if isinstance(shape, str) else shape
    c = np.clip(cov.astype(np.float32), 0, 1)
    if mode == HalftoneMode.NONE:
        return c > 0.5
    if dot_gain > 0:
        c = compensate_dot_gain(c, dot_gain)
    h, w = c.shape
    if mode == HalftoneMode.THRESHOLD:
        out = c > threshold
    elif mode == HalftoneMode.BAYER:
        out = c > _tile(_bayer(8), h, w)
    elif mode == HalftoneMode.FM:
        out = c > _tile(_blue_noise(), h, w)
    else:
        out = c > _am_threshold(h, w, lpi, angle, shape, dpi, roughness, seed)
    if min_dot > 0:
        out &= cov > min_dot
    if solid_above < 1.0:
        out |= cov >= solid_above
    return out


def halftone_preview_tile(mode, lpi, angle, shape, dpi, size=256) -> np.ndarray:
    """0..100% ramp for previewing the screen."""
    ramp = np.tile(np.linspace(0, 1, size, dtype=np.float32), (size // 4, 1))
    return apply_halftone(ramp, mode, lpi, angle, shape, dpi)


def pattern_mask(cov: np.ndarray, shape: Union[HalftoneShape, str], lpi: float, angle: float,
                 dpi: int, roughness: float = 0.0, seed: int = 0) -> np.ndarray:
    """Pattern (lines/waves/dots) with local coverage cov (0..1 or constant). bool."""
    shape = HalftoneShape(shape) if isinstance(shape, str) else shape
    c = np.clip(np.asarray(cov, np.float32), 0, 1)
    h, w = c.shape
    return c > _am_threshold(h, w, lpi, angle, shape, dpi, roughness, seed)
