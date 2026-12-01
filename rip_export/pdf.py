"""
pdf.py - Minimal, fully controlled PDF 1.6 writer for RIP.

Why a custom one: libraries (fpdf/reportlab) do not produce correct
Separation + overprint + stencil masks. Here every layer is:

  CMYK/colour : 8-bit CMYK image, ICCBased ISO Coated v2 (ECI) + SMask (like CorelDRAW)
  Spot (White / RDG_GLOSS) : vector path (f*) filled with a Separation (alternate Lab)
                              at the requested tint, with overprint (/OP /op true, /OPM 1)
                              -> ink ONLY where mask = 1, no knockout of CMYK.
                              Very detailed masks (halftone) -> 1-bit /ImageMask stencil
  CutContour : vector path, 0.25pt stroke in Separation "CutContour", overprint

Each layer goes into its own Optional Content Group (layer) so it can be
shown/hidden in Acrobat/Illustrator and recognised by Flexi.

Layout:
  single : everything on one page (drawing order = print order, bottom -> top)
  pages  : one page per layer (same size -> perfect registration)
  files  : one PDF per layer
If there are duplicate channels (e.g. 8 RDG_GLOSS passes or 2 CMYK on double-sided)
single automatically becomes pages, otherwise the RIP would merge them into one.
"""
import os
import zlib
import numpy as np
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from core.i18n import tr

PT_PER_MM = 72.0 / 25.4

# Alternate spot colour in Lab (like CorelDRAW): only for on-screen display
SPOT_LAB = {
    "White": (92.0, -8.0, -18.0),
    "RDG_GLOSS": (66.667, -10.0, -11.0),
    "CutContour": (50.0, 80.0, -10.0),
}
LAB_WP = "/WhitePoint [0.9637 1 0.8241] /Range [-128 127 -128 127]"

# point limit for vector output (above it -> 1-bit stencil, e.g. halftone dots)
MAX_VECTOR_POINTS = 1_500_000


def _profile_path():
    import sys
    for base in (getattr(sys, "_MEIPASS", None), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))):
        if base:
            p = os.path.join(base, "profiles", "ISOcoated_v2_eci.icc")
            if os.path.exists(p):
                return p
    return None


_XFORM = None


def rgb_to_cmyk(rgb_u8: np.ndarray) -> np.ndarray:
    """sRGB -> CMYK (ISO Coated v2, perceptual). Without the profile: simple GCR formula."""
    global _XFORM
    prof = _profile_path()
    if prof:
        from PIL import Image, ImageCms
        if _XFORM is None:
            _XFORM = ImageCms.buildTransform(ImageCms.createProfile("sRGB"), ImageCms.getOpenProfile(prof),
                                             "RGB", "CMYK", renderingIntent=ImageCms.Intent.PERCEPTUAL)
        out = ImageCms.applyTransform(Image.fromarray(rgb_u8, "RGB"), _XFORM)
        return np.asarray(out, dtype=np.uint8)
    f = rgb_u8.astype(np.float32) / 255.0
    k = 1 - f.max(-1)
    d = np.maximum(1 - k, 1e-4)[..., None]
    cmy = (1 - f - k[..., None]) / d
    return (np.dstack([cmy, k]) * 255 + 0.5).astype(np.uint8)


def mask_paths(mask: np.ndarray, scale: float, page_h: float):
    """
    Mask -> vector path (PDF ops) for even-odd fill (f* / W*).
    Returns (ops, point count). Coordinates lie on pixel boundaries.
    """
    import cv2
    m = np.pad(mask.astype(np.uint8), 1)
    # upsample x2 nearest: contours fall exactly on pixel edges
    m2 = cv2.resize(m, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
    cnts, _ = cv2.findContours(m2, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    total = sum(len(c) for c in cnts)
    if total > MAX_VECTOR_POINTS:
        return None, total
    out = []
    s = scale / 2.0
    for c in cnts:
        if len(c) < 3:
            continue
        p = c.reshape(-1, 2).astype(np.float64)
        # boundary pixel (x2) -> pixel edge on the original grid, -1 for padding
        q = np.ceil(p / 2.0) - 1.0
        x = q[:, 0] * scale
        y = page_h - q[:, 1] * scale
        out.append(f"{x[0]:.3f} {y[0]:.3f} m")
        out.extend(f"{a:.3f} {b:.3f} l" for a, b in zip(x[1:], y[1:]))
        out.append("h")
    return "\n".join(out), total


@dataclass
class Layer:
    name: str                          # displayed layer name
    kind: str                          # "rgb" | "spot" | "cut" | "text"
    rgba: Optional[np.ndarray] = None  # for rgb: [H,W,4] float 0..1 or uint8
    mask: Optional[np.ndarray] = None  # for spot: bool [H,W]
    spot: str = ""                     # Separation name
    tint: float = 1.0                  # 0..1
    overprint: bool = True
    paths_mm: List[np.ndarray] = field(default_factory=list)   # for cut
    texts: List[Tuple[float, float, float, str]] = field(default_factory=list)  # (x_mm, y_mm, size_pt, text)
    channel_key: str = ""              # for detecting duplicate channels
    cmyk: Optional[np.ndarray] = None  # pre-screened CMYK uint8 [H,W,4] (written as-is, DeviceCMYK)

    def key(self):
        """RIP channel: layers with the same key merge into one pass if on the same page."""
        return "CMYK" if self.kind in ("rgb", "text") else self.spot


def _fmt(x: float) -> str:
    s = f"{x:.4f}".rstrip("0").rstrip(".")
    return s if s not in ("", "-0") else "0"


class _Doc:
    def __init__(self):
        self.objs: List[Optional[bytes]] = [None]  # 1-based

    def reserve(self) -> int:
        self.objs.append(None)
        return len(self.objs) - 1

    def put(self, num: int, body: bytes):
        self.objs[num] = body

    def add(self, body: bytes) -> int:
        n = self.reserve()
        self.put(n, body)
        return n

    def stream(self, dict_body: str, data: bytes, compress=True) -> int:
        if compress:
            data = zlib.compress(data, 6)
            dict_body += " /Filter /FlateDecode"
        return self.add(f"<< {dict_body} /Length {len(data)} >>\nstream\n".encode("latin-1") + data + b"\nendstream")

    def write(self, path: str, root: int, info: int):
        out = bytearray(b"%PDF-1.6\n%\xe2\xe3\xcf\xd3\n")
        offs = [0] * len(self.objs)
        for i in range(1, len(self.objs)):
            offs[i] = len(out)
            out += f"{i} 0 obj\n".encode() + self.objs[i] + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(self.objs)}\n0000000000 65535 f \n".encode()
        for i in range(1, len(self.objs)):
            out += f"{offs[i]:010d} 00000 n \n".encode()
        out += f"trailer\n<< /Size {len(self.objs)} /Root {root} 0 R /Info {info} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(out)
        os.replace(tmp, path)


def _pdf_str(s: str) -> str:
    try:
        s.encode("latin-1")
        return "(" + s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")"
    except UnicodeEncodeError:
        return "<FEFF" + s.encode("utf-16-be").hex().upper() + ">"


def _pdf_name(s: str) -> str:
    out = []
    for ch in s:
        o = ord(ch)
        if 33 <= o <= 126 and ch not in "#()<>[]{}/%":
            out.append(ch)
        else:
            out.extend(f"#{b:02X}" for b in ch.encode("utf-8"))
    return "/" + "".join(out)


class _Writer:
    def __init__(self, w_px: int, h_px: int, dpi: int):
        self.doc = _Doc()
        self.w_px, self.h_px, self.dpi = w_px, h_px, dpi
        self.W = w_px / dpi * 72.0
        self.H = h_px / dpi * 72.0
        self.sep_cache = {}
        self.ocgs = []           # (num, name)
        self.gs_op = self.doc.add(b"<< /Type /ExtGState /OP true /op true /OPM 1 >>")
        self.gs_ko = self.doc.add(b"<< /Type /ExtGState /OP false /op false /OPM 0 >>")
        self.font = None

    def separation(self, name: str) -> int:
        if name not in self.sep_cache:
            c = SPOT_LAB.get(name, (50.0, 0.0, 0.0))
            fn = self.doc.add((f"<< /FunctionType 2 /Domain [0 1] /C0 [100 0 0] "
                               f"/C1 [{' '.join(_fmt(v) for v in c)}] /N 1 >>").encode("latin-1"))
            self.sep_cache[name] = self.doc.add(
                f"[/Separation {_pdf_name(name)} [/Lab << {LAB_WP} >>] {fn} 0 R]".encode("latin-1"))
        return self.sep_cache[name]

    def icc_cmyk(self):
        """ICCBased CMYK (ISO Coated v2) or None if the profile is missing -> DeviceCMYK."""
        if not hasattr(self, "_icc"):
            self._icc = None
            p = _profile_path()
            if p:
                with open(p, "rb") as f:
                    s = self.doc.stream("/N 4 /Alternate /DeviceCMYK", f.read())
                self._icc = self.doc.add(f"[/ICCBased {s} 0 R]".encode())
        return self._icc

    def ocg(self, name: str) -> int:
        n = self.doc.add(f"<< /Type /OCG /Name {_pdf_str(name)} /Intent [/View /Design] >>".encode("latin-1"))
        self.ocgs.append((n, name))
        return n

    def image_cmyk_screened(self, cmyk: np.ndarray, alpha: np.ndarray) -> int:
        """Pre-screened CMYK (only 0/100%): DeviceCMYK so the RIP does not re-convert it,
        1-bit mask so only the dots are printed."""
        h, w = cmyk.shape[:2]
        m = self.doc.stream(f"/Type /XObject /Subtype /Image /Width {w} /Height {h} "
                            f"/ImageMask true /BitsPerComponent 1 /Decode [1 0]",
                            np.packbits(alpha > 0.5, axis=1).tobytes())
        d = (f"/Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceCMYK "
             f"/BitsPerComponent 8 /Interpolate false /Mask {m} 0 R")
        return self.doc.stream(d, np.ascontiguousarray(cmyk, dtype=np.uint8).tobytes())

    def image_rgb(self, rgba: np.ndarray) -> int:
        a = rgba
        if a.dtype != np.uint8:
            a = (np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)
        h, w = a.shape[:2]
        rgb = np.ascontiguousarray(a[..., :3])
        alpha = np.ascontiguousarray(a[..., 3]) if a.shape[2] == 4 else None
        smask = None
        if alpha is not None and alpha.min() < 255:
            # colour in transparent areas -> white (no effect, but a clean preview)
            rgb = rgb.copy()
            rgb[alpha == 0] = 255
            smask = self.doc.stream(f"/Type /XObject /Subtype /Image /Width {w} /Height {h} "
                                    f"/ColorSpace /DeviceGray /BitsPerComponent 8", alpha.tobytes())
        # CMYK with embedded ISO Coated v2 (like CorelDRAW) -> Flexi does not re-convert from RGB
        cmyk = rgb_to_cmyk(rgb)
        if alpha is not None:
            cmyk = cmyk.copy()
            cmyk[alpha == 0] = 0
        icc = self.icc_cmyk()
        cs = f"{icc} 0 R" if icc else "/DeviceCMYK"
        d = f"/Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace {cs} /BitsPerComponent 8"
        if smask:
            d += f" /SMask {smask} 0 R"
        return self.doc.stream(d, np.ascontiguousarray(cmyk).tobytes())

    def image_stencil(self, mask: np.ndarray) -> int:
        h, w = mask.shape
        bits = np.packbits(mask.astype(bool), axis=1)  # 1 = paint (Decode [1 0])
        return self.doc.stream(f"/Type /XObject /Subtype /Image /Width {w} /Height {h} "
                               f"/ImageMask true /BitsPerComponent 1 /Decode [1 0]", bits.tobytes())

    def font_helv(self) -> int:
        if self.font is None:
            self.font = self.doc.add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        return self.font

    def layer_ops(self, L: Layer, res: dict, idx: int) -> str:
        oc = self.ocg(L.name)
        res.setdefault("Properties", {})[f"oc{idx}"] = oc
        ops = [f"/OC /oc{idx} BDC", "q"]
        W, H = _fmt(self.W), _fmt(self.H)
        if L.kind == "rgb":
            if L.cmyk is not None:
                al = L.rgba[..., 3] if L.rgba is not None else L.cmyk.any(-1)
                if al.dtype == np.uint8:
                    al = al / 255.0
                im = self.image_cmyk_screened(L.cmyk, al)
            else:
                im = self.image_rgb(L.rgba)
            res.setdefault("XObject", {})[f"Im{idx}"] = im
            # overprint: the CMYK image does NOT knock out the spots (White) underneath
            res.setdefault("ExtGState", {})["GSop"] = self.gs_op
            ops += ["/GSop gs", f"{W} 0 0 {H} 0 0 cm", f"/Im{idx} Do"]
        elif L.kind == "spot":
            if L.mask is None or not L.mask.any():
                ops = [f"/OC /oc{idx} BDC", "q"]
            else:
                cs = self.separation(L.spot)
                res.setdefault("ColorSpace", {})[f"CS{idx}"] = cs
                gs = "GSop" if L.overprint else "GSko"
                res.setdefault("ExtGState", {})[gs] = self.gs_op if L.overprint else self.gs_ko
                ops += [f"/{gs} gs", f"/CS{idx} cs {_fmt(L.tint)} scn"]
                # vector fill (like CorelDRAW: path + f*). Very detailed -> 1-bit stencil
                path_ops, _n = mask_paths(L.mask, 72.0 / self.dpi, self.H)
                if path_ops:
                    ops += [path_ops, "f*"]
                else:
                    im = self.image_stencil(L.mask)
                    res.setdefault("XObject", {})[f"Im{idx}"] = im
                    ops += [f"{W} 0 0 {H} 0 0 cm", f"/Im{idx} Do"]
        elif L.kind == "cut":
            cs = self.separation(L.spot or "CutContour")
            res.setdefault("ColorSpace", {})[f"CS{idx}"] = cs
            res.setdefault("ExtGState", {})["GSop"] = self.gs_op
            ops += ["/GSop gs", f"/CS{idx} CS 1 SCN", "0 w", "1 j 1 J"]   # Flexi: CutContour = zero-width stroke
            for p in L.paths_mm:
                if len(p) < 2:
                    continue
                pts = [(x * PT_PER_MM, self.H - y * PT_PER_MM) for x, y in p]
                ops.append(f"{_fmt(pts[0][0])} {_fmt(pts[0][1])} m")
                ops += [f"{_fmt(x)} {_fmt(y)} l" for x, y in pts[1:]]
                ops.append("h")
            ops.append("S")
        elif L.kind == "text":
            f = self.font_helv()
            res.setdefault("Font", {})["F1"] = f
            ops += ["0 0 0 1 k"]
            for x, y, size, txt in L.texts:
                safe = txt.encode("cp1252", "replace").decode("cp1252")
                ops.append(f"BT /F1 {_fmt(size)} Tf {_fmt(x * PT_PER_MM)} {_fmt(self.H - y * PT_PER_MM)} Td "
                           f"{_pdf_str(safe)} Tj ET")
        ops += ["Q", "EMC"]
        return "\n".join(ops)

    @staticmethod
    def res_dict(res: dict) -> str:
        parts = []
        for cat, items in res.items():
            inner = " ".join(f"/{k} {v} 0 R" for k, v in items.items())
            parts.append(f"/{cat} << {inner} >>")
        return "<< " + " ".join(parts) + " >>"

    def finish(self, path: str, pages_layers: List[List[Layer]], title: str, meta: str):
        pages_root = self.doc.reserve()
        kids = []
        idx = 0
        for layers in pages_layers:
            res = {}
            content = []
            for L in layers:
                idx += 1
                content.append(self.layer_ops(L, res, idx))
            cnum = self.doc.stream("", "\n".join(content).encode("latin-1"))
            W, H = _fmt(self.W), _fmt(self.H)
            pg = self.doc.add((f"<< /Type /Page /Parent {pages_root} 0 R /MediaBox [0 0 {W} {H}] "
                               f"/TrimBox [0 0 {W} {H}] /Resources {self.res_dict(res)} "
                               f"/Contents {cnum} 0 R >>").encode("latin-1"))
            kids.append(pg)
        self.doc.put(pages_root, f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode())
        ocg_refs = " ".join(f"{n} 0 R" for n, _ in self.ocgs)
        cat = self.doc.add((f"<< /Type /Catalog /Pages {pages_root} 0 R /PageMode /UseOC "
                            f"/OCProperties << /OCGs [{ocg_refs}] /D << /Order [{ocg_refs}] /ON [{ocg_refs}] >> >> >>").encode())
        info = self.doc.add((f"<< /Title {_pdf_str(title)} /Creator (DTF Studio Pro) /Producer (DTF Studio Pro PDF) "
                             f"/Subject {_pdf_str(meta)} >>").encode("latin-1"))
        self.doc.write(path, cat, info)


def write_layers_pdf(path: str, layers: List[Layer], dpi: int, layout: str = "single",
                     title: str = "", meta: str = "") -> List[str]:
    """
    Writes PDF(s). All raster layers must have the same px size.
    Returns the list of files written.
    """
    layers = [L for L in layers if L is not None]
    if not layers:
        raise ValueError(tr("No layers to export"))
    shp = None
    for L in layers:
        a = L.rgba if L.kind == "rgb" else (L.mask if L.kind == "spot" else None)
        if a is not None:
            shp = a.shape[:2] if shp is None else shp
            if a.shape[:2] != shp:
                raise ValueError(tr("Layer '{name}' has a different size {size} than {ref}",
                                    name=L.name, size=a.shape[:2], ref=shp))
    if shp is None:
        raise ValueError(tr("At least one raster layer is required"))
    h, w = shp

    keys = [L.key() for L in layers if L.kind != "text"]
    if layout == "single" and len(keys) != len(set(keys)):
        layout = "pages"

    base, _ = os.path.splitext(path)
    written = []
    if layout == "files":
        for i, L in enumerate(layers, 1):
            safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in L.name)
            p = f"{base}_{i:02d}_{safe}.pdf"
            wr = _Writer(w, h, dpi)
            wr.finish(p, [[L]], f"{title} - {L.name}", meta)
            written.append(p)
    else:
        wr = _Writer(w, h, dpi)
        groups = [layers] if layout == "single" else [[L] for L in layers]
        wr.finish(path, groups, title, meta + f" | layout={layout}")
        written.append(path)
    return written
