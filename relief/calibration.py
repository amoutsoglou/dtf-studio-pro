"""
calibration.py - Relief height calibration test + calibration charts.

Prints N squares: square k gets k varnish passes.
Measure the height with a caliper/micrometer and fit_um_per_pass() derives
µm/pass (linear regression through 0, ignores failed measurements).

(The printer takes only masks/passes from the PDF; speed, UV lamp etc.
are set in Flexi. That is why the test changes ONLY the number of passes.)
"""
import numpy as np
import cv2
from typing import List, Sequence, Tuple, Optional
from dataclasses import dataclass

from core.i18n import tr
from core.masks import mm_to_px


def calibration_layers(s):
    from core.pipeline import Separation, PrintResult
    n = max(1, int(s.calib_steps))
    sq = mm_to_px(s.calib_square_mm, s.dpi)
    gap = mm_to_px(s.calib_gap_mm, s.dpi)
    label = mm_to_px(5.0, s.dpi)
    cols = min(n, 5)
    rows = int(np.ceil(n / cols))
    w = int(round(cols * sq + (cols + 1) * gap))
    h = int(round(rows * (sq + label) + (rows + 1) * gap))
    levels = np.zeros((h, w), np.int32)
    rgba = np.zeros((h, w, 4), np.float32)
    rgba[..., :3] = 1.0
    boxes = []
    for k in range(1, n + 1):
        r, c = divmod(k - 1, cols)
        x0 = int(round(gap + c * (sq + gap)))
        y0 = int(round(gap + r * (sq + label + gap) + label))
        x1, y1 = int(round(x0 + sq)), int(round(y0 + sq))
        levels[y0:y1, x0:x1] = k
        boxes.append((k, x0, y0, x1, y1))
        # label (CMYK black) above the square
        txt = f"{k}"
        fs = max(0.5, label / 30.0)
        th = max(1, int(label / 12))
        (tw, tht), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, fs, th)
        org = (x0 + int((sq - tw) / 2), y0 - int(label * 0.2))
        lab = np.zeros((h, w), np.uint8)
        cv2.putText(lab, txt, org, cv2.FONT_HERSHEY_SIMPLEX, fs, 255, th, cv2.LINE_AA)
        a = lab.astype(np.float32) / 255.0
        rgba[..., :3] *= (1 - a)[..., None]
        rgba[..., 3] = np.maximum(rgba[..., 3], a)
    mask = levels > 0
    seps = [Separation("CMYK labels", "rgb", rgba=rgba, channel_key="CMYK")]
    spot = s.spot_varnish if s.relief_ink == "varnish" else s.spot_white
    for k in range(1, n + 1):
        seps.append(Separation(f"Relief {k:02d}/{n}", "spot", mask=levels >= k, spot=spot,
                               tint=s.relief_tint / 100.0, channel_key=f"R{k}"))

    class _R:  # lightweight ReliefResult for preview
        pass
    rr = _R()
    rr.levels, rr.n_passes, rr.um_per_pass = levels, n, float(s.um_per_pass)
    rr.height = levels.astype(np.float32) / n
    rr.passes = [sp.mask for sp in seps[1:]]
    rr.stats = {"passes": n, "max_height_mm": n * s.um_per_pass / 1000.0}
    res = PrintResult(s, w, h, s.dpi, seps, rgba, mask, mask, rr,
                      [tr("Calibration: print, measure each square and enter the values in the tool.")],
                      {"boxes": boxes})
    return res


def fit_um_per_pass(measurements: Sequence[Tuple[int, float]]) -> Tuple[float, float, List[int]]:
    """
    measurements: [(passes, height_mm), ...]  (height above the surface)
    Returns (µm/pass, R², suspicious points).
    Removes outliers (>2.5 MAD) and fits again.
    """
    pts = [(int(k), float(v)) for k, v in measurements if k and v is not None and v > 0]
    if not pts:
        raise ValueError(tr("No measurements"))
    k = np.array([p[0] for p in pts], np.float64)
    hmm = np.array([p[1] for p in pts], np.float64)

    def fit(kk, hh):
        return float((kk * hh).sum() / max(1e-9, (kk * kk).sum()))

    a = fit(k, hmm)
    res = hmm - a * k
    mad = np.median(np.abs(res - np.median(res))) + 1e-9
    bad = np.abs(res) > 2.5 * 1.4826 * mad
    if bad.any() and (~bad).sum() >= 2:
        a = fit(k[~bad], hmm[~bad])
        # re-check against the clean fit (relative error > 25%)
        bad = np.abs(hmm - a * k) > 0.25 * a * k + 0.005
    pred = a * k
    ss_res = ((hmm - pred) ** 2).sum()
    ss_tot = ((hmm - hmm.mean()) ** 2).sum() + 1e-12
    r2 = float(1 - ss_res / ss_tot)
    return a * 1000.0, r2, [int(x) for x in k[bad]]
