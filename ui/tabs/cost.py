"""cost.py - Costing and material management."""
import json
import tkinter as tk
from tkinter import ttk, messagebox
from dataclasses import fields, asdict

from core.i18n import tr
from jobflow.cost import CostRates, estimate
from jobflow.materials import Material

LABELS = {
    "cmyk_ml_m2": "CMYK ml/m² (100%)", "white_ml_m2": "White ml/m² per pass",
    "varnish_ml_m2": "Varnish ml/m² per pass", "cmyk_eur_l": "CMYK €/litre",
    "white_eur_l": "White €/litre", "varnish_eur_l": "Varnish €/litre",
    "substrate_eur_m2": "Material €/m²", "machine_eur_h": "Machine €/hour", "labour_eur_h": "Labour €/hour",
    "print_speed_m2_h": "Speed m²/hour per pass", "markup_pct": "Markup %", "min_price": "Minimum price €",
}


class CostDialog:
    def __init__(self, app):
        self.app = app
        self.r = CostRates.load()
        self.top = tk.Toplevel(app.root)
        self.top.title(tr("Costing"))
        self.top.geometry("640x560")
        left = ttk.LabelFrame(self.top, text=tr("Rates"), padding=6)
        left.pack(side="left", fill="y", padx=6, pady=6)
        self.vars = {}
        for i, f in enumerate(fields(CostRates)):
            ttk.Label(left, text=tr(LABELS.get(f.name, f.name))).grid(row=i, column=0, sticky="w")
            v = tk.DoubleVar(value=getattr(self.r, f.name))
            ttk.Entry(left, textvariable=v, width=9).grid(row=i, column=1, pady=1)
            self.vars[f.name] = v
        n = len(self.vars)
        ttk.Label(left, text=tr("Copies")).grid(row=n, column=0, sticky="w", pady=(8, 0))
        self.copies = tk.IntVar(value=1)
        ttk.Spinbox(left, from_=1, to=10000, textvariable=self.copies, width=8).grid(row=n, column=1, pady=(8, 0))
        ttk.Label(left, text=tr("Labour (minutes)")).grid(row=n + 1, column=0, sticky="w")
        self.lab = tk.DoubleVar(value=3)
        ttk.Entry(left, textvariable=self.lab, width=9).grid(row=n + 1, column=1)
        ttk.Button(left, text=tr("Calculate"), command=self.calc).grid(row=n + 2, column=0, pady=6, sticky="w")
        ttk.Button(left, text=tr("Save rates"), command=self.save).grid(row=n + 2, column=1, pady=6)
        self.out = tk.Text(self.top, width=40, relief="flat", background="#2b2c33",
                           foreground="#e8e8ed", insertbackground="#e8e8ed",
                           font=("Consolas", 10))
        self.out.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        self.calc()

    def _rates(self):
        r = CostRates()
        for k, v in self.vars.items():
            try:
                setattr(r, k, float(v.get()))
            except (tk.TclError, ValueError):
                pass
        return r

    def calc(self):
        self.out.delete("1.0", "end")
        res = self.app.result
        if res is None:
            self.out.insert("end", tr("No job. Open an image."))
            return
        c = estimate(res, self._rates(), max(1, int(self.copies.get())), float(self.lab.get()))
        self.out.insert("end", f"{res.width_mm:.0f} × {res.height_mm:.0f} mm  ×{self.copies.get()}\n\n")
        self.out.insert("end", "\n".join(c.lines()))
        self.out.insert("end", "\n\n" + tr("Per piece: {price} €", price=f"{c.price / max(1, self.copies.get()):.2f}"))
        self.out.insert("end", "\n\n" + tr("Coverage is computed from the actual layers\n"
                                            "(white mask, relief passes, etc.)."))

    def save(self):
        self._rates().save()
        self.calc()


class MaterialsDialog:
    def __init__(self, app):
        self.app = app
        self.lib = app.materials
        self.top = tk.Toplevel(app.root)
        self.top.title(tr("Materials"))
        self.top.geometry("760x460")
        self.lb = tk.Listbox(self.top, width=30, exportselection=False)
        self.lb.pack(side="left", fill="y", padx=6, pady=6)
        self.lb.bind("<<ListboxSelect>>", self.show)
        r = ttk.Frame(self.top, padding=6)
        r.pack(side="left", fill="both", expand=True)
        self.name = tk.StringVar()
        self.machine = tk.StringVar(value="uv")
        self.cost = tk.DoubleVar()
        ttk.Label(r, text=tr("Name")).grid(row=0, column=0, sticky="w")
        ttk.Entry(r, textvariable=self.name, width=36).grid(row=0, column=1, sticky="w")
        ttk.Label(r, text=tr("Machine")).grid(row=1, column=0, sticky="w")
        ttk.Combobox(r, values=["uv", "dtf"], textvariable=self.machine, state="readonly", width=6).grid(row=1, column=1, sticky="w")
        ttk.Label(r, text=tr("Cost €/m²")).grid(row=2, column=0, sticky="w")
        ttk.Entry(r, textvariable=self.cost, width=8).grid(row=2, column=1, sticky="w")
        ttk.Label(r, text=tr("Settings (JSON)")).grid(row=3, column=0, sticky="nw")
        self.ov = tk.Text(r, height=10, width=50)
        self.ov.grid(row=3, column=1, sticky="nsew")
        ttk.Label(r, text=tr("Note")).grid(row=4, column=0, sticky="w")
        self.note = tk.StringVar()
        ttk.Entry(r, textvariable=self.note, width=50).grid(row=4, column=1, sticky="w")
        b = ttk.Frame(r)
        b.grid(row=5, column=1, sticky="w", pady=6)
        ttk.Button(b, text=tr("Save"), command=self.save).pack(side="left")
        ttk.Button(b, text=tr("From current settings"), command=self.from_current).pack(side="left", padx=4)
        ttk.Button(b, text=tr("Delete"), command=self.delete).pack(side="left")
        ttk.Button(b, text=tr("Restore defaults"), command=self.reset).pack(side="left", padx=4)
        self.fill()

    def fill(self):
        self.lb.delete(0, "end")
        for m in self.lib.items:
            self.lb.insert("end", f"[{m.machine}] {tr(m.name)}")

    def show(self, _e=None):
        sel = self.lb.curselection()
        if not sel:
            return
        m = self.lib.items[sel[0]]
        # Name stays raw: it is the key used by upsert/remove.
        self.name.set(m.name)
        self.machine.set(m.machine)
        self.cost.set(m.cost_per_m2)
        self.note.set(m.note)
        self.ov.delete("1.0", "end")
        self.ov.insert("end", json.dumps(m.overrides, indent=1, ensure_ascii=False))

    def from_current(self):
        s = self.app.s
        keys = ("white_choke_mm", "white_passes", "white_tint", "varnish_tint", "varnish_spread_mm", "mirror",
                "knockout_black", "knockout_level", "dot_gain", "ht_lpi")
        self.ov.delete("1.0", "end")
        self.ov.insert("end", json.dumps({k: getattr(s, k) for k in keys}, indent=1))
        self.machine.set(s.machine)

    def save(self):
        try:
            ov = json.loads(self.ov.get("1.0", "end") or "{}")
        except json.JSONDecodeError as ex:
            messagebox.showerror(tr("Materials"), tr("Invalid JSON: {ex}", ex=ex), parent=self.top)
            return
        if not self.name.get().strip():
            return
        self.lib.upsert(Material(self.name.get().strip(), self.machine.get(), ov, float(self.cost.get()), self.note.get()))
        self.fill()
        self.app._mode_ui()

    def delete(self):
        if self.name.get():
            self.lib.remove(self.name.get())
            self.fill()

    def reset(self):
        if messagebox.askyesno(tr("Materials"), tr("Restore the default materials?"), parent=self.top):
            self.lib.reset()
            self.fill()
