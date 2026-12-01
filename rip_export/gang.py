"""
gang.py - Gang sheet on a roll (e.g. 60cm).

MaxRects (Best Short Side Fit) with optional 90° rotation.
No external libraries. The roll height is "infinite":
target = minimum film length.
"""
import os
import numpy as np
from dataclasses import dataclass
from typing import List, Tuple, Optional, Callable

from core.masks import mm_to_px


@dataclass
class Placement:
    item: int          # index of file
    copy: int
    x: int
    y: int
    w: int
    h: int
    rotated: bool


class MaxRects:
    def __init__(self, width: int, height: int):
        self.W, self.H = width, height
        self.free = [(0, 0, width, height)]

    def _score(self, w, h):
        best = None
        for fx, fy, fw, fh in self.free:
            if w <= fw and h <= fh:
                # lower y first (shorter roll length), then short side fit
                sc = (fy + h, min(fw - w, fh - h), fx)
                if best is None or sc < best[0]:
                    best = (sc, fx, fy)
        return best

    def insert(self, w, h, allow_rot=True) -> Optional[Tuple[int, int, bool]]:
        a = self._score(w, h)
        b = self._score(h, w) if allow_rot and w != h else None
        if a is None and b is None:
            return None
        if b is not None and (a is None or b[0] < a[0]):
            _, x, y = b
            self._place(x, y, h, w)
            return x, y, True
        _, x, y = a
        self._place(x, y, w, h)
        return x, y, False

    def _place(self, x, y, w, h):
        new = []
        for fx, fy, fw, fh in self.free:
            if x >= fx + fw or x + w <= fx or y >= fy + fh or y + h <= fy:
                new.append((fx, fy, fw, fh))
                continue
            if x > fx:
                new.append((fx, fy, x - fx, fh))
            if x + w < fx + fw:
                new.append((x + w, fy, fx + fw - x - w, fh))
            if y > fy:
                new.append((fx, fy, fw, y - fy))
            if y + h < fy + fh:
                new.append((fx, y + h, fw, fy + fh - y - h))
        # remove rectangles contained in others
        pruned = []
        for i, r in enumerate(new):
            contained = False
            for j, o in enumerate(new):
                if i != j and r[0] >= o[0] and r[1] >= o[1] and \
                        r[0] + r[2] <= o[0] + o[2] and r[1] + r[3] <= o[1] + o[3]:
                    if r != o or i > j:
                        contained = True
                        break
            if not contained and r[2] > 0 and r[3] > 0:
                pruned.append(r)
        self.free = pruned


def pack(sizes: List[Tuple[int, int, int]], roll_w: int, spacing: int, margin: int,
         rotate: bool = True) -> Tuple[List[Placement], int]:
    """
    sizes: [(w, h, copies)] in px. Returns (placements, total height px).
    """
    usable = roll_w - 2 * margin
    items = []
    for i, (w, h, n) in enumerate(sizes):
        if min(w, h) + spacing > usable + spacing:
            raise ValueError(tr("Artwork #{i} is wider than the roll", i=i + 1))
        for c in range(max(0, int(n))):
            items.append((i, c, w + spacing, h + spacing))
    # largest first
    items.sort(key=lambda t: (max(t[2], t[3]), t[2] * t[3]), reverse=True)
    mr = MaxRects(usable + spacing, 10 ** 8)
    out = []
    for i, c, w, h in items:
        fits_normal = w <= usable + spacing
        r = mr.insert(w, h, rotate or not fits_normal)
        if r is None:
            raise ValueError(tr("Artwork #{i} does not fit", i=i + 1))
        x, y, rot = r
        ww, hh = (h, w) if rot else (w, h)
        out.append(Placement(i, c, x + margin, y + margin, ww - spacing, hh - spacing, rot))
    total_h = max((p.y + p.h for p in out), default=0) + margin
    return out, total_h


def build_gang(paths: List[str], copies: List[int], s,
               progress: Optional[Callable[[str, float], None]] = None):
    """
    Builds a PrintResult (CMYK + White) for the whole sheet.
    Each artwork is processed through the pipeline (DTF: halftone, choke) without mirror,
    placed at its position, then the mirror is applied to the whole sheet at the end.
    """
    from core.pipeline import build_print, Separation, PrintResult
    from core.transform import mirror_horizontal
    sub = s.copy()
    sub.mirror = False
    sub.mode = "dtf"
    built = []
    for k, p in enumerate(paths):
        if progress:
            nm = os.path.basename(p) if isinstance(p, str) else f"#{k + 1}"
            progress(tr("Processing {nm}", nm=nm), 0.6 * k / max(1, len(paths)))
        r = build_print(p, sub)
        built.append(r)
    dpi = s.dpi
    roll = int(round(mm_to_px(s.roll_width_cm * 10, dpi)))
    sp = int(round(mm_to_px(s.gang_spacing_mm, dpi)))
    mg = int(round(mm_to_px(s.gang_margin_mm, dpi)))
    sizes = [(r.width_px, r.height_px, copies[i] if i < len(copies) else 1) for i, r in enumerate(built)]
    if progress:
        progress(tr("Nesting (placement)"), 0.7)
    places, H = pack(sizes, roll, sp, mg, s.gang_rotate)
    if H * roll > 600e6:
        raise ValueError(tr("The sheet is too large ({w}x{h} px). Reduce DPI or copies.", w=roll, h=H))
    color = np.zeros((H, roll, 4), np.float32)
    white = np.zeros((H, roll), bool)
    art = np.zeros((H, roll), bool)
    screened = sub.hti_mode != "none" and not sub.retro_enabled
    cmyk = np.zeros((H, roll, 4), np.uint8) if screened else None
    for pl in places:
        r = built[pl.item]
        csep = next(x for x in r.separations if x.kind == "rgb")
        c, ck = csep.rgba, csep.cmyk
        wsep = [x for x in r.separations if x.kind == "spot"]
        wm = wsep[0].mask if wsep else np.zeros(c.shape[:2], bool)
        am = r.art_mask
        if pl.rotated:
            c, wm, am = np.rot90(c), np.rot90(wm), np.rot90(am)
            ck = np.rot90(ck) if ck is not None else None
        ys, xs = slice(pl.y, pl.y + pl.h), slice(pl.x, pl.x + pl.w)
        reg = color[ys, xs]
        a = c[..., 3:4]
        reg[..., :3] = reg[..., :3] * (1 - a) + c[..., :3] * a
        reg[..., 3:4] = np.maximum(reg[..., 3:4], a)
        if cmyk is not None and ck is not None:
            on = a[..., 0] > 0.5
            cmyk[ys, xs][on] = ck[on]
        white[ys, xs] |= wm
        art[ys, xs] |= am
    seps = [Separation("CMYK", "rgb", rgba=color, channel_key="CMYK", cmyk=cmyk)]
    if s.white_enabled:
        seps.append(Separation("White", "spot", mask=white, spot=s.spot_white,
                               tint=s.white_tint / 100.0, channel_key="W"))
    art_rgba = color.copy()
    if s.mirror:
        for x in seps:
            if x.rgba is not None:
                x.rgba = mirror_horizontal(x.rgba)
            if x.cmyk is not None:
                x.cmyk = np.ascontiguousarray(x.cmyk[:, ::-1])
            if x.mask is not None:
                x.mask = mirror_horizontal(x.mask)
    used = sum(p.w * p.h for p in places)
    stats = {
        "placements": [(p.item, p.copy, p.x, p.y, p.w, p.h, p.rotated) for p in places],
        "length_cm": round(H / dpi * 2.54, 1),
        "efficiency": round(100.0 * used / max(1, roll * H), 1),
        "count": len(places),
    }
    if progress:
        progress(tr("Ready"), 1.0)
    st = s.copy()
    st.mode = "gang"
    return PrintResult(st, roll, H, dpi, seps, art_rgba, art, art, None, [], stats)
