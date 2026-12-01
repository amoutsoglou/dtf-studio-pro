"""
main_window.py - Main window.

Left: settings in tabs (Job, White/Varnish, Sticker, Relief, Output)
Center: preview in tabs (Composition, Layers, Relief 3D, Levels, Section)
Bottom: status, warnings, cost

Live preview: every change -> (350ms delay) -> calculation at lower resolution in thread.
Export always runs at full resolution.
"""
import os
import threading
import time
import traceback
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import numpy as np

from core.settings import JobSettings, MODES, MACHINES, apply_mode_defaults
from core.image_io import load_image, ImageError
from jobflow.storage import load_json, save_json
from jobflow.materials import MaterialLibrary
from jobflow import history
from ui.widgets.form import SettingsForm, ScrollFrame, Tooltip
from ui.widgets.viewer import ImageViewer
from ui.threads import post, start_pump
from ui.theme import LINK, DIM, WIDGET, PANEL, FG
from core.halftone import SHAPE_LABELS
from core.i18n import tr, get_lang, LANGUAGES

APP_TITLE = "DTF Studio Pro"
PREVIEW_MAX_PX = 1400
IMG_PATTERN = "*.png *.jpg *.jpeg *.tif *.tiff *.webp *.bmp"


def img_types():
    """File dialog filters (built at call time so they follow the UI language)."""
    return [(tr("Images"), IMG_PATTERN), (tr("All files"), "*.*")]


class MainWindow:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title(APP_TITLE)
        root.geometry("1440x900")
        root.minsize(1100, 700)
        self._style()

        st = load_json("settings.json", {})
        self.s = JobSettings.from_dict(st.get("job", {})) if st.get("job") else apply_mode_defaults(JobSettings(), "sticker")
        self.recent = st.get("recent", [])
        self.path = None
        self.src_rgba = None
        self.result = None            # preview (low resolution)
        self.preview_dpi = self.s.dpi
        self._gen = 0
        self._busy = False
        self._pending = None
        self.materials = MaterialLibrary()
        self.section_row = 0.5

        self._build_menu()
        self._build_layout()
        self._bind_keys()
        self._mode_ui()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        start_pump(root)

    def _set_lang(self, lang: str):
        st = load_json("settings.json", {})
        st["lang"] = lang
        save_json("settings.json", st)
        messagebox.showinfo(APP_TITLE, tr("Restart the application to change the language."))

    # ================================================================== UI
    def _style(self):
        from ui.theme import apply_theme
        apply_theme(self.root)

    def _build_menu(self):
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=0)
        f.add_command(label=tr("Open image…"), accelerator="Ctrl+O", command=self.open_image)
        self.recent_menu = tk.Menu(f, tearoff=0)
        f.add_cascade(label=tr("Recent"), menu=self.recent_menu)
        f.add_separator()
        f.add_command(label=tr("Export PDF for Flexi…"), accelerator="Ctrl+E", command=self.export)
        f.add_command(label=tr("Export PNG layers…"), command=lambda: self.export(pngs_only=True))
        f.add_separator()
        f.add_command(label=tr("Save settings as…"), command=self.save_preset)
        f.add_command(label=tr("Load settings…"), command=self.load_preset)
        f.add_separator()
        f.add_command(label=tr("Exit"), command=self.on_close)
        m.add_cascade(label=tr("File"), menu=f)

        t = tk.Menu(m, tearoff=0)
        t.add_command(label=tr("Gang sheet (roll)…"), accelerator="Ctrl+G", command=self.open_gang)
        t.add_command(label=tr("Job queue (batch)…"), accelerator="Ctrl+B", command=self.open_queue)
        t.add_command(label=tr("Relief height calibration…"), command=self.open_calib)
        t.add_command(label=tr("Costing…"), accelerator="Ctrl+K", command=self.open_cost)
        t.add_command(label=tr("Materials…"), command=self.open_materials)
        t.add_command(label=tr("History…"), accelerator="Ctrl+H", command=self.open_history)
        m.add_cascade(label=tr("Tools"), menu=t)

        a = tk.Menu(m, tearoff=0)
        a.add_command(label=tr("Auto suggestions (no AI)"), command=lambda: self.suggest(False))
        a.add_command(label=tr("AI suggestions"), accelerator="Ctrl+I", command=lambda: self.suggest(True))
        a.add_command(label=tr("Assistant (chat)…"), accelerator="Ctrl+J", command=self.open_chat)
        a.add_command(label=tr("AI settings…"), command=self.open_ai_settings)
        m.add_cascade(label=tr("AI"), menu=a)

        v = tk.Menu(m, tearoff=0)
        v.add_command(label=tr("Fit"), accelerator="0", command=lambda: self._viewer().fit())
        v.add_command(label=tr("100%"), accelerator="1", command=lambda: self._viewer().zoom_100())
        v.add_command(label=tr("Refresh preview"), accelerator="F5", command=self.refresh)
        # Language submenu
        lang_menu = tk.Menu(v, tearoff=0)
        self.lang_var = tk.StringVar(value=get_lang())
        for code, name in LANGUAGES.items():
            lang_menu.add_radiobutton(label=name, value=code, variable=self.lang_var,
                                     command=lambda c=code: self._set_lang(c))
        v.add_cascade(label=tr("Language"), menu=lang_menu)
        m.add_cascade(label=tr("View"), menu=v)

        h = tk.Menu(m, tearoff=0)
        h.add_command(label=tr("Print sequence guide"), command=self.show_help)
        h.add_command(label=tr("Shortcuts"), command=self.show_keys)
        m.add_cascade(label=tr("Help"), menu=h)
        self.root.config(menu=m)
        self._fill_recent()

    def _build_layout(self):
        # ---- toolbar
        tb = ttk.Frame(self.root, padding=(6, 4))
        tb.pack(fill="x")
        ttk.Button(tb, text="📂 " + tr("Open"), command=self.open_image).pack(side="left")
        ttk.Label(tb, text="  " + tr("Mode:")).pack(side="left")
        self.mode_var = tk.StringVar()
        self.mode_keys = list(MODES)
        labels = [f"{'UV' if MODES[k][0] == 'uv' else 'DTF'} · {tr(MODES[k][1])}" for k in self.mode_keys]
        self.mode_cb = ttk.Combobox(tb, values=labels, state="readonly", width=34, textvariable=self.mode_var)
        self.mode_cb.pack(side="left", padx=4)
        self.mode_cb.bind("<<ComboboxSelected>>", self._on_mode)
        ttk.Label(tb, text=tr("Material:")).pack(side="left", padx=(8, 0))
        self.mat_var = tk.StringVar(value="—")
        self.mat_cb = ttk.Combobox(tb, state="readonly", width=24, textvariable=self.mat_var)
        self.mat_cb.pack(side="left", padx=4)
        self.mat_cb.bind("<<ComboboxSelected>>", self._on_material)
        self.seq_lbl = ttk.Label(tb, text="", foreground=LINK)
        self.seq_lbl.pack(side="left", padx=10)
        ttk.Button(tb, text=tr("Export PDF") + " ▶", style="Big.TButton", command=self.export).pack(side="right")
        ttk.Button(tb, text="+ " + tr("Queue"), command=self.add_to_queue).pack(side="right", padx=4)
        ttk.Button(tb, text="✨ " + tr("Suggestions"), command=lambda: self.suggest(False)).pack(side="right", padx=4)

        pw = ttk.PanedWindow(self.root, orient="horizontal")
        pw.pack(fill="both", expand=True)

        # ---- left: settings
        left = ttk.Frame(pw, width=400)
        pw.add(left, weight=0)
        self.nb_set = ttk.Notebook(left)
        self.nb_set.pack(fill="both", expand=True)
        self.form = SettingsForm(self.s, self._on_setting)
        self._tab_job()
        self._tab_inks()
        self._tab_sticker()
        self._tab_relief()
        self._tab_output()
        self._tab_retro()
        # initial visibility of spot_cut
        rows = self.form.rows.get("spot_cut")
        if rows:
            for w in rows:
                if not self.s.cut_contour:
                    w.grid_remove()

        # ---- centre: preview
        right = ttk.Frame(pw)
        pw.add(right, weight=1)
        self.nb_view = ttk.Notebook(right)
        self.nb_view.pack(fill="both", expand=True)
        self.nb_view.bind("<<NotebookTabChanged>>", lambda e: self._render_view())

        self.v_comp = self._view_tab("Composition")
        self.v_comp_opts = ttk.Frame(self.v_comp.master)
        self.show_white = tk.BooleanVar(value=True)
        self.show_orig = tk.BooleanVar(value=False)
        ttk.Checkbutton(self.v_comp_opts, text=tr("White"), variable=self.show_white,
                        command=self._render_view).pack(side="left")
        ttk.Checkbutton(self.v_comp_opts, text=tr("Original (unprocessed)"), variable=self.show_orig,
                        command=self._render_view).pack(side="left", padx=8)
        self.v_comp_opts.pack(fill="x", before=self.v_comp)

        # layers
        f = ttk.Frame(self.nb_view)
        self.nb_view.add(f, text=tr("Layers"))
        side = ttk.Frame(f, width=220)
        side.pack(side="left", fill="y")
        self.layer_list = tk.Listbox(side, width=30, activestyle="none", exportselection=False)
        self.layer_list.pack(fill="both", expand=True, padx=4, pady=4)
        self.layer_list.bind("<<ListboxSelect>>", lambda e: self._render_view())
        self.layer_info = ttk.Label(side, text="", wraplength=210, justify="left")
        self.layer_info.pack(fill="x", padx=4, pady=4)
        self.v_layer = ImageViewer(f)
        self.v_layer.pack(side="left", fill="both", expand=True)

        # relief 3D
        f = ttk.Frame(self.nb_view)
        self.nb_view.add(f, text=tr("Relief 3D"))
        ctl = ttk.Frame(f)
        ctl.pack(fill="x")
        self.r_view = tk.StringVar(value="3d")
        for val, lab in (("3d", "3D"), ("shaded", "Shaded top view"), ("height", "Height map")):
            ttk.Radiobutton(ctl, text=tr(lab), value=val, variable=self.r_view,
                            command=self._render_view).pack(side="left", padx=3)
        self.r_tilt = tk.DoubleVar(value=55)
        self.r_exag = tk.DoubleVar(value=4)
        self.r_light = tk.DoubleVar(value=135)
        for lab, var, lo, hi in (("Tilt", self.r_tilt, 0, 80), ("Height exaggeration", self.r_exag, 1, 15),
                                 ("Light", self.r_light, 0, 360)):
            ttk.Label(ctl, text="  " + tr(lab)).pack(side="left")
            sc = ttk.Scale(ctl, from_=lo, to=hi, variable=var, length=110)
            sc.pack(side="left")
            sc.bind("<ButtonRelease-1>", lambda e: self._render_view())
        self.v_relief = ImageViewer(f)
        self.v_relief.pack(fill="both", expand=True)

        # levels + section
        f = ttk.Frame(self.nb_view)
        self.nb_view.add(f, text=tr("Levels / Section"))
        ttk.Label(f, text=tr("Click the image for a section at that line. Color = number of passes.")).pack(anchor="w")
        self.v_levels = ImageViewer(f, height=400)
        self.v_levels.pack(fill="both", expand=True)
        self.v_levels.on_click = self._on_section_click
        self.section_lbl = tk.Label(f, bg=PANEL, fg=DIM)
        self.section_lbl.pack(fill="x")
        self.levels_legend = ttk.Label(f, text="")
        self.levels_legend.pack(anchor="w")

        # ---- bottom: status
        bottom = ttk.Frame(self.root, padding=(6, 2))
        bottom.pack(fill="x")
        self.progress = ttk.Progressbar(bottom, length=160, mode="determinate", maximum=1.0)
        self.progress.pack(side="right")
        self.pos_lbl = ttk.Label(bottom, text="", width=34)
        self.pos_lbl.pack(side="right")
        self.status = ttk.Label(bottom, text=tr("Open an image (Ctrl+O) or drag the path here."))
        self.status.pack(side="left")
        self.warn_lbl = ttk.Label(self.root, text="", style="Warn.TLabel", padding=(6, 0, 6, 4),
                                  wraplength=1300, justify="left")
        self.warn_lbl.pack(fill="x")
        for v in (self.v_comp, self.v_layer, self.v_relief, self.v_levels):
            v.status_cb = lambda t: self.pos_lbl.config(text=t)

    def _view_tab(self, title):
        f = ttk.Frame(self.nb_view)
        self.nb_view.add(f, text=tr(title))
        v = ImageViewer(f)
        v.pack(fill="both", expand=True)
        return v

    def _viewer(self):
        return [self.v_comp, self.v_layer, self.v_relief, self.v_levels][self.nb_view.index("current")]

    # ------------------------------------------------------------ settings tabs
    def _scroll_tab(self, title):
        sf = ScrollFrame(self.nb_set)
        self.nb_set.add(sf, text=tr(title))
        return sf.inner

    def _tab_job(self):
        p = self._scroll_tab("Job")
        F = self.form
        self.machine_lbl = ttk.Label(p, text="", style="Title.TLabel")
        self.machine_lbl.pack(anchor="w", pady=(0, 4))
        sec = F.section(p, "Size")
        F.num(sec, "dpi", "DPI", 150, 1440, 1, integer=True,
              tip="Grando: 720 (quality) or 1440 (detail). DTF: 300-360.")
        F.num(sec, "width_cm", "Width", 0, 1200, 1, unit="mm", scale=10.0,
              tip="0 = from the file. With height 0 the ratio is kept.")
        F.num(sec, "height_cm", "Height", 0, 3000, 1, unit="mm", scale=10.0)
        F.check(sec, "size_lock_ratio", "Lock aspect ratio",
                tip="Change width or height → the other follows automatically, keeping the image ratio.")
        F.check(sec, "mirror", "Mirror", tip="DTF garments: ON. UV DTF stickers: OFF.")
        self.size_lbl = ttk.Label(sec, text="", foreground=DIM)
        self.size_lbl.grid(column=0, columnspan=3, sticky="w")

        sec = F.section(p, "Background")
        F.choice(sec, "bg_mode", "Background removal", [("none", "No"), ("auto", "Auto (from edges)"),
                                                    ("white", "White"), ("black", "Black"), ("color", "Color…")])
        F.text(sec, "bg_color", "Color", color=True)
        F.num(sec, "bg_tolerance", "Tolerance", 0.02, 0.5, 0.01,
              tip="How close to the background color counts as background. Only areas touching the edges are removed.")
        F.num(sec, "alpha_threshold", "Alpha threshold", 0.0, 0.5, 0.01,
              tip="Pixels with alpha below this are treated as transparent (no white/varnish).")

        sec = F.section(p, "Double-sided")
        F.text(sec, "back_path", "Back image", browse=img_types(),
               tip="The image seen from the back side. Mirrored automatically.")

    def _tab_inks(self):
        p = self._scroll_tab("White / Varnish")
        F = self.form
        self.white_sec = F.section(p, "White")
        sec = self.white_sec
        F.check(sec, "white_enabled", "White layer")
        F.num(sec, "white_choke_mm", "Choke", 0, 1, 0.01, unit="mm",
              tip="How far inside the edge the white stops so it does not show. Grando: 0.18, DTF: 0.15.")
        F.num(sec, "white_passes", "Passes (in RIP)", 1, 4, 1, integer=True,
              tip="Set in Flexi. Used here for cost/time.")
        F.num(sec, "white_tint", "Intensity", 0, 100, 1, unit="%", integer=True)

        self.varnish_sec = F.section(p, "Varnish (UV only)")
        sec = self.varnish_sec
        F.check(sec, "varnish_enabled", "Varnish (seal/gloss)")
        F.num(sec, "varnish_tint", "Intensity", 0, 100, 1, unit="%", integer=True, tip="Grando: 70%.")
        F.num(sec, "varnish_seal_passes", "Seal passes", 1, 3, 1, integer=True)
        F.num(sec, "varnish_spread_mm", "Spread", 0, 2, 0.05, unit="mm",
              tip="The varnish extends slightly beyond the design so it covers it fully.")

        self.halftone_sec = F.section(p, "Halftone (UV + DTF)")
        sec = self.halftone_sec
        F.check(sec, "halftone_alpha", "Halftone for transparency",
                tip="Shadows/glow become dots: soft transitions without a 'plastic' look. UV + DTF.")
        F.choice(sec, "ht_mode", "Method", [("am", "AM (dots)"), ("fm", "FM (stochastic)"),
                                             ("bayer", "Bayer"), ("threshold", "Threshold")])
        F.num(sec, "ht_lpi", "LPI", 20, 85, 1, integer=True, tip="Grando: 45 LPI.")
        F.num(sec, "ht_angle", "Angle", 0, 90, 0.5, unit="°")
        F.choice(sec, "ht_shape", "Shape / pattern", SHAPE_LABELS,
                 tip="Dots or patterns (lines, waves, crosshatch…). AM only.")
        F.num(sec, "ht_roughness", "Roughness", 0, 100, 1, unit="%", integer=True,
              tip="Organic/irregular dot edges (vintage). Also hides moiré. 0 = clean.")
        F.num(sec, "dot_gain", "Dot gain", 0, 30, 0.5, unit="%", tip="Compensation. Grando: 12%.")
        F.check(sec, "white_soft_edges", "Halftone on white edges",
                tip="Soft white transition at the edges instead of a hard line.")

        self.knockout_sec = F.section(p, "Black knockout (DTF garment)")
        sec = self.knockout_sec
        F.check(sec, "knockout_black", "Black knockout (fabric provides black)")
        F.num(sec, "knockout_level", "Black threshold", 0, 0.5, 0.01)
        F.num(sec, "knockout_soft", "Soft transition", 0.01, 0.3, 0.01)

    def _tab_sticker(self):
        p = self._scroll_tab("Sticker")
        F = self.form
        sec = F.section(p, "Border")
        F.choice(sec, "border_style", "Border style", [("white", "White border"), ("clear", "Transparent (varnish only)"),
                                                    ("none", "None (cut on the design)")])
        F.num(sec, "border_mm", "Width", 0, 10, 0.1, unit="mm")
        F.num(sec, "border_smooth_mm", "Smoothing", 0, 5, 0.1, unit="mm",
              tip="Rounds off notches so the cut is clean.")
        sec = F.section(p, "Cutting")
        F.num(sec, "cut_offset_mm", "Cut offset", -2, 2, 0.05, unit="mm",
              tip="+ outside the shape, − inside (bleed).\nUsed only if the cut line is enabled in the Output tab.")

    def _tab_relief(self):
        p = self._scroll_tab("Relief")
        F = self.form
        sec = F.section(p, "Height")
        F.num(sec, "relief_height_mm", "Max height", 0.05, 3, 0.05, unit="mm")
        F.num(sec, "um_per_pass", "Thickness per pass", 5, 100, 0.5, unit="µm",
              tip="From the calibration (Tools → Calibration).")
        F.num(sec, "passes_override", "Passes (0=auto)", 0, 100, 1, integer=True)
        self.passes_lbl = ttk.Label(sec, text="", foreground=LINK)
        self.passes_lbl.grid(column=0, columnspan=3, sticky="w")
        F.choice(sec, "relief_ink", "Relief ink", [("varnish", "Varnish (RDG_GLOSS)"), ("white", "White")])
        F.num(sec, "relief_tint", "% ink per pass", 10, 100, 5, unit="%", integer=True,
              tip="The calibration uses the same %; if you change it, redo the calibration.")

        sec = F.section(p, "Height source")
        F.choice(sec, "relief_source", "Source", [
            ("hybrid", "Hybrid (inflate + detail)"), ("volume", "Inflate"),
            ("detail", "Detail / texture"), ("luma", "Luminance (white=high)"),
            ("edges", "Outline edges"), ("ai", "AI depth (ONNX)"), ("file", "My own height map")])
        F.num(sec, "volume_mm", "Inflate radius", 0.3, 15, 0.1, unit="mm",
              tip="How steeply it rises from the edge. Large = rounder.")
        F.check(sec, "volume_regions", "Inflate per color region",
                tip="Each color (eyes, letters, shapes) inflates separately.")
        F.num(sec, "regions_k", "Number of colors", 2, 12, 1, integer=True)
        F.num(sec, "detail_weight", "Detail weight", 0, 1, 0.01)
        F.num(sec, "detail_mm", "Detail scale", 0.2, 5, 0.1, unit="mm")
        F.num(sec, "luma_weight", "Luminance weight", 0, 1, 0.01)
        F.num(sec, "edge_width_mm", "Edge width", 0.1, 3, 0.05, unit="mm")
        F.text(sec, "depth_file", "Height map", browse=img_types())
        F.text(sec, "ai_model", "AI model .onnx", browse=[("ONNX", "*.onnx")],
               tip="Depth-Anything V2 small ONNX. Requires: pip install onnxruntime")

        sec = F.section(p, "Processing")
        F.num(sec, "relief_gamma", "Gamma", 0.3, 3, 0.05, tip="<1 lifts the lows, >1 emphasises the peaks.")
        F.num(sec, "relief_cut", "Cut low", 0, 0.5, 0.01)
        F.num(sec, "relief_base", "Base", 0, 0.8, 0.01, tip="Minimum height over the whole design.")
        F.num(sec, "relief_blur_mm", "Smoothing", 0, 2, 0.05, unit="mm")
        F.num(sec, "edge_slope_mm", "Edge ramp", 0, 3, 0.05, unit="mm",
              tip="Smooth rise at the edges: stable stack, no head strikes.")
        F.num(sec, "min_island_mm2", "Remove islands <", 0, 5, 0.05, unit="mm²")
        F.check(sec, "relief_invert", "Invert (engraved)")
        F.choice(sec, "pass_order", "Pass order", [("bottom_up", "Bottom-up (widest first)"),
                                                         ("top_down", "Top-down (narrowest first)")])

    def _tab_output(self):
        p = self._scroll_tab("Output")
        F = self.form
        sec = F.section(p, "PDF for Flexi")
        F.choice(sec, "layout", "PDF layout", [("single", "One PDF, one page (all spot layers — for Flexi)"),
                                                ("pages", "One PDF, one page per layer"),
                                                ("files", "Separate PDF per layer")],
                 tip="Flexi: one PDF with all layers on one page (like CorelDRAW).\nIf there are many passes of the same spot (relief), it switches to one page per layer automatically.")
        F.text(sec, "spot_white", "White spot", tip="The name must match Flexi (e.g. White, W1).")
        F.text(sec, "spot_varnish", "Varnish spot", tip="Grando/Flexi: RDG_GLOSS.")
        F.check(sec, "cut_contour", "Cut contour", tip="The machine does not cut. Untick to keep it out of the PDF.")
        F.text(sec, "spot_cut", "Cut spot", tip="Spot name (e.g. CutContour). Used only if the cut line is enabled.")
        F.num(sec, "spot_white_override_pct", "Override white % (0=from tab)", 0, 100, 1, unit="%", integer=True,
              tip="If >0, writes this white % into the PDF instead of the White tab value.")
        F.num(sec, "spot_varnish_override_pct", "Override varnish % (0=from tab)", 0, 100, 1, unit="%", integer=True,
              tip="If >0, writes this varnish % into the PDF instead of the Varnish tab value.")
        F.check(sec, "export_pngs", "Also export PNG per layer (+16-bit height map)")
        F.text(sec, "outdir", "Output folder", tip="Empty = next to the image.")
        b = ttk.Button(sec, text="Choose folder…", command=self._pick_outdir)
        b.grid(column=1, sticky="w", pady=2)
        sec = F.section(p, "Print sequence")
        self.seq_text = tk.Text(sec, height=12, wrap="word", relief="flat",
                                background=WIDGET, foreground=FG, insertbackground=FG,
                                highlightthickness=1, highlightbackground="#3a3b44")
        self.seq_text.grid(column=0, columnspan=3, sticky="ew")

    def _tab_retro(self):
        p = self._scroll_tab("Retro / Texture")
        F = self.form
        sec = F.section(p, "Image halftone (break the image into dots)")
        F.choice(sec, "hti_mode", "Screen", [("none", "Off (RIP screens the colours)"),
                                              ("cmyk", "CMYK dots (4 angles, classic print)"),
                                              ("fm", "CMYK grain (stochastic FM)"),
                                              ("mono", "Mono (one ink, comic/vintage)")],
                 tip="The colours themselves become dots: every CMYK value is 0 or 100%.\n"
                     "Written as DeviceCMYK, the RIP prints the dots as they are.")
        F.num(sec, "hti_lpi", "LPI", 5, 85, 1, integer=True,
              tip="Low = big visible dots (pop-art). 25-35 = clearly visible, 45+ = fine.")
        F.num(sec, "hti_angle", "Angle (K)", 0, 90, 0.5, unit="°",
              tip="Black angle. C = K−30°, M = K+30°, Y = K−45° (no moiré).")
        F.choice(sec, "hti_shape", "Shape / pattern", SHAPE_LABELS)
        F.num(sec, "hti_roughness", "Roughness", 0, 100, 1, unit="%", integer=True,
              tip="Organic/irregular dot edges (vintage). 0 = clean.")
        F.num(sec, "hti_contrast", "Contrast", -50, 50, 1, integer=True)
        F.num(sec, "hti_min_dot", "Minimum dot", 0, 20, 0.5, unit="%",
              tip="Lighter tones than this get no dot: clean highlights, no lonely specks.")
        F.text(sec, "hti_color", "Mono ink", color=True)

        sec = F.section(p, "Retro look 1-4 colors")
        F.check(sec, "retro_enabled", "Enabled (image to 1-4 inks + paper)",
                tip="The image is recoloured like an old screen/offset print with few colors. Printed as CMYK.")
        F.num(sec, "retro_inks", "Number of inks", 1, 4, 1, integer=True)
        for i in range(1, 5):
            F.text(sec, f"retro_ink{i}", tr("Ink {i}", i=i), color=True)
        F.text(sec, "retro_paper", "Paper / background", color=True,
               tip="Substrate color. Not printed (unless you enable the option below).")
        F.check(sec, "retro_print_paper", "Print paper color",
                tip="For a substrate that is not the paper color: the whole area is printed.")
        F.choice(sec, "retro_sep", "Separation", [("match", "Color matching"),
                                                    ("tint", "Luminance bands (duotone)")])
        F.check(sec, "retro_auto_sort", "Auto ink sort",
                tip="Light first, dark on top. On dark paper the first ink becomes an opaque base.")
        F.check(sec, "retro_opaque_first", "First ink opaque")
        F.num(sec, "retro_multiply", "Ink transparency", 0, 100, 1, unit="%", integer=True,
              tip="100 = colors mix (overprint), 0 = each one covers the one below.")
        F.choice(sec, "retro_pattern", "Pattern", SHAPE_LABELS + [("fm", "FM (grain)"), ("solid", "Solid")])
        F.num(sec, "retro_lpi", "LPI", 5, 85, 1, integer=True, tip="Low = big visible dots (retro).")
        F.num(sec, "retro_angle", "Angle", 0, 90, 0.5, unit="°",
              tip="Each ink gets its own angle (spacing 90°/N, or 180°/N for lines).")
        F.num(sec, "retro_roughness", "Roughness", 0, 100, 1, unit="%", integer=True)
        F.num(sec, "retro_brightness", "Luminance weight", -50, 50, 1, integer=True)
        F.num(sec, "retro_contrast", "Contrast", -50, 50, 1, integer=True)
        F.num(sec, "retro_fade", "Fade", 0, 100, 1, unit="%", integer=True)
        F.num(sec, "retro_dust", "Dust / scratches", 0, 100, 1, unit="%", integer=True)
        F.num(sec, "retro_grain", "Paper grain", 0, 100, 1, unit="%", integer=True,
              tip="Visible only when the paper color is printed.")
        F.num(sec, "retro_drift_mm", "Plate shift", 0, 3, 0.05, unit="mm",
              tip="Fake misregistration for effect. 0 = exact.")
        F.num(sec, "retro_seed", "Random seed", 0, 999, 1, integer=True)

        self.vtex_sec = F.section(p, "Varnish texture from pattern (UV only)")
        sec = self.vtex_sec
        F.check(sec, "vtex_enabled", "Enabled (pattern in RDG_GLOSS on top of design)",
                tip="Prints the pattern in varnish for a raised/glossy texture, before the seal.")
        F.choice(sec, "vtex_pattern", "Pattern", SHAPE_LABELS + [("grain", "Grain (paper/sand)")])
        F.choice(sec, "vtex_source", "Density", [("fixed", "Fixed"), ("luma", "From luminance (white=dense)"),
                                                   ("dark", "From shadows (black=dense)")])
        F.num(sec, "vtex_coverage", "Coverage", 5, 100, 1, unit="%", integer=True)
        F.num(sec, "vtex_lpi", "LPI", 3, 60, 1, integer=True, tip="Low = thick lines/dots you can feel by hand.")
        F.num(sec, "vtex_angle", "Angle", 0, 180, 0.5, unit="°")
        F.num(sec, "vtex_roughness", "Roughness", 0, 100, 1, unit="%", integer=True)
        F.num(sec, "vtex_passes", "Passes (height)", 1, 10, 1, integer=True,
              tip="More = taller texture. Each pass is 100% varnish.")

    def _pick_outdir(self):
        d = filedialog.askdirectory()
        if d:
            self.s.outdir = d
            self.form.load()

    # ================================================================ events
    def _bind_keys(self):
        r = self.root
        r.bind("<Control-o>", lambda e: self.open_image())
        r.bind("<Control-e>", lambda e: self.export())
        r.bind("<Control-g>", lambda e: self.open_gang())
        r.bind("<Control-b>", lambda e: self.open_queue())
        r.bind("<Control-k>", lambda e: self.open_cost())
        r.bind("<Control-h>", lambda e: self.open_history())
        r.bind("<Control-i>", lambda e: self.suggest(True))
        r.bind("<Control-j>", lambda e: self.open_chat())
        r.bind("<F5>", lambda e: self.refresh())
        for i in range(4):
            r.bind(f"<Control-Key-{i + 1}>", lambda e, k=i: self.nb_view.select(k))

        def keyv(e, f):
            if isinstance(e.widget, (tk.Entry, ttk.Entry, ttk.Spinbox, tk.Text)):
                return
            f()
        r.bind("0", lambda e: keyv(e, lambda: self._viewer().fit()))
        r.bind("1", lambda e: keyv(e, lambda: self._viewer().zoom_100()))

    def _on_mode(self, _e=None):
        mode = self.mode_keys[self.mode_cb.current()]
        if mode == "gang":
            self._mode_ui()
            self.open_gang()
            return
        keep = {k: getattr(self.s, k) for k in ("width_cm", "height_cm", "bg_mode", "bg_color", "outdir",
                                                "um_per_pass", "relief_tint", "back_path", "spot_white", "spot_varnish", "spot_cut",
                                                "spot_white_override_pct", "spot_varnish_override_pct")}
        apply_mode_defaults(self.s, mode)
        for k, v in keep.items():
            setattr(self.s, k, v)
        self.form.load()
        self._mode_ui()
        self.refresh()

    def _mode_ui(self):
        s = self.s
        self.mode_cb.current(self.mode_keys.index(s.mode) if s.mode in self.mode_keys else 0)
        self.mat_cb["values"] = ["—"] + self.materials.names(MODES[s.mode][0])
        is_dtf = s.machine == "dtf"
        sticker = s.mode in ("sticker", "sticker_relief")
        # Halftone: both machines (UV + DTF)
        for key in ("halftone_alpha", "ht_mode", "ht_lpi", "ht_angle", "ht_shape", "dot_gain",
                    "white_soft_edges"):
            self.form.enable(key, True)
        # Knockout: DTF garment only. Varnish/relief: UV only.
        for key in ("knockout_black", "knockout_level", "knockout_soft"):
            self.form.enable(key, is_dtf)
        for key in ("varnish_enabled", "varnish_tint", "varnish_seal_passes", "varnish_spread_mm"):
            self.form.enable(key, not is_dtf)
        vtex_ok = not is_dtf and s.mode not in ("double", "calib")
        for key in ("vtex_enabled", "vtex_pattern", "vtex_source", "vtex_coverage", "vtex_lpi",
                    "vtex_angle", "vtex_roughness", "vtex_passes"):
            self.form.enable(key, vtex_ok)
        for key in ("hti_mode", "hti_lpi", "hti_angle", "hti_shape", "hti_roughness", "hti_contrast",
                    "hti_min_dot", "hti_color"):
            self.form.enable(key, s.mode not in ("double", "calib"))
        # Sections/titles: DTF has no varnish, UV has no knockout
        self.nb_set.tab(1, text=tr("White / Varnish") if not is_dtf else tr("White / Halftone"))
        if is_dtf:
            self.varnish_sec.pack_forget()
            self.knockout_sec.pack()
        else:
            self.knockout_sec.pack_forget()
            self.varnish_sec.pack(before=self.halftone_sec, fill="x", pady=(4, 2))
        self.form.enable("back_path", s.mode == "double")
        self.nb_set.tab(2, state="normal" if sticker else "disabled")
        self.nb_set.tab(3, state="normal" if s.is_relief else "disabled")
        self._update_labels()

    def _update_labels(self):
        s = self.s
        mach, _, mdesc = MODES[s.mode]
        tag = tr("DTF — garment (60cm roll)") if s.machine == "dtf" else "UV — Grando 6090 flatbed"
        self.machine_lbl.config(text=f"{tag}   ·   {tr(mdesc)}")
        self.passes_lbl.config(text=tr("→ {n} passes × {um:.1f}µm = {mm:.2f}mm", n=s.relief_passes(),
                                       um=s.um_per_pass, mm=s.relief_passes() * s.um_per_pass / 1000))
        self.seq_lbl.config(text=tr(MODES[s.mode][2]))
        if self.src_rgba is not None:
            h, w = self.src_rgba.shape[:2]
            from core.transform import target_size_px
            tw, th = target_size_px((h, w), s.width_cm, s.height_cm, s.dpi)
            self.size_lbl.config(text=tr("File {w}×{h}px → {wm:.1f}×{hm:.1f} mm, ", w=w, h=h,
                                         wm=tw * 25.4 / s.dpi, hm=th * 25.4 / s.dpi)
                                 + f"{tw}×{th}px @ {s.dpi}dpi")
        self.seq_text.delete("1.0", "end")
        self.seq_text.insert("end", tr(SEQ_HELP.get(s.mode, "")))

    def _on_setting(self, key):
        if key in ("relief_source",) and self.s.relief_source == "file" and not self.s.depth_file:
            messagebox.showinfo(APP_TITLE, tr("Choose a height map file in the 'Height map' field."))
        # Lock ratio: changing one side updates the other
        if key in ("width_cm", "height_cm") and self.s.size_lock_ratio and self.src_rgba is not None:
            h, w = self.src_rgba.shape[:2]
            lim = {"width_cm": 120.0, "height_cm": 300.0}
            other = v = None
            if key == "width_cm" and self.s.width_cm > 0:
                other, v = "height_cm", self.s.width_cm * h / w
            elif key == "height_cm" and self.s.height_cm > 0:
                other, v = "width_cm", self.s.height_cm * w / h
            if other:
                v = round(min(lim[other], max(0.0, v)), 1)
                setattr(self.s, other, v)
                self.form._set_var(other, v)
        # Show/hide spot_cut depending on cut_contour
        if key == "cut_contour":
            rows = self.form.rows.get("spot_cut")
            if rows:
                for w in rows:
                    if self.s.cut_contour:
                        w.grid()
                    else:
                        w.grid_remove()
        self._update_labels()
        if key in ("outdir", "layout", "spot_white", "spot_varnish", "spot_cut", "export_pngs", "white_passes"):
            return
        self.refresh(delay=350)

    def _on_material(self, _e=None):
        m = self.materials.get(self.mat_var.get())
        if m is None:
            return
        MaterialLibrary.apply(m, self.s)
        self.form.load()
        self.status.config(text=tr("Material: {name}. {note}", name=tr(m.name), note=tr(m.note)))
        self.refresh()

    def _on_section_click(self, x, y):
        if self.result is None or self.result.relief is None:
            return
        img_h = self.v_levels.img.size[1]
        self.section_row = y / img_h
        self._render_section()

    # ================================================================ image
    def open_image(self, path=None):
        path = path or filedialog.askopenfilename(filetypes=img_types())
        if not path:
            return
        try:
            self.src_rgba = load_image(path)
        except ImageError as ex:
            messagebox.showerror(APP_TITLE, str(ex))
            return
        self.path = path
        self.root.title(f"{APP_TITLE} – {os.path.basename(path)}")
        self.recent = [path] + [p for p in self.recent if p != path][:9]
        self._fill_recent()
        self._update_labels()
        self.refresh(fit=True)

    def _fill_recent(self):
        self.recent_menu.delete(0, "end")
        for p in self.recent:
            if os.path.exists(p):
                self.recent_menu.add_command(label=p, command=lambda q=p: self.open_image(q))

    # ============================================================ processing
    def _preview_settings(self):
        """Same settings at a lower DPI (everything is in mm, so the result is the same)."""
        s = self.s.copy()
        h, w = self.src_rgba.shape[:2] if self.src_rgba is not None else (1000, 1000)
        if s.width_cm <= 0 and s.height_cm <= 0:
            s.width_cm = w / s.dpi * 2.54
        from core.transform import target_size_px
        tw, th = target_size_px((h, w), s.width_cm, s.height_cm, s.dpi)
        # image halftone / retro: higher preview resolution so the dots are real dots
        lim = PREVIEW_MAX_PX * (1.6 if (s.hti_mode != "none" or s.retro_enabled) else 1.0)
        scale = min(1.0, lim / max(tw, th))
        s.dpi = max(30, int(s.dpi * scale))
        s.export_pngs = False
        return s

    def refresh(self, delay=0, fit=False):
        if self.src_rgba is None and self.s.mode != "calib":
            return
        if self._pending:
            self.root.after_cancel(self._pending)
        self._pending = self.root.after(delay, lambda: self._start(fit))

    def _start(self, fit=False):
        self._pending = None
        self._gen += 1
        gen = self._gen
        s = self._preview_settings()
        src = self.src_rgba
        self.status.config(text=tr("Computing…"))
        self.progress["value"] = 0

        def work():
            from core.pipeline import build_print
            t = time.time()
            try:
                res = build_print(src, s, progress=lambda m, f: post(lambda: gen == self._gen and self.progress.configure(value=f)))
                err = None
            except Exception as ex:
                res, err = None, ex
                traceback.print_exc()
            post(lambda: self._done(gen, res, err, time.time() - t, fit))
        threading.Thread(target=work, daemon=True).start()

    def _done(self, gen, res, err, dt, fit):
        if gen != self._gen:
            return
        self.progress["value"] = 1.0
        if err:
            self.status.config(text=tr("Error: {err}", err=err))
            self.warn_lbl.config(text=str(err))
            return
        self.result = res
        self.preview_dpi = res.dpi
        names = [f"{i + 1:2d}. {sp.name}" + (f"  [{sp.spot}]" if sp.spot else "")
                 for i, sp in enumerate(res.separations)]
        sel = self.layer_list.curselection()
        self.layer_list.delete(0, "end")
        for n in names:
            self.layer_list.insert("end", n)
        if names:
            self.layer_list.selection_set(min(sel[0], len(names) - 1) if sel else 0)
        txt = tr("Ready in {t:.1f}s · {w:.1f}×{h:.1f} mm · {n} layers", t=dt, w=res.width_mm,
                 h=res.height_mm, n=len(res.separations))
        if res.relief is not None:
            txt += tr(" · relief {mm:.2f} mm in {n} passes",
                      mm=res.relief.stats.get('max_height_mm', 0), n=res.relief.n_passes)
        try:
            from jobflow.cost import estimate
            c = estimate(res)
            txt += tr(" · ~{cost:.2f}€ cost / {price:.2f}€ price", cost=c.total_cost, price=c.price)
        except Exception:
            pass
        self.status.config(text=txt + tr("   (preview {dpi} dpi)", dpi=res.dpi))
        self.warn_lbl.config(text="  ⚠ " + "\n  ⚠ ".join(res.warnings) if res.warnings else "")
        self.seq_lbl.config(text=res.sequence_text())
        self._render_view(fit)

    # ============================================================== rendering
    def _render_view(self, fit=False):
        res = self.result
        if res is None:
            return
        from core.pipeline import composite_preview
        idx = self.nb_view.index("current")
        mmpx = 25.4 / res.dpi
        try:
            if idx == 0:
                if self.show_orig.get() and self.src_rgba is not None:
                    a = self.src_rgba
                    img = (np.clip(a[..., :3] * a[..., 3:] + 0.85 * (1 - a[..., 3:]), 0, 1) * 255).astype(np.uint8)
                    self.v_comp.set_image(img, None, keep_view=not fit)
                else:
                    self.v_comp.set_image(composite_preview(res, 4000, self.show_white.get()), mmpx, keep_view=not fit)
            elif idx == 1:
                self._render_layer()
            elif idx == 2:
                self._render_relief(fit)
            elif idx == 3:
                self._render_levels(fit)
        except Exception as ex:
            traceback.print_exc()
            self.status.config(text=tr("View error: {err}", err=ex))

    def _render_layer(self):
        res = self.result
        sel = self.layer_list.curselection()
        if not sel:
            return
        sp = res.separations[sel[0]]
        mmpx = 25.4 / res.dpi
        if sp.kind == "rgb":
            a = sp.rgba
            chk = 0.8 + 0.1 * (((np.indices(a.shape[:2]) // 10).sum(0) % 2)[..., None])
            img = a[..., :3] * a[..., 3:] + chk * (1 - a[..., 3:])
            img = (np.clip(img, 0, 1) * 255).astype(np.uint8)
        elif sp.kind == "spot":
            # black = ink (as the RIP sees it)
            img = np.where(sp.mask, 30, 245).astype(np.uint8)
            img = np.dstack([img] * 3)
        else:
            import cv2
            img = np.full((res.height_px, res.width_px, 3), 250, np.uint8)
            for p in sp.paths_mm:
                pts = (p / 25.4 * res.dpi).astype(np.int32).reshape(-1, 1, 2)
                cv2.polylines(img, [pts], True, (230, 0, 140), 2, cv2.LINE_AA)
        self.v_layer.set_image(img, mmpx)
        cov = sp.coverage_mm2(res.dpi)
        kind = (tr("CMYK (RGB image)") if sp.kind == "rgb"
                else ("Spot " + sp.spot if sp.kind == "spot" else tr("Vector cut")))
        info = sp.name + "\n" + tr("Type: {kind}", kind=kind)
        if sp.kind == "spot":
            info += f"\nTint: {sp.tint * 100:.0f}%\n" + tr("Coverage: {cm2:.1f} cm²", cm2=cov / 100)
        if sp.kind == "cut":
            length = sum(np.linalg.norm(np.diff(p, axis=0), axis=1).sum() for p in sp.paths_mm) / 10
            info += "\n" + tr("Curves: {n}\nLength: {cm:.1f} cm", n=len(sp.paths_mm), cm=length)
        if sp.note:
            info += "\n" + sp.note
        if self.s.mirror and sp.kind != "cut":
            info += "\n(mirror)"
        self.layer_info.config(text=info)

    def _height_mm(self):
        r = self.result.relief
        h = r.levels.astype(np.float32) * r.um_per_pass / 1000.0
        return h

    def _render_relief(self, fit=False):
        res = self.result
        if res.relief is None:
            self.v_relief.set_image(None)
            self.v_relief.create_text(20, 20, anchor="nw", fill="#ddd",
                                      text=tr("This mode has no relief. Choose 'Sticker with relief' or 'Relief on object'."))
            return
        from relief.preview import render_3d, render_shaded
        hm = self._height_mm()
        mode = self.r_view.get()
        if mode == "3d":
            img = render_3d(res.art_rgba, res.art_mask, hm, res.dpi, self.r_tilt.get(), self.r_exag.get(),
                            900, self.r_light.get())
        elif mode == "shaded":
            img = render_shaded(res.art_rgba, res.art_mask, hm, res.dpi, self.r_exag.get(), 1200, self.r_light.get())
        else:
            mx = max(1e-6, float(hm.max()))
            g = (hm / mx * 255).astype(np.uint8)
            img = np.dstack([g] * 3)
        self.v_relief.set_image(img, None, keep_view=not fit and mode != "3d")

    def _render_levels(self, fit=False):
        res = self.result
        if res.relief is None:
            self.v_levels.set_image(None)
            return
        from relief.preview import render_levels, level_colors
        n = res.relief.n_passes
        self.v_levels.set_image(render_levels(res.relief.levels, res.art_mask, n, 4000), 25.4 / res.dpi,
                                keep_view=not fit)
        area = res.relief.stats.get("area_mm2_per_pass") or [float(p.sum()) * (25.4 / res.dpi) ** 2
                                                             for p in res.relief.passes]
        self.levels_legend.config(text=tr("Area per pass (cm²): ") +
                                  "  ".join(f"{i + 1}:{a / 100:.1f}" for i, a in enumerate(area[:30])))
        
        self._render_section()

    def _render_section(self):
        from relief.preview import render_section
        from PIL import Image, ImageTk
        res = self.result
        if res is None or res.relief is None:
            return
        w = max(400, self.section_lbl.winfo_width() or 900)
        img = render_section(self._height_mm(), self.section_row, res.dpi, w, 200, res.relief.um_per_pass)
        self._sec_tk = ImageTk.PhotoImage(Image.fromarray(img))
        self.section_lbl.config(image=self._sec_tk)

    # ================================================================ export
    def _out_base(self):
        s = self.s
        stem = os.path.splitext(os.path.basename(self.path))[0] if self.path else s.mode
        d = s.outdir or (os.path.dirname(self.path) if self.path else os.path.expanduser("~"))
        return d, f"{stem}_{s.mode}"

    def export(self, pngs_only=False):
        if self.src_rgba is None and self.s.mode != "calib":
            messagebox.showinfo(APP_TITLE, tr("Open an image first."))
            return
        if self.s.mode == "gang":
            self.open_gang()
            return
        d, stem = self._out_base()
        if pngs_only:
            out = filedialog.askdirectory(initialdir=d, title=tr("Folder for PNGs"))
            if not out:
                return
        else:
            out = filedialog.asksaveasfilename(initialdir=d, initialfile=stem + ".pdf",
                                               defaultextension=".pdf", filetypes=[("PDF", "*.pdf")])
            if not out:
                return
        s = self.s.copy()
        src = self.src_rgba
        self.status.config(text=tr("Exporting at full resolution…"))
        self.progress["value"] = 0

        def work():
            from core.pipeline import build_print, export_result, export_pngs
            from jobflow.cost import estimate
            try:
                res = build_print(src, s, progress=lambda m, f: post(lambda: (self.progress.configure(value=f * 0.8), self.status.config(text=m))))
                files = export_pngs(res, out) if pngs_only else export_result(res, out)
                c = estimate(res)
                history.add({"mode": s.mode, "input": self.path or "", "output": out,
                             "size_mm": f"{res.width_mm:.0f}x{res.height_mm:.0f}",
                             "passes": len([x for x in res.separations if x.kind != 'cut']),
                             "cost": c.total_cost, "price": c.price, "status": "ok"})
                post(lambda: self._exported(files, res))
            except MemoryError:
                post(lambda: messagebox.showerror(
                    APP_TITLE, tr("Not enough memory. Lower the DPI or size.")))
            except Exception as ex:
                traceback.print_exc()
                post(lambda ex=ex: messagebox.showerror(APP_TITLE, tr("Export failed:\n{err}", err=ex)))
        threading.Thread(target=work, daemon=True).start()

    def _exported(self, files, res):
        self.progress["value"] = 1.0
        self.status.config(text=tr("Saved {n} files", n=len(files))
                           + f" · {res.width_mm:.1f}×{res.height_mm:.1f}mm @ {res.dpi}dpi")
        msg = tr("Saved:") + "\n" + "\n".join(os.path.basename(f) for f in files[:12])
        if len(files) > 12:
            msg += "\n" + tr("… and {n} more", n=len(files) - 12)
        msg += "\n\n" + tr("Sequence: {seq}", seq=res.sequence_text())
        if res.settings.mirror and res.settings.mode != "calib":
            msg += "\n\n" + tr("⚠ The file is ALREADY mirrored.\nKeep Mirror OFF in Flexi, otherwise it will print reversed.")
        if messagebox.askyesno(APP_TITLE, msg + "\n\n" + tr("Open folder?")):
            try:
                os.startfile(os.path.dirname(os.path.abspath(files[0])))
            except Exception:
                pass

    def add_to_queue(self):
        if not self.path:
            messagebox.showinfo(APP_TITLE, tr("Open an image first."))
            return
        from jobflow.queue import Job
        d, _ = self._out_base()
        self.queue().add(Job(self.path, self.s.to_dict(), d))
        self.status.config(text=tr("Added to queue: {name}", name=os.path.basename(self.path)))

    _queue = None

    def queue(self):
        if self._queue is None:
            from jobflow.queue import JobQueue
            self._queue = JobQueue()
        return self._queue

    # ================================================================ tools
    def open_gang(self):
        from ui.tabs.gang import GangDialog
        GangDialog(self)

    def open_queue(self):
        from ui.tabs.queue import QueueDialog
        QueueDialog(self)

    def open_calib(self):
        from ui.tabs.calib import CalibDialog
        CalibDialog(self)

    def open_cost(self):
        from ui.tabs.cost import CostDialog
        CostDialog(self)

    def open_materials(self):
        from ui.tabs.cost import MaterialsDialog
        MaterialsDialog(self)

    def open_history(self):
        from ui.tabs.queue import HistoryDialog
        HistoryDialog(self)

    def open_chat(self):
        from ui.tabs.ai_chat import ChatWindow
        ChatWindow(self)

    def open_ai_settings(self):
        from ui.tabs.ai_chat import AISettingsDialog
        AISettingsDialog(self.root)

    def suggest(self, use_ai):
        if self.src_rgba is None:
            messagebox.showinfo(APP_TITLE, tr("Open an image first."))
            return
        from ui.tabs.ai_chat import suggest_flow
        suggest_flow(self, use_ai)

    def apply_changes(self, changes: dict):
        for k, v in changes.items():
            if hasattr(self.s, k):
                setattr(self.s, k, v)
        self.form.load()
        self._mode_ui()
        self.refresh()

    # ================================================================ presets
    def save_preset(self):
        p = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[(tr("Settings"), "*.json")])
        if p:
            import json
            with open(p, "w", encoding="utf-8") as f:
                json.dump(self.s.to_dict(), f, indent=2, ensure_ascii=False)

    def load_preset(self):
        p = filedialog.askopenfilename(filetypes=[(tr("Settings"), "*.json")])
        if not p:
            return
        import json
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
            new = JobSettings.from_dict(d)
        except Exception as ex:
            messagebox.showerror(APP_TITLE, tr("Invalid file: {err}", err=ex))
            return
        for k, v in new.to_dict().items():
            setattr(self.s, k, v)
        self.form.load()
        self._mode_ui()
        self.refresh()

    def show_help(self):
        top = tk.Toplevel(self.root)
        top.title(tr("Print sequences"))
        t = tk.Text(top, wrap="word", width=90, height=32,
                    background=WIDGET, foreground=FG, insertbackground=FG,
                    relief="flat", highlightthickness=0)
        t.pack(fill="both", expand=True)
        for k, (mach, title, seq) in MODES.items():
            t.insert("end", f"■ {tr(title)}  [{tr(MACHINES[mach])}]\n{tr(seq)}\n{tr(SEQ_HELP.get(k, ''))}\n\n")
        t.config(state="disabled")

    def show_keys(self):
        messagebox.showinfo(APP_TITLE, tr("Ctrl+O open · Ctrl+E export · F5 refresh\nCtrl+1..4 preview tabs · 0 fit · 1 = 100%\nWheel: zoom · Drag: pan · Double-click: fit\nCtrl+G gang sheet · Ctrl+B queue · Ctrl+K cost · Ctrl+H history\nCtrl+I AI suggestions · Ctrl+J assistant"))

    def on_close(self):
        try:
            st = load_json("settings.json", {})
            st.update({"job": self.s.to_dict(), "recent": self.recent})
            save_json("settings.json", st)
        except Exception:
            pass
        if self._queue is not None and self._queue.running:
            if not messagebox.askyesno(APP_TITLE, tr("The queue is still running. Close anyway?")):
                return
        self.root.destroy()


SEQ_HELP = {
    "sticker": "1. White (choke, usually 2 passes) – onto the A-film adhesive\n2. CMYK\n3. Varnish (seal/gloss)\nMirror OFF. CutContour for plotter/cutter.\nIn Flexi: White & RDG_GLOSS as spot, overprint ON.",
    "sticker_relief": "1. White\n2. CMYK\n3. Relief 1…N (RDG_GLOSS, cumulative: the 1st is the widest)\n4. Varnish seal\nEach pass is a separate page in the PDF: print them in order without moving the material.",
    "photo_relief": "1. (White if the material is dark/transparent)\n2. CMYK\n3. Relief 1…N\n4. Varnish seal\nFor wood, leather, metal, canvas.",
    "double": "1. Back CMYK (mirror: reads correctly from behind)\n2. White blocker (separates the two sides)\n3. Front CMYK\n4. Varnish\nFor clear acrylic/glass.",
    "calib": "Prints squares with 1…N varnish passes. Measure the height of each square\n(micrometer, subtracting the material thickness) and enter the values in Tools → Calibration.",
    "dtf": "1. CMYK\n2. White (choke 0.15mm)\nMirror ON in the file → Mirror OFF in Flexi.\nThen: TPU powder, oven, press.\nSemi-transparency → dots for a soft result.",
    "gang": "Many designs on a 60cm roll with automatic placement. CMYK → White.\nMirror ON in the file → Mirror OFF in Flexi.",
}
