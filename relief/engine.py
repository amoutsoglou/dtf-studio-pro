"""
engine.py - Υπολογισμός ανάγλυφου.

Ροή:
 1. Πηγή ύψους (0..1) μέσα στη μάσκα του σχεδίου:
    - volume : "φούσκωμα" από την απόσταση από το περίγραμμα (θόλος), όπως
               το inflate των eufyMake/xTool. Με regions=True κάθε χρωματική
               περιοχή φουσκώνει χωριστά -> ξεχωρίζουν τα αντικείμενα.
    - detail : τοπική αντίθεση (high-pass της φωτεινότητας) -> υφή/λεπτομέρεια
    - luma   : φωτεινότητα (άσπρο = ψηλό), για λογότυπα/γκρι depth
    - edges  : ανάγλυφες γραμμές στα όρια (Canny) με πλάτος σε mm
    - hybrid : volume + detail*w + luma*w  (προεπιλογή)
    - ai     : Depth-Anything ONNX (αν υπάρχει onnxruntime + μοντέλο)
    - file   : δικός σου χάρτης ύψους (PNG 8/16-bit)
 2. Επεξεργασία: cut, gamma, invert, base, blur, ράμπα άκρων (slope)
 3. Κβάντιση σε N περάσματα (N = ύψος / µm ανά πέρασμα)
 4. Σωρευτικές μάσκες: πέρασμα k = pixels με επίπεδο >= k
    (το 1ο είναι το φαρδύτερο -> σταθερή πυραμίδα, χωρίς προεξοχές)
    + καθαρισμός νησίδων και εγγύηση ένθεσης (k ⊂ k-1).
"""
import os
import numpy as np
import cv2
from dataclasses import dataclass, field
from typing import List, Optional, Dict

from core.masks import mm_to_px, remove_specks


@dataclass
class ReliefResult:
    height: np.ndarray                 # 0..1 τελικό (μετά επεξεργασία)
    levels: np.ndarray                 # int 0..N
    passes: List[np.ndarray]           # bool μάσκες, σειρά εκτύπωσης
    n_passes: int                      # πλήθος περασμάτων
    um_per_pass: float
    stats: Dict = field(default_factory=dict)

    @property
    def height_mm(self) -> np.ndarray:
        return self.levels.astype(np.float32) * self.um_per_pass / 1000.0


def _lum(rgb: np.ndarray) -> np.ndarray:
    return (rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722).astype(np.float32)


def _blur(a: np.ndarray, sigma_px: float) -> np.ndarray:
    if sigma_px <= 0.3:
        return a
    return cv2.GaussianBlur(a.astype(np.float32), (0, 0), sigma_px)


def _masked_blur(a: np.ndarray, mask: np.ndarray, sigma_px: float) -> np.ndarray:
    """Blur που δεν "τραβάει" μηδενικά από έξω από τη μάσκα (normalized convolution)."""
    if sigma_px <= 0.3:
        return a
    m = mask.astype(np.float32)
    num = _blur(a * m, sigma_px)
    den = _blur(m, sigma_px)
    return np.where(den > 1e-4, num / np.maximum(den, 1e-4), 0).astype(np.float32)


def _norm(a: np.ndarray, mask: np.ndarray, lo_pct=0.5, hi_pct=99.5) -> np.ndarray:
    v = a[mask]
    if v.size == 0:
        return np.zeros_like(a, np.float32)
    lo, hi = np.percentile(v, lo_pct), np.percentile(v, hi_pct)
    if hi - lo < 1e-6:
        return np.where(mask, 1.0, 0.0).astype(np.float32)
    return np.clip((a - lo) / (hi - lo), 0, 1).astype(np.float32) * mask


def _dome(mask: np.ndarray, radius_px: float) -> np.ndarray:
    """Κυκλικό προφίλ: απότομο στην άκρη, επίπεδο μετά από radius."""
    m = np.pad(mask.astype(np.uint8), 1)
    d = cv2.distanceTransform(m, cv2.DIST_L2, 5)[1:-1, 1:-1]
    r = max(1.0, radius_px)
    t = np.clip(d / r, 0, 1)
    return np.sqrt(1 - (1 - t) ** 2).astype(np.float32)


def _color_regions(rgb: np.ndarray, mask: np.ndarray, k: int, min_px: int) -> np.ndarray:
    """K-means σε Lab (σε υποδειγματοληψία) -> ετικέτες περιοχών."""
    h, w = mask.shape
    lab = cv2.cvtColor((np.clip(rgb, 0, 1) * 255).astype(np.uint8), cv2.COLOR_RGB2LAB).astype(np.float32)
    lab = cv2.bilateralFilter(lab, 7, 20, 5)
    pts = lab[mask]
    if len(pts) < k * 10:
        return mask.astype(np.int32)
    sample = pts[np.random.default_rng(1).choice(len(pts), min(len(pts), 40000), replace=False)]
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 0.5)
    _, _, centers = cv2.kmeans(sample, k, None, crit, 2, cv2.KMEANS_PP_CENTERS)
    d = ((lab.reshape(-1, 1, 3) - centers.reshape(1, -1, 3)) ** 2).sum(-1)
    lbl = (np.argmin(d, 1).reshape(h, w) + 1).astype(np.int32)
    lbl[~mask] = 0
    lbl = cv2.medianBlur(lbl.astype(np.uint8), 5).astype(np.int32)
    lbl[~mask] = 0
    return lbl


def source_volume(rgb, mask, dpi, volume_mm=3.0, regions=True, regions_k=6) -> np.ndarray:
    r = mm_to_px(volume_mm, dpi)
    base = _dome(mask, r)
    if not regions:
        return base
    lbl = _color_regions(rgb, mask, regions_k, int(mm_to_px(1.0, dpi) ** 2))
    out = np.zeros(mask.shape, np.float32)
    for v in np.unique(lbl):
        if v == 0:
            continue
        rm = lbl == v
        n, cc, stats, _ = cv2.connectedComponentsWithStats(rm.astype(np.uint8), connectivity=8)
        for i in range(1, n):
            area = stats[i, cv2.CC_STAT_AREA]
            if area < (mm_to_px(0.8, dpi) ** 2):
                continue
            comp = cc == i
            # μικρότερες περιοχές -> μικρότερος θόλος (αναλογικά με το πάχος τους)
            thick = cv2.distanceTransform(np.pad(comp.astype(np.uint8), 1), cv2.DIST_L2, 5)[1:-1, 1:-1].max()
            rr = min(r, max(2.0, thick))
            dome = _dome(comp, rr) * min(1.0, 0.45 + thick / (2 * r + 1e-6))
            out = np.maximum(out, dome)
    # γενικός θόλος (χαμηλά) + περιοχές
    return np.maximum(out, base * 0.35) * mask


def source_detail(rgb, mask, dpi, detail_mm=1.0) -> np.ndarray:
    """Signed high-pass, κεντραρισμένο στο 0 (−1..1)."""
    L = _lum(rgb)
    hp = L - _masked_blur(L, mask, mm_to_px(detail_mm, dpi))
    v = np.abs(hp[mask])
    s = np.percentile(v, 98) if v.size else 1.0
    return np.clip(hp / max(s, 1e-4), -1, 1).astype(np.float32) * mask


def source_luma(rgb, mask, dpi) -> np.ndarray:
    return _norm(_lum(rgb), mask)


def source_edges(rgb, mask, dpi, width_mm=0.4) -> np.ndarray:
    g = (np.clip(_lum(rgb), 0, 1) * 255).astype(np.uint8)
    g = cv2.GaussianBlur(g, (0, 0), max(0.8, mm_to_px(0.08, dpi)))
    e = cv2.Canny(g, 30, 90) > 0
    # + περίγραμμα σχεδίου
    e |= (cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0)
    r = max(1, int(round(mm_to_px(width_mm, dpi) / 2)))
    e = cv2.dilate(e.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))) > 0
    prof = _blur(e.astype(np.float32), r / 2)
    return _norm(prof, mask)


def source_ai(rgb, mask, dpi, model_path: str) -> np.ndarray:
    try:
        import onnxruntime as ort
    except ImportError:
        raise RuntimeError("Για AI βάθος: pip install onnxruntime  (και μοντέλο Depth-Anything .onnx)")
    if not model_path or not os.path.exists(model_path):
        raise RuntimeError("Δεν βρέθηκε το μοντέλο .onnx (Ρυθμίσεις ανάγλυφου → AI μοντέλο)")
    sess = ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0]
    size = 518
    h, w = mask.shape
    x = cv2.resize(rgb.astype(np.float32), (size, size), interpolation=cv2.INTER_AREA)
    x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    out = np.squeeze(sess.run(None, {inp.name: x})[0]).astype(np.float32)
    out = cv2.resize(out, (w, h), interpolation=cv2.INTER_CUBIC)
    return _norm(out, mask)  # Depth-Anything: μεγάλη τιμή = κοντά = ψηλό


def source_file(mask, path: str) -> np.ndarray:
    from core.image_io import load_gray
    h, w = mask.shape
    return load_gray(path, (w, h)) * mask


def compute_height(rgba: np.ndarray, mask: np.ndarray, dpi: int, s) -> np.ndarray:
    """Επιστρέφει ύψος 0..1 (πριν την κβάντιση), μετά από όλη την επεξεργασία."""
    rgb = rgba[..., :3]
    src = s.relief_source
    if src == "volume":
        hgt = source_volume(rgb, mask, dpi, s.volume_mm, s.volume_regions, s.regions_k)
    elif src == "detail":
        hgt = np.clip(0.5 + 0.5 * source_detail(rgb, mask, dpi, s.detail_mm), 0, 1) * mask
    elif src == "luma":
        hgt = source_luma(rgb, mask, dpi)
    elif src == "edges":
        hgt = source_edges(rgb, mask, dpi, s.edge_width_mm)
    elif src == "ai":
        hgt = source_ai(rgb, mask, dpi, s.ai_model)
    elif src == "file":
        hgt = source_file(mask, s.depth_file)
    else:  # hybrid
        vol = source_volume(rgb, mask, dpi, s.volume_mm, s.volume_regions, s.regions_k)
        hgt = vol * (1 - 0.5 * s.detail_weight)
        if s.detail_weight > 0:
            det = source_detail(rgb, mask, dpi, s.detail_mm)
            hgt = hgt + s.detail_weight * 0.5 * det * (0.3 + 0.7 * vol)
        if s.luma_weight > 0:
            hgt = hgt + s.luma_weight * source_luma(rgb, mask, dpi)
        hgt = _norm(hgt, mask, 0.0, 99.8)

    hgt = np.clip(hgt, 0, 1).astype(np.float32)
    if s.relief_invert:
        hgt = (1 - hgt) * mask
    if s.relief_cut > 0:
        c = s.relief_cut
        hgt = np.clip((hgt - c) / (1 - c + 1e-6), 0, 1)
    if abs(s.relief_gamma - 1) > 1e-3:
        hgt = np.power(hgt, s.relief_gamma)
    if s.relief_base > 0:
        hgt = s.relief_base + (1 - s.relief_base) * hgt
    hgt = _masked_blur(hgt, mask, mm_to_px(s.relief_blur_mm, dpi))
    if s.edge_slope_mm > 0:
        ramp = _dome(mask, mm_to_px(s.edge_slope_mm, dpi))
        hgt = np.minimum(hgt, np.maximum(ramp, s.relief_base * ramp))
    return (np.clip(hgt, 0, 1) * mask).astype(np.float32)


def quantize_passes(height: np.ndarray, mask: np.ndarray, n: int, dpi: int,
                    min_island_mm2: float = 0.25, order: str = "bottom_up") -> tuple:
    """
    Κόψιμο σε N περάσματα: πέρασμα k = εκεί που ύψος >= k/N.
    Σωρευτικά: κάθε πέρασμα βρίσκεται μέσα στο προηγούμενο (το 1ο είναι το φαρδύτερο).
    Ο εκτυπωτής παίρνει ΜΟΝΟ τις μάσκες (μία σελίδα ανά πέρασμα): ταχύτητα, λάμπα UV κ.λπ.
    ρυθμίζονται στο Flexi / στον εκτυπωτή, όχι από το αρχείο.
    """
    n = max(1, int(n))
    levels = np.clip(np.rint(height * n), 0, n).astype(np.int32) * mask
    passes = []
    prev = None
    for k in range(1, n + 1):
        m = levels >= k
        if min_island_mm2 > 0:
            m = remove_specks(m, min_island_mm2, dpi)
        if prev is not None:
            m &= prev
        passes.append(m)
        prev = m
    # επίπεδα ίδια με τις καθαρισμένες μάσκες
    levels = np.sum(np.stack(passes, 0), 0).astype(np.int32) if passes else levels
    if order == "top_down":
        passes = passes[::-1]
    return levels, passes


def compute_relief(rgba: np.ndarray, mask: np.ndarray, dpi: int, s) -> ReliefResult:
    hgt = compute_height(rgba, mask, dpi, s)
    n = s.relief_passes()
    levels, passes = quantize_passes(hgt, mask, n, dpi, s.min_island_mm2, s.pass_order)
    px_mm2 = (25.4 / dpi) ** 2
    cov = [float(p.sum()) * px_mm2 for p in passes]
    um = float(s.um_per_pass)
    stats = {
        "passes": n,
        "max_height_mm": float(levels.max()) * um / 1000.0 if levels.size else 0.0,
        "area_mm2_per_pass": cov,
        # όγκος βερνικιού (mm³) = εμβαδόν * πάχος στρώσης (με tint)
        "ink_mm3": float(sum(cov)) * um / 1000.0 * (s.relief_tint / 100.0),
    }
    return ReliefResult(height=hgt, levels=levels, passes=passes, n_passes=n, um_per_pass=um, stats=stats)
