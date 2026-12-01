"""
retro.py - Retro look 1-4 χρωμάτων (screen-print / vintage).

Η εικόνα χωρίζεται σε 1-4 «μελάνια» + χαρτί (χρώμα φόντου), κάθε μελάνι γίνεται
halftone/μοτίβο στη δική του γωνία και τα μελάνια στοιβάζονται σαν πραγματικό
τύπωμα (multiply/over). Το αποτέλεσμα είναι εικόνα RGB που τυπώνεται ως CMYK
(το Grando δεν έχει άλλα spot πέρα από λευκό/βερνίκι).

Διαχωρισμός:
  match : για κάθε χρώμα βρίσκεται ο συνδυασμός κάλυψης μελανιών που, αφού
          προσομοιωθεί η στοίβαξη πάνω στο χαρτί, δίνει το πλησιέστερο χρώμα.
          Προϋπολογίζεται σε πίνακα 17³ (LUT) και διαβάζεται με τριγραμμική παρεμβολή.
  tint  : κάθε μελάνι καλύπτει μια ζώνη φωτεινότητας (σκούρο μελάνι μόνο στις σκιές).
Εφέ: τραχύτητα κουκκίδων, fade (ανομοιόμορφη κάλυψη), σκόνη, κόκκος χαρτιού,
drift (μετατόπιση πλακών/κακή εγγραφή).
"""
from dataclasses import dataclass, field
from typing import List, Tuple

import numpy as np
import cv2

from core.halftone import (HalftoneShape, _am_threshold, _blue_noise, _tile, smooth_noise)

LEVELS = (0.0, 0.15, 0.3, 0.45, 0.6, 0.85, 1.0)
LUT_N = 17


def hex_rgb(h: str) -> np.ndarray:
    h = (h or "#000000").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], np.float32) / 255.0
    except ValueError:
        return np.zeros(3, np.float32)


def ink_lum(rgb) -> float:
    """Αντιληπτή φωτεινότητα μελανιού (luma + λίγο βάρος στον κορεσμό)."""
    r, g, b = (float(x) for x in rgb)
    y = 0.299 * r + 0.587 * g + 0.114 * b
    sat = max(r, g, b) - min(r, g, b)
    return y * (1 - 0.15 * sat)


def auto_order(inks: List[np.ndarray], paper: np.ndarray) -> List[int]:
    """
    Σειρά εκτύπωσης: ανοιχτό πρώτο, σκούρο από πάνω (όπως στη μεταξοτυπία το
    σκούρο «κλειδώνει» το σχέδιο). Σε σκούρο χαρτί το πρώτο (ανοιχτό) γίνεται καλυπτική βάση.
    """
    idx = sorted(range(len(inks)), key=lambda i: ink_lum(inks[i]), reverse=True)
    return idx


def stack(paper, inks, covs, multiply: float, opaque_first: bool):
    """
    Προσομοίωση στοίβαξης. paper (...,3), inks [(3,)], covs [(...)] 0..1.
    multiply 0..1: 1 = διαφανή μελάνια (πολλαπλασιασμός), 0 = καλυπτικά.
    """
    c = np.array(paper, np.float32, copy=True)
    for i, (ink, k) in enumerate(zip(inks, covs)):
        k = np.asarray(k, np.float32)[..., None]
        over = c * (1 - k) + ink * k
        if opaque_first and i == 0:
            c = over
            continue
        mul = c * (1 - k * (1 - ink))
        c = mul * multiply + over * (1 - multiply)
    return c


def build_lut(paper, inks, multiply, opaque_first, ink_saving=0.004):
    """LUT [N,N,N,nInk]: RGB -> κάλυψη ανά μελάνι (ελάχιστη απόσταση χρώματος)."""
    n = len(inks)
    lv = np.array(LEVELS, np.float32)
    combos = np.stack(np.meshgrid(*[lv] * n, indexing="ij"), -1).reshape(-1, n)
    cols = stack(np.tile(paper, (len(combos), 1)), inks, [combos[:, i] for i in range(n)],
                 multiply, opaque_first)
    g = np.linspace(0, 1, LUT_N, dtype=np.float32)
    grid = np.stack(np.meshgrid(g, g, g, indexing="ij"), -1).reshape(-1, 3)
    d = (grid ** 2).sum(1)[:, None] - 2 * grid @ cols.T + (cols ** 2).sum(1)[None]
    d += ink_saving * combos.sum(1)[None]   # ίδιο χρώμα -> λιγότερο μελάνι
    return combos[d.argmin(1)].reshape(LUT_N, LUT_N, LUT_N, n)


def lut_lookup(rgb, lut, chunk=1 << 20):
    """Τριγραμμική ανάγνωση LUT για εικόνα (H,W,3) -> (H,W,nInk)."""
    h, w = rgb.shape[:2]
    flat = rgb.reshape(-1, 3)
    out = np.empty((flat.shape[0], lut.shape[-1]), np.float32)
    m = LUT_N - 1
    for s0 in range(0, flat.shape[0], chunk):
        p = np.clip(flat[s0:s0 + chunk], 0, 1) * m
        i0 = np.minimum(p.astype(np.int32), m - 1)
        f = p - i0
        acc = 0
        for dr in (0, 1):
            wr = f[:, 0] if dr else 1 - f[:, 0]
            for dg in (0, 1):
                wg = f[:, 1] if dg else 1 - f[:, 1]
                for db in (0, 1):
                    wb = f[:, 2] if db else 1 - f[:, 2]
                    acc = acc + lut[i0[:, 0] + dr, i0[:, 1] + dg, i0[:, 2] + db] * (wr * wg * wb)[:, None]
        out[s0:s0 + chunk] = acc
    return out.reshape(h, w, -1)


def tint_coverage(L, n, contrast):
    """Ζώνες φωτεινότητας: μελάνι 0 = πιο σκούρο, καλύπτει μόνο τις σκιές."""
    width = max(0.01, (1 - contrast) / n)
    out = []
    for i in range(n):
        t = (i + 1) / (n + 1)
        out.append(np.clip((t - L) / width + 0.5, 0, 1))
    return out


def plate_angles(base: float, n: int, shape: str) -> List[float]:
    line_like = shape in ("line", "dash", "wave", "dashwave", "ellipse")
    span = 180.0 if line_like else 90.0
    return [base + i * span / max(1, n) for i in range(n)]


def plate_offsets_px(n: int, drift_mm: float, dpi: int, seed: int = 0) -> List[Tuple[int, int]]:
    """Μετατόπιση πλακών σε κύκλο (ελλειπτική διασπορά), μικρότερη στις τελευταίες."""
    if drift_mm <= 0 or n < 2:
        return [(0, 0)] * n
    base = drift_mm / 25.4 * dpi
    a0 = np.deg2rad(22.5 + (seed * 47) % 360)
    out = []
    for i in range(n):
        a = a0 + i * 2 * np.pi / n
        m = base * (1 - 0.5 * i / (n - 1))
        out.append((int(round(np.cos(a) * m * 1.25)), int(round(np.sin(a) * m * 0.8))))
    return out


def shift(a: np.ndarray, dx: int, dy: int) -> np.ndarray:
    if dx == 0 and dy == 0:
        return a
    out = np.zeros_like(a)
    h, w = a.shape[:2]
    ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
    xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
    out[yd, xd] = a[ys, xs]
    return out


def _uniform_noise(h, w, period_px, seed):
    """Ομαλός θόρυβος με περίπου ομοιόμορφη κατανομή 0..1."""
    n = smooth_noise(h, w, period_px, seed)
    return 1.0 / (1.0 + np.exp(-1.702 * n))


def fade_factor(h, w, fade, dpi, seed):
    """Ανομοιόμορφη κάλυψη (παλιό/ξεθωριασμένο τύπωμα): πολλαπλασιαστής 0.6..1."""
    if fade <= 0:
        return None
    per = max(4.0, 12.0 / 25.4 * dpi)  # ~12mm κηλίδες
    m = _uniform_noise(h, w, per, seed + 101) * 0.7 + _uniform_noise(h, w, per / 4, seed + 102) * 0.3
    return (1 - 0.4 * fade / 100.0 * m).astype(np.float32)


def dust_mask(h, w, dust, dpi, seed):
    """Αραιά στίγματα/γρατζουνιές όπου λείπει μελάνι (True = χωρίς μελάνι)."""
    if dust <= 0:
        return None
    per = max(1.5, 0.25 / 25.4 * dpi)  # στίγματα ~0.25mm
    n = _uniform_noise(h, w, per, seed + 201)
    thr = 1 - 0.06 * (dust / 100.0) ** 1.5
    m = n > thr
    # λίγες λεπτές γρατζουνιές
    k = int(dust / 25)
    if k > 0:
        rng = np.random.default_rng(seed + 202)
        img = np.zeros((h, w), np.uint8)
        th = max(1, int(round(0.1 / 25.4 * dpi)))
        for _ in range(k):
            x0, y0 = rng.integers(0, w), rng.integers(0, h)
            ang, ln = rng.uniform(0, np.pi), rng.uniform(0.1, 0.4) * max(h, w)
            x1, y1 = int(x0 + np.cos(ang) * ln), int(y0 + np.sin(ang) * ln)
            cv2.line(img, (int(x0), int(y0)), (x1, y1), 1, th)
        m |= img > 0
    return m


def paper_grain(h, w, grain, dpi, seed):
    """Κόκκος χαρτιού: πολλαπλασιαστής φωτεινότητας χαρτιού ~1±grain."""
    if grain <= 0:
        return None
    per = max(1.0, 0.15 / 25.4 * dpi)
    n = smooth_noise(h, w, per, seed + 301) * 0.7 + smooth_noise(h, w, per * 8, seed + 302) * 0.3
    return (1 + 0.12 * grain / 100.0 * n).astype(np.float32)


@dataclass
class RetroResult:
    rgb: np.ndarray                 # (H,W,3) προσομοίωση τυπώματος
    ink_any: np.ndarray             # bool: υπάρχει μελάνι
    plates: List[np.ndarray] = field(default_factory=list)   # bool ανά μελάνι
    inks: List[str] = field(default_factory=list)            # hex ανά πλάκα (σειρά εκτύπωσης)
    coverage: List[float] = field(default_factory=list)


def retro_settings_inks(s) -> List[str]:
    cols = [s.retro_ink1, s.retro_ink2, s.retro_ink3, s.retro_ink4]
    return cols[:max(1, min(4, int(s.retro_inks)))]


def apply_retro(rgb: np.ndarray, s, dpi: int) -> RetroResult:
    """rgb (H,W,3) float 0..1 -> RetroResult. s: JobSettings (πεδία retro_*)."""
    h, w = rgb.shape[:2]
    seed = int(s.retro_seed)
    hexes = retro_settings_inks(s)
    inks = [hex_rgb(x) for x in hexes]
    paper = hex_rgb(s.retro_paper)
    mult = float(s.retro_multiply) / 100.0
    opaque = bool(s.retro_opaque_first)
    if s.retro_auto_sort:
        order = auto_order(inks, paper)
        if ink_lum(paper) < 0.4:
            # σκούρο χαρτί: πρώτο το πιο ανοιχτό, καλυπτικό (σαν underbase)
            opaque = True
        inks = [inks[i] for i in order]
        hexes = [hexes[i] for i in order]
    n = len(inks)

    # φωτεινότητα / αντίθεση
    x = rgb.astype(np.float32)
    br, ct = float(s.retro_brightness) / 100.0, float(s.retro_contrast) / 100.0
    if br or ct:
        x = np.clip((x - 0.5) * (1 + ct) + 0.5 + br, 0, 1)

    # κάλυψη ανά μελάνι
    if s.retro_sep == "tint":
        L = x[..., 0] * 0.299 + x[..., 1] * 0.587 + x[..., 2] * 0.114
        dark_first = sorted(range(n), key=lambda i: ink_lum(inks[i]))
        tc = tint_coverage(L, n, ct * 0.5 + 0.3)
        covs = [None] * n
        for rank, i in enumerate(dark_first):
            covs[i] = tc[rank]
    else:
        lut = build_lut(paper, inks, mult, opaque)
        cv = lut_lookup(x, lut)
        covs = [cv[..., i] for i in range(n)]
        del cv

    fade = fade_factor(h, w, float(s.retro_fade), dpi, seed)
    dust = dust_mask(h, w, float(s.retro_dust), dpi, seed)
    offs = plate_offsets_px(n, float(s.retro_drift_mm), dpi, seed)
    pat = s.retro_pattern
    angles = plate_angles(float(s.retro_angle), n, pat)

    plates = []
    for i in range(n):
        c = covs[i].astype(np.float32)
        if fade is not None:
            c = c * fade
        if pat == "solid":
            m = c > 0.5
        elif pat == "fm":
            bn = _blue_noise()
            m = c > np.roll(_tile(bn, h + 64, w + 64), (i * 17, i * 29), (0, 1))[:h, :w]
        else:
            th = _am_threshold(h, w, float(s.retro_lpi), angles[i], HalftoneShape(pat), dpi,
                               float(s.retro_roughness), seed + i * 7)
            m = c > th
            del th
        if dust is not None:
            m &= ~dust
        dx, dy = offs[i]
        plates.append(shift(m, dx, dy))

    pap = np.empty((h, w, 3), np.float32)
    pap[:] = paper
    grain = paper_grain(h, w, float(s.retro_grain), dpi, seed)
    if grain is not None:
        pap = np.clip(pap * grain[..., None], 0, 1)
    out = stack(pap, inks, [p.astype(np.float32) for p in plates], mult, opaque)
    any_ink = np.zeros((h, w), bool)
    for p in plates:
        any_ink |= p
    return RetroResult(np.clip(out, 0, 1).astype(np.float32), any_ink, plates, hexes,
                       [float(p.mean()) for p in plates])
