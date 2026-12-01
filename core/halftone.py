"""
halftone.py - Halftoning (vectorized, γρήγορο σε 720 DPI).

Χρήση: μετατρέπει κάλυψη 0..1 (π.χ. alpha / λευκό / βερνίκι) σε κουκκίδες 0/1.
- AM: κλασικές κουκκίδες με LPI/γωνία/σχήμα (round, ellipse, square, line)
- FM: stochastic με blue-noise tile (χωρίς banding)
- BAYER: ordered dither
- THRESHOLD: απλό κατώφλι
Αντιστάθμιση dot gain: η εκτυπωμένη κουκκίδα μεγαλώνει, οπότε μικραίνουμε
την ονομαστική κάλυψη ώστε το αποτέλεσμα να βγαίνει σωστό.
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
    CROSS = "cross"          # σταυρωτές γραμμές (crosshatch)
    DASH = "dash"            # σπασμένες γραμμές
    WAVE = "wave"            # κύματα
    CROSSWAVE = "crosswave"  # σταυρωτά κύματα
    DASHWAVE = "dashwave"    # σπασμένα κύματα
    CIRCLES = "circles"      # ομόκεντροι κύκλοι από το κέντρο


SHAPE_LABELS = [("round", "Στρογγυλό"), ("ellipse", "Έλλειψη"), ("square", "Τετράγωνο"),
                ("line", "Γραμμές"), ("cross", "Σταυρωτές γραμμές"), ("dash", "Σπασμένες γραμμές"),
                ("wave", "Κύματα"), ("crosswave", "Σταυρωτά κύματα"), ("dashwave", "Σπασμένα κύματα"),
                ("circles", "Ομόκεντροι κύκλοι")]

# περίοδος του μοτίβου στον άξονα u (σε κελιά) – για σωστή ισοκατανομή
_U_PERIOD = {HalftoneShape.WAVE: 4.0, HalftoneShape.CROSSWAVE: 4.0, HalftoneShape.DASHWAVE: 4.0,
             HalftoneShape.DASH: 2.0}


def compensate_dot_gain(cov: np.ndarray, gain: float) -> np.ndarray:
    """
    Μοντέλο: printed = c + 4*g*c*(1-c)  (g = dot gain στο 50%, π.χ. 0.12).
    Επιστρέφει c ώστε printed == cov.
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
    Blue-noise tile με απλοποιημένο void-and-cluster (τοροειδές Gaussian).
    Υπολογίζεται μία φορά (~0.5s) και κρατιέται στη μνήμη.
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
    # Ισορροπία αρχικού μοτίβου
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
    # Φάση 1: αφαίρεση από clusters
    b = proto.copy()
    for r in range(ones - 1, -1, -1):
        e = energy(b)
        idx = np.argmax(np.where(b > 0, e, -np.inf))
        b.flat[idx] = 0
        rank[idx] = r
    # Φάση 2: γέμισμα voids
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
    """Ομαλός θόρυβος ~N(0,1) με χαρακτηριστικό μήκος period_px (γρήγορο: μικρό grid + bicubic)."""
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
    Threshold map (0..1, επίπεδο ιστόγραμμα) για AM screen / μοτίβο.
    roughness 0..100: παραμόρφωση συντεταγμένων με ομαλό θόρυβο -> οργανικές άκρες
    κουκκίδων (vintage). Η ισοκατανομή κρατά τον τόνο σωστό.
    """
    cell = max(2.0, dpi / max(1.0, lpi))
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    if roughness > 0:
        # μικρή κλίμακα = κουρελιασμένες άκρες, μεγάλη κλίμακα = ελαφριά «κυματιστή» θέση
        r = float(roughness) / 100.0
        fine, coarse = max(2.0, cell * 0.35), max(4.0, cell * 3.0)
        a_f, a_c = cell * 0.10 * r, cell * 0.12 * r
        xx = xx + smooth_noise(h, w, fine, seed + 11) * a_f + smooth_noise(h, w, coarse, seed + 13) * a_c
        yy = yy + smooth_noise(h, w, fine, seed + 23) * a_f + smooth_noise(h, w, coarse, seed + 29) * a_c
    if shape == HalftoneShape.CIRCLES:
        # ομόκεντροι κύκλοι από το κέντρο της εικόνας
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
    # Ισοκατανομή: κάλυψη c -> ακριβώς c μελάνι (δείγμα σε όλη την περίοδο του μοτίβου)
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
    # περίοδος 2 κελιά: παύλα γύρω από u ζυγό, κενό γύρω από u μονό
    return 0.55 + 0.45 * np.cos(np.pi * u)


def _spot_fn(shape: HalftoneShape):
    """Συνάρτηση κατάταξης κελιού: μικρό = τυπώνει πρώτο (κέντρο κουκκίδας)."""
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
    cov: κάλυψη [H, W] 0..1. Επιστρέφει bool [H, W] (True = μελάνι).
    min_dot: κάτω από αυτή την κάλυψη -> τίποτα (καθαρές άκρες)
    solid_above: πάνω από αυτή την κάλυψη -> συμπαγές (γερό underbase)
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
    """Ράμπα 0..100% για προεπισκόπηση του screen."""
    ramp = np.tile(np.linspace(0, 1, size, dtype=np.float32), (size // 4, 1))
    return apply_halftone(ramp, mode, lpi, angle, shape, dpi)


def pattern_mask(cov: np.ndarray, shape: Union[HalftoneShape, str], lpi: float, angle: float,
                 dpi: int, roughness: float = 0.0, seed: int = 0) -> np.ndarray:
    """Μοτίβο (γραμμές/κύματα/κουκκίδες) με τοπική κάλυψη cov (0..1 ή σταθερά). bool."""
    shape = HalftoneShape(shape) if isinstance(shape, str) else shape
    c = np.clip(np.asarray(cov, np.float32), 0, 1)
    h, w = c.shape
    return c > _am_threshold(h, w, lpi, angle, shape, dpi, roughness, seed)
