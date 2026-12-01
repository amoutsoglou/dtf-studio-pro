"""calib.py - Relief height calibration (squares of 1…N passes)."""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from core.i18n import tr
from core.settings import JobSettings, apply_mode_defaults


class CalibDialog:
    def __init__(self, app):
        self.app = app
        self.top = tk.Toplevel(app.root)
        self.top.title(tr("Relief height calibration"))
        self.top.geometry("600x750")
        
        nb = ttk.Notebook(self.top)
        nb.pack(fill="both", expand=True, padx=8, pady=6)
        
        # Tab 1: Simple calibration
        self.tab_simple = ttk.Frame(nb)
        nb.add(self.tab_simple, text=tr("Simple (squares)"))
        self._build_simple(self.tab_simple)
                
        # Results area (shared)
        self.res = ttk.Label(self.top, text="", wraplength=560, justify="left", padding=8)
        self.res.pack(fill="x", padx=8)
        self.value = None

    def _build_simple(self, parent):
        f = ttk.LabelFrame(parent, text=tr("1. Test squares"), padding=8)
        f.pack(fill="x", padx=8, pady=6)
        self.steps = tk.IntVar(value=self.app.s.calib_steps)
        self.sq = tk.DoubleVar(value=self.app.s.calib_square_mm)
        self.gap = tk.DoubleVar(value=self.app.s.calib_gap_mm)
        ttk.Label(f, text=tr("Squares (1…N passes):")).grid(row=0, column=0, sticky="w")
        ttk.Spinbox(f, from_=2, to=40, textvariable=self.steps, width=6).grid(row=0, column=1)
        ttk.Label(f, text=tr("Side (mm):")).grid(row=1, column=0, sticky="w")
        ttk.Spinbox(f, from_=5, to=40, textvariable=self.sq, width=6).grid(row=1, column=1)
        ttk.Label(f, text=tr("Gap (mm):")).grid(row=2, column=0, sticky="w")
        ttk.Spinbox(f, from_=1, to=20, textvariable=self.gap, width=6).grid(row=2, column=1)
        ttk.Button(f, text=tr("Export test PDF…"), command=self.export).grid(row=3, column=0, columnspan=2, pady=4, sticky="w")
        ttk.Label(f, text=tr("Each pass = one page. Print them all in order without moving the material."),
                  wraplength=520, foreground="#9b9ba6").grid(row=4, column=0, columnspan=2, sticky="w")

        f = ttk.LabelFrame(parent, text=tr("2. Measurements (height above the material, mm)"), padding=8)
        f.pack(fill="both", expand=True, padx=8, pady=6)
        self.grid = ttk.Frame(f)
        self.grid.pack(fill="both", expand=True)
        ttk.Button(f, text=tr("Refresh fields"), command=self._fields).pack(anchor="w")
        self.entries = []
        self._fields()

        b = ttk.Frame(parent, padding=8)
        b.pack(fill="x")
        ttk.Button(b, text=tr("Calculate"), command=self.fit).pack(side="left")
        self.apply_btn = ttk.Button(b, text=tr("Use for relief"), command=self.apply, state="disabled")
        self.apply_btn.pack(side="left", padx=6)

    def _fields(self):
        for w in self.grid.winfo_children():
            w.destroy()
        self.entries = []
        n = max(2, int(self.steps.get()))
        for k in range(1, n + 1):
            r, c = divmod(k - 1, 4)
            ttk.Label(self.grid, text=f"{k}:").grid(row=r, column=c * 2, sticky="e", padx=(6, 2), pady=2)
            e = ttk.Entry(self.grid, width=7)
            e.grid(row=r, column=c * 2 + 1, pady=2)
            self.entries.append(e)

    def export(self):
        s = apply_mode_defaults(self.app.s.copy(), "calib")
        s.calib_steps, s.calib_square_mm, s.calib_gap_mm = int(self.steps.get()), float(self.sq.get()), float(self.gap.get())
        out = filedialog.asksaveasfilename(parent=self.top, defaultextension=".pdf",
                                           initialfile=f"calibration_{s.calib_steps}.pdf", filetypes=[("PDF", "*.pdf")])
        if not out:
            return
        from core.pipeline import build_print, export_result
        try:
            res = build_print(None, s)
            files = export_result(res, out, layout="pages")
            messagebox.showinfo(tr("Calibration"), tr("Saved:") + "\n" + "\n".join(files), parent=self.top)
            self._fields()
        except Exception as ex:
            messagebox.showerror(tr("Calibration"), str(ex), parent=self.top)

    def fit(self):
        from relief.calibration import fit_um_per_pass
        m = []
        for k, e in enumerate(self.entries, 1):
            t = e.get().strip().replace(",", ".")
            if t:
                try:
                    m.append((k, float(t)))
                except ValueError:
                    pass
        if len(m) < 2:
            self.res.config(text=tr("Enter at least 2 measurements."))
            return
        um, r2, bad = fit_um_per_pass(m)
        self.value = um
        txt = tr("{um} µm per pass   (R² = {r2})", um=f"{um:.1f}", r2=f"{r2:.3f}")
        if bad:
            txt += "\n" + tr("Suspicious measurements (ignored): {bad}", bad=", ".join(map(str, bad)))
        if r2 < 0.9:
            txt += "\n" + tr("Low R²: height does not rise linearly. The varnish is probably spreading; try a lower tint or more UV.")
        txt += "\n" + tr("0.5mm relief → {n} passes", n=max(1, round(500 / um)))
        self.res.config(text=txt)
        self.apply_btn.state(["!disabled"])

    def apply(self):
        if self.value:
            self.app.apply_changes({"um_per_pass": round(self.value, 1)})
