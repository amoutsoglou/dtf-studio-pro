"""
pipeline.py - From image + JobSettings to print layers (Separations).

All layers have the SAME px size (same canvas) so they align perfectly
in the RIP. List order = print order.
"""
import os
import time
import numpy as np
import cv2
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Callable

from core.image_io import load_image, save_rgba, save_mask_binary, save_gray16
from core.bg_removal import remove_background
from core.transform import resize_to_cm, resize_to_pixels, mirror_horizontal, pad
from core.halftone import apply_halftone
from core.masks import (apply_choke, apply_spread, sticker_shape, contour_paths,
                        fill_holes, mm_to_px, remove_specks)
from core.settings import JobSettings, MODES
from core.i18n import tr


@dataclass
class Separation:
    name: str
    kind: str                              # rgb / spot / cut
    rgba: Optional[np.ndarray] = None
    mask: Optional[np.ndarray] = None
    spot: str = ""
    tint: float = 1.0
    paths_mm: List[np.ndarray] = field(default_factory=list)
    channel_key: str = ""
    note: str = ""
    cmyk: Optional[np.ndarray] = None      # pre-screened CMYK uint8 (image halftone)

    def coverage_mm2(self, dpi: int) -> float:
        px = (25.4 / dpi) ** 2
        if self.kind == "spot" and self.mask is not None:
            return float(self.mask.sum()) * px * self.tint
        if self.kind == "rgb" and self.rgba is not None:
            return float(self.rgba[..., 3].sum()) * px
        return 0.0


@dataclass
class PrintResult:
    settings: JobSettings
    width_px: int
    height_px: int
    dpi: int
    separations: List[Separation]
    art_rgba: np.ndarray                    # final image (no mirror) for preview
    art_mask: np.ndarray
    shape_mask: np.ndarray
    relief: object = None                   # relief.engine.ReliefResult
    warnings: List[str] = field(default_factory=list)
    stats: Dict = field(default_factory=dict)

    @property
    def width_mm(self):
        return self.width_px * 25.4 / self.dpi

    @property
    def height_mm(self):
        return self.height_px * 25.4 / self.dpi

    def sequence_text(self) -> str:
        return " → ".join(s.name for s in self.separations if s.kind != "cut") + \
            (" + CutContour" if any(s.kind == "cut" for s in self.separations) else "")


def _lum(rgb):
    return rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722


def _prepare(path_or_rgba, s: JobSettings, extra_pad_mm: float = 0.0) -> np.ndarray:
    rgba = load_image(path_or_rgba) if isinstance(path_or_rgba, str) else path_or_rgba.astype(np.float32)
    if s.bg_mode != "none":
        rgba = remove_background(rgba, s.bg_mode, s.bg_tolerance, s.bg_color, 0.0, s.dpi)
    if s.width_cm > 0 or s.height_cm > 0:
        rgba = resize_to_cm(rgba, s.width_cm or None, s.height_cm or None, s.dpi)
    if extra_pad_mm > 0:
        rgba = pad(rgba, int(np.ceil(mm_to_px(extra_pad_mm, s.dpi))) + 2)
    return np.ascontiguousarray(rgba, dtype=np.float32)


def _flip(sep: Separation) -> Separation:
    if sep.rgba is not None:
        sep.rgba = mirror_horizontal(sep.rgba)
    if sep.cmyk is not None:
        sep.cmyk = np.ascontiguousarray(sep.cmyk[:, ::-1])
    if sep.mask is not None:
        sep.mask = mirror_horizontal(sep.mask)
    return sep


def _cut_layer(shape: np.ndarray, s: JobSettings, w_px: int) -> Separation:
    m = shape
    if s.cut_offset_mm > 0:
        m = apply_spread(m, s.cut_offset_mm, s.dpi)
    elif s.cut_offset_mm < 0:
        m = apply_choke(m, -s.cut_offset_mm, s.dpi)
    paths = contour_paths(m, s.dpi)
    if s.mirror:
        wmm = w_px * 25.4 / s.dpi
        paths = [np.column_stack([wmm - p[:, 0], p[:, 1]]) for p in paths]
    return Separation("CutContour", "cut", spot=s.spot_cut, paths_mm=paths, channel_key="CUT")


def _ht(cov, s: JobSettings, solid_above: float, min_dot=None):
    return apply_halftone(cov, s.ht_mode, s.ht_lpi, s.ht_angle, s.ht_shape, s.dpi,
                          s.dot_gain / 100.0,
                          min_dot=s.alpha_threshold if min_dot is None else min_dot,
                          solid_above=solid_above, roughness=s.ht_roughness)


def _white_mask_from_alpha(alpha, s: JobSettings, soft: bool, sil_alpha=None):
    """White from alpha: solid inside, halftone on semi-transparent edges (if soft).
    sil_alpha: alpha for the choke outline (if alpha is already dots)."""
    if soft:
        m = _ht(alpha, s, 0.98)
    else:
        m = alpha > 0.5
    sil = alpha if sil_alpha is None else sil_alpha
    # choke ONLY on the outer outline (not on every dot -> otherwise they vanish)
    return m & apply_choke(sil > s.alpha_threshold, s.white_choke_mm, s.dpi)


def _apply_retro(rgba: np.ndarray, s: JobSettings):
    """Retro look: replaces RGB with a 1-4 ink simulation. Returns (rgba, RetroResult)."""
    from core.retro import apply_retro
    alpha = rgba[..., 3]
    rr = apply_retro(rgba[..., :3], s, s.dpi)
    out = rgba.copy()
    out[..., :3] = rr.rgb
    inside = alpha > s.alpha_threshold
    if s.retro_print_paper:
        out[..., 3] = np.where(inside, 1.0, 0.0)
    else:
        # paper = substrate/film: only the ink dots are printed
        out[..., 3] = np.where(inside & rr.ink_any, 1.0, 0.0)
    return out.astype(np.float32), rr


def _varnish_texture(rgba: np.ndarray, region: np.ndarray, s: JobSettings) -> np.ndarray:
    """Varnish texture mask from a pattern (lines/waves/dots/grain)."""
    from core.halftone import pattern_mask
    h, w = region.shape
    k = float(s.vtex_coverage) / 100.0
    if s.vtex_source in ("luma", "dark"):
        L = np.clip(_lum(rgba[..., :3]), 0, 1)
        cov = k * (L if s.vtex_source == "luma" else 1 - L)
    else:
        cov = np.full((h, w), k, np.float32)
    if s.vtex_pattern == "grain":
        from core.retro import _uniform_noise
        per = max(1.5, 25.4 / max(1.0, s.vtex_lpi) / 25.4 * s.dpi / 2)
        m = cov > _uniform_noise(h, w, per, int(s.retro_seed) + 400)
    else:
        m = pattern_mask(cov, s.vtex_pattern, s.vtex_lpi, s.vtex_angle, s.dpi, s.vtex_roughness)
    return m & region


def build_print(src, s: JobSettings, back_src=None,
                progress: Optional[Callable[[str, float], None]] = None) -> PrintResult:
    t0 = time.time()
    s = s.copy()
    warn: List[str] = []

    def prog(msg, f):
        if progress:
            progress(tr(msg), f)

    if s.mode == "calib":
        from relief.calibration import calibration_layers
        return calibration_layers(s)
    if s.mode not in MODES:
        raise ValueError(tr("Unknown mode: {mode}", mode=s.mode))

    prog("Loading image", 0.05)
    border = s.border_mm if s.border_style != "none" and s.mode in ("sticker", "sticker_relief") else 0.0
    rgba = _prepare(src, s, border + 1.0 if border > 0 else 0.0)
    h, w = rgba.shape[:2]
    if w * h > 400e6:
        raise ValueError(tr("Image too large ({w}x{h} px). Reduce DPI or size.", w=w, h=h))
    alpha = rgba[..., 3].copy()
    art = alpha > s.alpha_threshold
    if not art.any():
        raise ValueError(tr("The image is completely transparent (check background removal / threshold)."))
    if alpha.min() > 0.99 and s.mode in ("sticker", "sticker_relief", "dtf", "gang"):
        warn.append(tr("The image has no transparency: the whole rectangle will be printed. "
                       "Use background removal if needed."))
    orig_rgba = rgba
    retro = None
    if s.retro_enabled:
        prog("Retro look", 0.15)
        rgba, retro = _apply_retro(rgba, s)
        stats_retro = {f"Ink {i + 1} {hx}": round(c * 100, 1) for i, (hx, c) in
                       enumerate(zip(retro.inks, retro.coverage))}
    rgb = rgba[..., :3]
    # ink alpha: with retro it is already dots (no second halftone)
    ink_alpha = rgba[..., 3] if retro is not None else None
    screen_on = s.hti_mode != "none" and retro is None and s.mode != "double"
    if s.hti_mode != "none" and retro is not None:
        warn.append(tr("Image halftone is ignored while the retro look is on (retro is already dots)."))
    scr = None

    seps: List[Separation] = []
    shape = art
    relief_res = None

    # ---------------- DTF garment / gang ----------------
    if s.machine == "dtf" or s.mode in ("dtf", "gang"):
        prog("DTF separation", 0.3)
        a = alpha.copy()
        if s.knockout_black:
            L = _lum(rgb)
            lo, soft = s.knockout_level, max(1e-3, s.knockout_soft)
            a *= np.clip((L - lo) / soft, 0, 1)
        cmyk = None
        if screen_on:
            prog("Image halftone", 0.35)
            from core.screen import screen_image
            scr = screen_image(rgb, np.where(a > s.alpha_threshold, a, 0), s)
            a_out = scr.ink.astype(np.float32)
            rgb = scr.rgb
            cmyk = scr.cmyk
        elif ink_alpha is not None:
            a_out = ((ink_alpha > 0.5) & (a > 0.5)).astype(np.float32)
        elif s.halftone_alpha:
            a_out = _ht(a, s, 0.97).astype(np.float32)
        else:
            a_out = (a > 0.5).astype(np.float32)
        color = np.dstack([rgb, a_out]).astype(np.float32)
        seps.append(Separation("CMYK", "rgb", rgba=color, channel_key="CMYK", cmyk=cmyk))
        if s.white_enabled:
            # white under every colour dot (fabric shows between dots); choke only on the outer outline
            sil = apply_choke(a > s.alpha_threshold, s.white_choke_mm, s.dpi)
            wm = (a_out > 0.5) & sil
            if not s.halftone_alpha and ink_alpha is None and scr is None:
                wm = remove_specks(wm, 0.02, s.dpi)
            seps.append(Separation("White", "spot", mask=wm, spot=s.spot_white,
                                   tint=s.white_tint / 100.0, channel_key="W",
                                   note=tr("{n} pass(es) in the RIP", n=s.white_passes)))
        art = a_out > 0.5
        shape = art

    # ---------------- Double-sided ----------------
    elif s.mode == "double":
        prog("Double-sided", 0.3)
        if back_src is None:
            back_src = s.back_path or None
        if back_src is None:
            warn.append(tr("No back image given: using the front one."))
            back = rgba.copy()
        else:
            back = _prepare(back_src, s.copy())
            back = resize_to_pixels(back, w, h)
        back_m = mirror_horizontal(back)
        ba = back_m[..., 3] > s.alpha_threshold
        union = fill_holes(art | ba)
        seps.append(Separation("Back CMYK (mirror)", "rgb", rgba=back_m, channel_key="CMYK_BACK"))
        if s.white_enabled:
            wm = apply_choke(union, s.white_choke_mm, s.dpi)
            seps.append(Separation("White blocker", "spot", mask=wm, spot=s.spot_white,
                                   tint=s.white_tint / 100.0, channel_key="W",
                                   note=tr("{n} pass(es) in the RIP", n=s.white_passes)))
        seps.append(Separation("Front CMYK", "rgb", rgba=rgba, channel_key="CMYK"))
        if s.varnish_enabled:
            vm = apply_spread(art, s.varnish_spread_mm, s.dpi)
            seps.append(Separation("Varnish", "spot", mask=vm, spot=s.spot_varnish,
                                   tint=s.varnish_tint / 100.0, channel_key="V"))
        shape = union

    # ---------------- UV: sticker / relief ----------------
    else:
        if border > 0:
            prog("Sticker shape", 0.2)
            shape = sticker_shape(alpha, border, s.dpi, s.border_smooth_mm, s.alpha_threshold)
        else:
            shape = fill_holes(art) if s.mode != "photo_relief" else art

        if s.white_enabled:
            if s.border_style == "white":
                wm = apply_choke(shape, s.white_choke_mm, s.dpi)
            elif ink_alpha is not None:
                # retro: white only under the ink dots (paper = substrate)
                wm = (ink_alpha > 0.5) & apply_choke(art, s.white_choke_mm, s.dpi)
            else:
                # halftone on semi-transparent edges (like DTF): soft transition without a "plastic" look
                wm = _white_mask_from_alpha(alpha, s, s.white_soft_edges)
            seps.append(Separation("White", "spot", mask=wm, spot=s.spot_white,
                                   tint=s.white_tint / 100.0, channel_key="W",
                                   note=tr("{n} pass(es) in the RIP", n=s.white_passes)))
        color = rgba.copy()
        cmyk = None
        if screen_on:
            prog("Image halftone", 0.35)
            from core.screen import screen_image
            scr = screen_image(rgb, np.where(art, alpha, 0), s)
            color[..., :3] = scr.rgb
            ink = scr.ink & art
            color[..., 3] = ink
            cmyk = scr.cmyk * ink[..., None].astype(np.uint8)
        elif ink_alpha is not None:
            color[..., 3] = np.where(art, ink_alpha, 0)
        elif s.halftone_alpha:
            # UV halftone: shadows/glow as dots (AM/FM), firm edge without feathering
            dots = _ht(alpha, s, 0.97)
            color[..., 3] = np.where(art, dots, 0)
        else:
            color[..., 3] = np.where(art, alpha, 0)
        seps.append(Separation("CMYK", "rgb", rgba=color, channel_key="CMYK", cmyk=cmyk))

        if s.is_relief:
            prog("Computing relief", 0.45)
            from relief.engine import compute_relief
            relief_mask = art
            relief_res = compute_relief(orig_rgba, relief_mask, s.dpi, s)
            spot = s.spot_varnish if s.relief_ink == "varnish" else s.spot_white
            tint = s.relief_tint / 100.0   # same % as the calibration
            n = len(relief_res.passes)
            for i, m in enumerate(relief_res.passes, 1):
                seps.append(Separation(f"Relief {i:02d}/{n}", "spot", mask=m, spot=spot, tint=tint,
                                       channel_key=f"R{i}"))
            if relief_res.stats.get("max_height_mm", 0) <= 0:
                warn.append(tr("The relief came out empty: lower 'cut' or change the height source."))

        if s.vtex_enabled:
            prog("Varnish texture", 0.7)
            tm = _varnish_texture(orig_rgba, art, s)
            npass = max(1, int(s.vtex_passes))
            for i in range(npass):
                seps.append(Separation(f"Varnish texture {i + 1}/{npass}", "spot", mask=tm,
                                       spot=s.spot_varnish, tint=1.0, channel_key=f"T{i}",
                                       note=tr("pattern {p}", p=s.vtex_pattern)))
            if not tm.any():
                warn.append(tr("The varnish texture came out empty: increase the coverage."))

        if s.varnish_enabled:
            vbase = shape if s.border_style == "clear" else art
            vm = apply_spread(vbase, s.varnish_spread_mm, s.dpi)
            for i in range(max(1, s.varnish_seal_passes)):
                nm = "Varnish seal" if s.is_relief else "Varnish"
                if s.varnish_seal_passes > 1:
                    nm += f" {i + 1}"
                seps.append(Separation(nm, "spot", mask=vm, spot=s.spot_varnish,
                                       tint=s.varnish_tint / 100.0, channel_key=f"V{i}"))

    # ---------------- Cut line ----------------
    if s.cut_contour and s.mode in ("sticker", "sticker_relief"):
        prog("Cut line", 0.85)
        seps.append(_cut_layer(shape, s, w))

    if s.mirror:
        for sp in seps:
            if sp.kind != "cut":
                _flip(sp)

    # ---------------- Checks ----------------
    for sp in seps:
        if sp.kind == "spot" and sp.mask is not None and not sp.mask.any():
            warn.append(tr("Layer '{name}' is empty.", name=sp.name))
    if s.white_choke_mm > 0.6:
        warn.append(tr("Large white choke (>0.6mm): edges without white may be visible."))
    if s.dpi < 300:
        warn.append(tr("DPI < 300: low print quality."))

    stats = {
        "time_s": round(time.time() - t0, 2),
        "size_mm": (round(w * 25.4 / s.dpi, 1), round(h * 25.4 / s.dpi, 1)),
        "coverage_mm2": {sp.name: round(sp.coverage_mm2(s.dpi), 1) for sp in seps if sp.kind != "cut"},
    }
    if retro is not None:
        stats["retro_coverage_pct"] = stats_retro
    prog("Done", 1.0)
    return PrintResult(s, w, h, s.dpi, seps, rgba, art, shape, relief_res, warn, stats)


# ---------------------------------------------------------------- export

def export_result(res: PrintResult, out_pdf: str, layout: Optional[str] = None,
                  pngs: Optional[bool] = None) -> List[str]:
    """Writes a PDF for Flexi (+ optional PNG per layer). Returns the files."""
    from rip_export.pdf import Layer, write_layers_pdf
    s = res.settings
    layout = layout or s.layout
    layers = [Layer(name=sp.name, kind=sp.kind, rgba=sp.rgba, mask=sp.mask, spot=sp.spot,
                    tint=sp.tint, paths_mm=sp.paths_mm, channel_key=sp.channel_key, cmyk=sp.cmyk)
              for sp in res.separations]
    # Spot tint override from the Output form (if >0 Flexi Ink Manager keeps this)
    if s.spot_white_override_pct > 0:
        for L in layers:
            if L.kind == "spot" and L.spot == s.spot_white:
                L.tint = s.spot_white_override_pct / 100.0
    if s.spot_varnish_override_pct > 0:
        for L in layers:
            if L.kind == "spot" and L.spot == s.spot_varnish:
                L.tint = s.spot_varnish_override_pct / 100.0
    os.makedirs(os.path.dirname(os.path.abspath(out_pdf)) or ".", exist_ok=True)
    meta = f"mode={s.mode} dpi={s.dpi} seq={res.sequence_text()}"
    files = write_layers_pdf(out_pdf, layers, res.dpi, layout,
                             title=os.path.splitext(os.path.basename(out_pdf))[0], meta=meta)
    if pngs if pngs is not None else s.export_pngs:
        files += export_pngs(res, os.path.splitext(out_pdf)[0] + "_layers")
    return files


def export_pngs(res: PrintResult, folder: str) -> List[str]:
    os.makedirs(folder, exist_ok=True)
    out = []
    for i, sp in enumerate(res.separations, 1):
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in sp.name)
        p = os.path.join(folder, f"{i:02d}_{safe}.png")
        if sp.kind == "rgb":
            save_rgba(sp.rgba, p, res.dpi)
        elif sp.kind == "spot":
            save_mask_binary(sp.mask, p, res.dpi)
        else:
            continue
        out.append(p)
    if res.relief is not None:
        p = os.path.join(folder, "height_map_16bit.png")
        hm = res.relief.levels.astype(np.float32) / max(1, res.relief.n_passes)
        if res.settings.mirror:
            hm = mirror_horizontal(hm)
        save_gray16(hm, p, res.dpi)
        out.append(p)
    return out


def composite_preview(res: PrintResult, max_side: int = 1000, show_white=True,
                      show_varnish=True, film=(0.82, 0.84, 0.88)) -> np.ndarray:
    """Preview of the final result (no mirror). RGB uint8."""
    h, w = res.height_px, res.width_px
    sc = min(1.0, max_side / max(h, w))
    nw, nh = max(1, int(w * sc)), max(1, int(h * sc))

    def rs(a, nearest=False):
        a = a.astype(np.float32)
        if a.shape[1] != nw:
            # small shrink: nearest keeps the halftone dots sharp; large shrink: average
            ip = cv2.INTER_NEAREST if (nearest or sc >= 0.5) else cv2.INTER_AREA
            a = cv2.resize(a, (nw, nh), interpolation=ip)
        return a

    img = np.empty((nh, nw, 3), np.float32)
    img[:] = film
    # checker for transparent film
    yy, xx = np.mgrid[0:nh, 0:nw]
    chk = ((yy // 12 + xx // 12) % 2).astype(np.float32)[..., None]
    img = img * (0.94 + 0.06 * chk)
    for sp in res.separations:
        if sp.kind == "cut":
            continue
        if sp.kind == "rgb":
            a = sp.rgba
            if res.settings.mirror:
                a = mirror_horizontal(a)
            a = rs(a)
            al = a[..., 3:4]
            img = img * (1 - al) + a[..., :3] * al
        else:
            m = sp.mask
            if res.settings.mirror:
                m = mirror_horizontal(m)
            m = rs(m)[..., None] * sp.tint
            if sp.spot == res.settings.spot_white and show_white:
                img = img * (1 - m * 0.9) + 0.97 * m * 0.9
            elif show_varnish and sp.kind == "spot":
                img = img * (1 - m * 0.08) + m * 0.08
    out = (np.clip(img, 0, 1) * 255).astype(np.uint8)
    for sp in res.separations:
        if sp.kind == "cut":
            for p in sp.paths_mm:
                pts = p.copy()
                if res.settings.mirror:
                    pts[:, 0] = res.width_mm - pts[:, 0]
                px = (pts / 25.4 * res.dpi * sc).astype(np.int32)
                cv2.polylines(out, [px.reshape(-1, 1, 2)], True, (230, 0, 140), 1, cv2.LINE_AA)
    return out
