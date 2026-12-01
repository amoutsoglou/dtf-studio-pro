"""
advisor.py - Settings suggestions.

1. analyze_image(): measurements without AI (transparency, background, contrast, detail,
   thin lines, dark spots) -> rules -> suggestions with reasoning.
2. ai_suggest(): sends the measurements (+ thumbnail if the model can see)
   to the LLM and gets JSON with changes. Only known fields with limits are accepted.
"""
import io
import json
import numpy as np
import cv2
from typing import Dict, List, Tuple

from core.settings import JobSettings, MODES

# fields the AI is allowed to change + limits
ALLOWED = {
    "white_choke_mm": (0.0, 1.0), "white_passes": (1, 4), "white_tint": (0, 100),
    "varnish_tint": (0, 100), "varnish_spread_mm": (0, 2), "varnish_seal_passes": (1, 3),
    "border_mm": (0, 10), "border_smooth_mm": (0, 5),
    "ht_lpi": (20, 85), "ht_angle": (0, 90), "dot_gain": (0, 30),
    "relief_height_mm": (0.05, 3.0), "volume_mm": (0.3, 15), "detail_weight": (0, 1),
    "detail_mm": (0.2, 5), "luma_weight": (0, 1), "relief_gamma": (0.3, 3), "relief_blur_mm": (0, 2),
    "relief_cut": (0, 0.5), "relief_base": (0, 0.8), "edge_slope_mm": (0, 3), "regions_k": (2, 12),
    "bg_tolerance": (0.02, 0.5), "knockout_level": (0, 0.5),
}
ENUMS = {
    "relief_source": ("hybrid", "volume", "luma", "detail", "edges"),
    "ht_mode": ("am", "fm", "bayer", "threshold"),
    "ht_shape": ("round", "ellipse", "square", "line", "cross", "dash", "wave", "crosswave",
                 "dashwave", "circles"),
    "bg_mode": ("none", "auto", "white", "black"),
    "border_style": ("white", "clear", "none"),
}
BOOLS = ("knockout_black", "halftone_alpha", "volume_regions", "relief_invert", "cut_contour")


def analyze_image(rgba: np.ndarray) -> Dict:
    h, w = rgba.shape[:2]
    sc = min(1.0, 800 / max(h, w))
    a = cv2.resize(rgba.astype(np.float32), (max(1, int(w * sc)), max(1, int(h * sc))),
                   interpolation=cv2.INTER_AREA) if sc < 1 else rgba.astype(np.float32)
    rgb, al = a[..., :3], a[..., 3]
    L = rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722
    m = al > 0.04
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    bstd = float(border.std(0).mean())
    bmean = border.mean(0)
    semi = float(((al > 0.04) & (al < 0.96)).sum() / max(1, m.sum()))
    g = (np.clip(L, 0, 1) * 255).astype(np.uint8)
    edges = cv2.Canny(g, 40, 120) > 0
    lap = float(cv2.Laplacian(L, cv2.CV_32F)[m].var()) if m.any() else 0.0
    # thin lines: what disappears with 3px opening
    thin = 0.0
    if m.any():
        op = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0
        thin = float((m & ~op).sum() / m.sum())
    sat = rgb.max(-1) - rgb.min(-1)
    n_colors = len(np.unique((rgb[m] * 7).astype(np.uint8).reshape(-1, 3), axis=0)) if m.any() else 0
    return {
        "size_px": [w, h],
        "has_alpha": bool(al.min() < 0.99),
        "art_fraction": round(float(m.mean()), 3),
        "semi_transparent": round(semi, 3),
        "border_uniform": bstd < 0.03,
        "border_rgb": [round(float(x), 2) for x in bmean],
        "mean_luma": round(float(L[m].mean()) if m.any() else 0, 3),
        "contrast": round(float(L[m].std()) if m.any() else 0, 3),
        "dark_fraction": round(float((L[m] < 0.12).mean()) if m.any() else 0, 3),
        "edge_density": round(float(edges[m].mean()) if m.any() else 0, 3),
        "detail": round(lap * 1000, 2),
        "thin_lines": round(thin, 3),
        "saturation": round(float(sat[m].mean()) if m.any() else 0, 3),
        "palette_size": int(n_colors),
        "photo_like": bool(n_colors > 120 and lap * 1000 > 2),
    }


def rule_suggest(info: Dict, s: JobSettings) -> Tuple[Dict, List[str]]:
    from core.i18n import tr
    ch, why = {}, []
    if not info["has_alpha"] and info["border_uniform"]:
        b = info["border_rgb"]
        mode = "white" if min(b) > 0.9 else ("black" if max(b) < 0.1 else "auto")
        ch["bg_mode"] = mode
        why.append(tr("No transparency and background is uniform: remove background ({mode}).", mode=mode))
    if info["thin_lines"] > 0.08:
        ch["white_choke_mm"] = min(s.white_choke_mm, 0.10)
        why.append(tr("Many thin lines: smaller white choke so they are not lost."))
    if s.mode in ("dtf", "gang"):
        if info["semi_transparent"] > 0.05:
            ch["halftone_alpha"] = True
            why.append(tr("Semi-transparent areas present: halftone on alpha for softer fabric hand."))
        if info["dark_fraction"] > 0.25:
            ch["knockout_black"] = True
            why.append(tr("Large dark areas: black knockout (fabric provides the black, softer hand)."))
    if s.is_relief:
        if info["photo_like"]:
            ch.update(relief_source="hybrid", detail_weight=0.45, volume_mm=max(2.0, s.volume_mm))
            why.append(tr("Photograph: hybrid relief with more detail."))
        elif info["palette_size"] < 40:
            ch.update(relief_source="volume", volume_regions=True, detail_weight=0.15,
                      regions_k=int(np.clip(info["palette_size"] // 3, 3, 8)))
            why.append(tr("Few colours (logo/cartoon): inflate per colour region."))
        if info["thin_lines"] > 0.08:
            ch["edge_slope_mm"] = 0.3
            ch["relief_blur_mm"] = 0.1
            why.append(tr("Thin lines: smaller edge ramp and blur to retain height."))
    return ch, why


def validate(changes: Dict) -> Dict:
    out = {}
    for k, v in (changes or {}).items():
        try:
            if k in ALLOWED:
                lo, hi = ALLOWED[k]
                v = float(v)
                v = min(hi, max(lo, v))
                out[k] = int(round(v)) if isinstance(lo, int) and isinstance(hi, int) else v
            elif k in ENUMS and str(v) in ENUMS[k]:
                out[k] = str(v)
            elif k in BOOLS:
                out[k] = bool(v) if not isinstance(v, str) else v.lower() in ("1", "true", "yes")
        except (TypeError, ValueError):
            continue
    return out


SYSTEM = """You are a UV DTF / DTF printing specialist (Grando 6090 UV flatbed with Flexi RIP, DTF 60cm roll).
You know: white choke, passes, varnish, relief with cumulative varnish passes, halftone, dot gain.
Answer in English, briefly and practically."""


def ai_suggest(cfg, rgba: np.ndarray, s: JobSettings, use_image=False) -> Tuple[Dict, str]:
    from ai.client import chat, extract_json
    from core.i18n import get_lang
    info = analyze_image(rgba)
    cur = {k: getattr(s, k) for k in list(ALLOWED) + list(ENUMS) + list(BOOLS) if hasattr(s, k)}
    lang_line = "Answer in Greek." if get_lang() == "el" else "Answer in English."
    prompt = (f"Mode: {s.mode} ({MODES[s.mode][1]}), machine {s.machine}, DPI {s.dpi}.\n"
              f"Image analysis: {json.dumps(info, ensure_ascii=False)}\n"
              f"Current settings: {json.dumps(cur, ensure_ascii=False)}\n"
              f"Allowed fields and limits: {json.dumps(ALLOWED)}; enums: {json.dumps(ENUMS)}; bool: {list(BOOLS)}\n"
              f'Reply ONLY with JSON: {{"changes": {{field: value}}, "reason": "explanation"}} {lang_line}')
    img = None
    if use_image:
        from PIL import Image
        h, w = rgba.shape[:2]
        sc = min(1.0, 512 / max(h, w))
        sm = cv2.resize(rgba, (max(1, int(w * sc)), max(1, int(h * sc))), interpolation=cv2.INTER_AREA)
        buf = io.BytesIO()
        Image.fromarray((np.clip(sm, 0, 1) * 255).astype(np.uint8), "RGBA").save(buf, "PNG")
        img = buf.getvalue()
    txt = chat(cfg, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
               img, json_mode=True)
    d = extract_json(txt)
    return validate(d.get("changes", {})), str(d.get("reason", ""))


def settings_context(s: JobSettings, result=None) -> str:
    """Summary for the chat so the assistant knows what the user is doing."""
    t = f"Current job: {MODES.get(s.mode, ('', s.mode))[1]}, DPI {s.dpi}, choke {s.white_choke_mm}mm, " \
        f"white {s.white_passes} passes, varnish {s.varnish_tint}%."
    if s.is_relief:
        t += f" Relief {s.relief_height_mm}mm, {s.um_per_pass}µm/pass, source {s.relief_source}."
    if result is not None:
        t += f" Sequence: {result.sequence_text()}. Size {result.width_mm:.0f}x{result.height_mm:.0f}mm."
        if result.warnings:
            t += " Warnings: " + "; ".join(result.warnings)
    return t
