"""
settings.py - All settings of a job + defaults per machine/mode.

Print orders (documented):
  UV DTF sticker (Grando, A-film): White -> CMYK -> Varnish, Mirror OFF
      (the first layer touches the glue = bottom side, the varnish ends up on top)
  Relief: ... -> Varnish relief passes (cumulative) -> Varnish seal
  Double-sided (glass/acrylic): Back CMYK (mirror) -> White (blocker) -> Front CMYK -> Varnish
  DTF garments (PET film): CMYK -> White, Mirror ON
"""
import json
from dataclasses import dataclass, field, asdict, fields
from typing import Dict, List


MACHINES = {
    "uv": "UV Flatbed / UV DTF (Grando 6090)",
    "dtf": "DTF garments (60cm roll)",
}

# key: (machine, title, description) - plain English, translated with tr() where displayed
MODES = {
    "sticker":        ("uv",  "UV DTF sticker",            "White → CMYK → Varnish · Mirror OFF"),
    "sticker_relief": ("uv",  "Sticker with relief",       "White → CMYK → Varnish relief → Seal"),
    "photo_relief":   ("uv",  "Relief on object",          "(White) → CMYK → Varnish relief → Seal"),
    "double":         ("uv",  "Double-sided glass/acrylic", "Back(mirror) → White → Front → Varnish"),
    "calib":          ("uv",  "Height calibration",        "Squares 1…N passes → µm/pass"),
    "dtf":            ("dtf", "DTF garment",               "CMYK → White · Mirror ON · choke"),
    "gang":           ("dtf", "Gang sheet 60cm",            "Many designs on a roll · nesting"),
}

RELIEF_MODES = ("sticker_relief", "photo_relief", "calib")


@dataclass
class JobSettings:
    machine: str = "uv"
    mode: str = "sticker"

    # Size
    dpi: int = 720
    width_cm: float = 0.0          # 0 = from the file
    height_cm: float = 0.0
    size_lock_ratio: bool = False  # aspect lock: change one -> the other follows
    mirror: bool = False

    # Background
    bg_mode: str = "none"          # none/auto/white/black/color
    bg_color: str = "#ffffff"
    bg_tolerance: float = 0.12
    alpha_threshold: float = 0.04  # below this = transparent

    # White
    white_enabled: bool = True
    white_choke_mm: float = 0.18
    white_passes: int = 2
    white_tint: float = 100.0      # %
    white_soft_edges: bool = True  # halftone on semi-transparent edges

    # DTF specific
    knockout_black: bool = False   # black = fabric colour, not ink
    knockout_level: float = 0.10   # luminance
    knockout_soft: float = 0.08
    halftone_alpha: bool = True    # semi-transparency -> dots
    ht_mode: str = "am"            # am/fm/bayer/threshold
    ht_lpi: float = 45.0
    ht_angle: float = 22.5
    ht_shape: str = "round"        # round/ellipse/square/line/cross/dash/wave/crosswave/dashwave/circles
    ht_roughness: float = 0.0      # 0..100 organic dot edges
    dot_gain: float = 12.0         # %

    # Image halftone: the colours themselves become dots (pre-screened CMYK)
    hti_mode: str = "none"         # none/cmyk/fm/mono
    hti_lpi: float = 30.0
    hti_angle: float = 45.0        # K angle; C/M/Y are offset from it
    hti_shape: str = "round"
    hti_roughness: float = 0.0
    hti_contrast: float = 0.0      # -50..50
    hti_min_dot: float = 3.0       # % below this -> no dot (clean highlights)
    hti_color: str = "#000000"     # mono ink colour

    # 1-4 colour retro look (image effect before separation)
    retro_enabled: bool = False
    retro_inks: int = 2
    retro_ink1: str = "#1d2a4a"
    retro_ink2: str = "#d8452b"
    retro_ink3: str = "#f2b632"
    retro_ink4: str = "#2f8f83"
    retro_paper: str = "#f3ead8"
    retro_print_paper: bool = False  # True: the paper colour is printed too (whole area)
    retro_sep: str = "match"         # match/tint
    retro_auto_sort: bool = True
    retro_opaque_first: bool = False
    retro_multiply: float = 60.0     # % ink transparency
    retro_pattern: str = "round"     # shape or fm/solid
    retro_lpi: float = 25.0
    retro_angle: float = 15.0
    retro_roughness: float = 30.0
    retro_brightness: float = 0.0
    retro_contrast: float = 0.0
    retro_fade: float = 30.0
    retro_dust: float = 10.0
    retro_grain: float = 20.0
    retro_drift_mm: float = 0.0
    retro_seed: int = 1

    # Varnish texture from a pattern (UV)
    vtex_enabled: bool = False
    vtex_pattern: str = "line"       # halftone shapes or grain
    vtex_source: str = "fixed"       # fixed/luma/dark
    vtex_coverage: float = 40.0      # %
    vtex_lpi: float = 20.0
    vtex_angle: float = 45.0
    vtex_roughness: float = 0.0
    vtex_passes: int = 2

    # Varnish
    varnish_enabled: bool = True
    varnish_tint: float = 70.0     # %
    varnish_seal_passes: int = 1
    varnish_spread_mm: float = 0.0

    # Sticker
    border_mm: float = 3.0
    border_style: str = "white"    # white/clear/none
    border_smooth_mm: float = 1.0
    cut_contour: bool = True
    cut_offset_mm: float = 0.0

    # Relief
    relief_ink: str = "varnish"    # varnish/white
    relief_tint: float = 100.0     # % ink per relief pass (same as calibration)
    relief_source: str = "hybrid"  # hybrid/volume/luma/detail/edges/ai/file
    relief_height_mm: float = 0.5
    um_per_pass: float = 30.0      # from calibration
    passes_override: int = 0       # 0 = automatic from height/µm
    volume_mm: float = 3.0
    volume_regions: bool = True    # inflation per colour region
    regions_k: int = 6
    detail_mm: float = 1.0
    detail_weight: float = 0.35
    luma_weight: float = 0.0
    edge_width_mm: float = 0.4
    relief_gamma: float = 1.0
    relief_blur_mm: float = 0.15
    relief_invert: bool = False
    relief_base: float = 0.0       # 0..1
    relief_cut: float = 0.03       # 0..1
    edge_slope_mm: float = 0.6     # ramp at the edges (avoid head strike)
    min_island_mm2: float = 0.25   # remove small islands per pass
    pass_order: str = "bottom_up"  # bottom_up / top_down
    depth_file: str = ""
    ai_model: str = ""

    # Double-sided
    back_path: str = ""

    # Calibration
    calib_steps: int = 10
    calib_square_mm: float = 15.0
    calib_gap_mm: float = 4.0

    # Gang sheet
    roll_width_cm: float = 60.0
    gang_spacing_mm: float = 5.0
    gang_margin_mm: float = 5.0
    gang_rotate: bool = True
    gang_copies: Dict[str, int] = field(default_factory=dict)

    # Output
    layout: str = "single"         # single/pages/files
    spot_white: str = "White"
    spot_varnish: str = "RDG_GLOSS"
    spot_cut: str = "CutContour"
    spot_white_override_pct: float = 0.0      # 0 = from the White tab (white_tint)
    spot_varnish_override_pct: float = 0.0    # 0 = from the Varnish tab (varnish_tint)
    export_pngs: bool = False
    outdir: str = ""

    # ---- helpers ----
    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "JobSettings":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (d or {}).items() if k in names})

    def copy(self) -> "JobSettings":
        return JobSettings.from_dict(json.loads(json.dumps(self.to_dict())))

    @property
    def is_relief(self) -> bool:
        return self.mode in RELIEF_MODES

    def relief_passes(self) -> int:
        if self.passes_override > 0:
            return int(self.passes_override)
        um = max(1.0, float(self.um_per_pass))
        return max(1, int(round(self.relief_height_mm * 1000.0 / um)))


# Defaults per mode (applied when the mode changes)
MODE_DEFAULTS = {
    "sticker": dict(machine="uv", dpi=720, mirror=False, white_enabled=True, white_passes=2,
                    white_choke_mm=0.18, varnish_enabled=True, varnish_tint=70.0,
                    border_mm=3.0, border_style="white", cut_contour=True, halftone_alpha=True,
                    ht_lpi=45.0, ht_angle=22.5, dot_gain=12.0),
    "sticker_relief": dict(machine="uv", dpi=720, mirror=False, white_enabled=True, white_passes=2,
                           white_choke_mm=0.18, varnish_enabled=True, varnish_tint=70.0,
                           border_mm=3.0, border_style="white", cut_contour=True,
                           relief_height_mm=0.5, halftone_alpha=True,
                           ht_lpi=45.0, ht_angle=22.5, dot_gain=12.0),
    "photo_relief": dict(machine="uv", dpi=720, mirror=False, white_enabled=False,
                         varnish_enabled=True, varnish_tint=100.0, border_style="none",
                         cut_contour=False, relief_source="hybrid", relief_height_mm=0.6,
                         halftone_alpha=True, ht_lpi=45.0, ht_angle=22.5, dot_gain=12.0),
    "double": dict(machine="uv", dpi=720, mirror=False, white_enabled=True, white_passes=2,
                   white_choke_mm=0.25, varnish_enabled=True, varnish_tint=70.0,
                   border_style="none", cut_contour=False, halftone_alpha=True,
                   ht_lpi=45.0, ht_angle=22.5, dot_gain=12.0),
    "calib": dict(machine="uv", dpi=720, mirror=False, white_enabled=False, varnish_enabled=True,
                  varnish_tint=100.0, border_style="none", cut_contour=False, layout="pages"),
    "dtf": dict(machine="dtf", dpi=300, mirror=True, white_enabled=True, white_passes=1,
                white_choke_mm=0.15, varnish_enabled=False, border_style="none",
                cut_contour=False, halftone_alpha=True, ht_lpi=45.0, dot_gain=12.0),
    "gang": dict(machine="dtf", dpi=300, mirror=True, white_enabled=True, white_passes=1,
                 white_choke_mm=0.15, varnish_enabled=False, border_style="none",
                 cut_contour=False, halftone_alpha=True, ht_lpi=45.0, dot_gain=12.0),
}


def apply_mode_defaults(s: JobSettings, mode: str) -> JobSettings:
    s.mode = mode
    s.layout = "single"   # only calib changes it to pages
    for k, v in MODE_DEFAULTS.get(mode, {}).items():
        setattr(s, k, v)
    return s
