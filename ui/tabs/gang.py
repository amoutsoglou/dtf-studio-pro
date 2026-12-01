"""gang.py - Gang sheet dialog: design list with copies/width, nesting, preview, export."""
import os
import threading
import traceback
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import numpy as np

from core.i18n import tr
from core.settings import JobSettings, apply_mode_defaults
from ui.widgets.viewer import ImageViewer
from ui.threads import post


class GangDialog:
    def __init__(self, app):
        self.app = app
        self.top = tk.Toplevel(app.root)
        self.top.title(tr("Gang sheet – DTF roll"))
        self.top.geometry("1150x760")
        self.items = []   # [path, copies, width_cm]
        self.s = apply_mode_defaults(JobSettings(), "gang")
        for k in ("white_choke_mm", "ht_lpi", "dot_gain", "spot_white", "outdir"):
            setattr(self.s, k, getattr(app.s, k))
        self.result = None

        left = ttk.Frame(self.top, padding=6)
        left.pack(side="left", fill="y")
        cols = ("file", "copies", "width")
        self.tree = ttk.Treeview(left, columns=cols, show="headings", height=14)
        for c, t, w in (("file", "File", 220), ("copies", "Qty", 50), ("width", "Width cm", 80)):
            self.tree.heading(c, text=tr(t))
            self.tree.column(c, width=w, anchor="w" if c == "file" else "center")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", self._edit)
        b = ttk.Frame(left)
        b.pack(fill="x", pady=4)
        ttk.Button(b, text=tr("+ Add"), command=self.add).pack(side="left")
        ttk.Button(b, text=tr("Remove"), command=self.remove).pack(side="left", padx=4)
        ttk.Button(b, text=tr("Quantity/width…"), command=self._edit).pack(side="left")
        if app.path:
            self.items.append([app.path, 1, app.s.width_cm or 0.0])

        f = ttk.LabelFrame(left, text=tr("Roll"), padding=6)
        f.pack(fill="x", pady=4)
        self.vars = {}
        for key, lab, lo, hi in (("roll_width_cm", "Roll width (cm)", 10, 200), ("gang_spacing_mm", "Spacing (mm)", 0, 30),
                                 ("gang_margin_mm", "Margin (mm)", 0, 50), ("dpi", "DPI", 72, 720)):
            r = len(self.vars)
            ttk.Label(f, text=tr(lab)).grid(row=r, column=0, sticky="w")
            v = tk.DoubleVar(value=getattr(self.s, key))
            ttk.Spinbox(f, from_=lo, to=hi, textvariable=v, width=8).grid(row=r, column=1)
            self.vars[key] = v
        self.rot = tk.BooleanVar(value=True)
        self.mirror = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text=tr("Rotate 90° for better fit"), variable=self.rot).grid(columnspan=2, sticky="w")
        ttk.Checkbutton(f, text=tr("Mirror"), variable=self.mirror).grid(columnspan=2, sticky="w")
        ttk.Button(left, text=tr("Place & preview"), command=self.build).pack(fill="x", pady=2)
        ttk.Button(left, text=tr("Export PDF…"), command=self.export).pack(fill="x", pady=2)
        self.info = ttk.Label(left, text="", wraplength=360, justify="left")
        self.info.pack(fill="x", pady=4)

        self.view = ImageViewer(self.top)
        self.view.pack(side="left", fill="both", expand=True)
        self._fill()

    def _fill(self):
        self.tree.delete(*self.tree.get_children())
        for i, (p, n, w) in enumerate(self.items):
            self.tree.insert("", "end", iid=str(i), values=(os.path.basename(p), n, w or tr("file")))

    def add(self):
        for p in filedialog.askopenfilenames(parent=self.top, filetypes=[(tr("Images"), "*.png *.jpg *.jpeg *.tif *.webp")]):
            self.items.append([p, 1, self.app.s.width_cm or 0.0])
        self._fill()

    def remove(self):
        for i in sorted((int(x) for x in self.tree.selection()), reverse=True):
            self.items.pop(i)
        self._fill()

    def _edit(self, _e=None):
        sel = self.tree.selection()
        if not sel:
            return
        i = int(sel[0])
        from tkinter import simpledialog
        n = simpledialog.askinteger(tr("Quantity"), tr("Copies:"), initialvalue=self.items[i][1], minvalue=0, maxvalue=999, parent=self.top)
        if n is None:
            return
        w = simpledialog.askfloat(tr("Width"), tr("Width in cm (0 = from file):"), initialvalue=self.items[i][2],
                                  minvalue=0, maxvalue=200, parent=self.top)
        self.items[i][1] = n
        if w is not None:
            self.items[i][2] = w
        self._fill()

    def _settings(self):
        s = self.s.copy()
        for k, v in self.vars.items():
            setattr(s, k, int(v.get()) if k == "dpi" else float(v.get()))
        s.gang_rotate, s.mirror = self.rot.get(), self.mirror.get()
        return s

    def _run(self, s, then):
        if not self.items:
            messagebox.showinfo(tr("Gang"), tr("Add designs."), parent=self.top)
            return
        items = list(self.items)
        self.info.config(text=tr("Calculating…"))

        def work():
            from rip_export.gang import build_gang
            from core.image_io import load_image
            from core.transform import resize_to_cm
            from core.pipeline import build_print
            try:
                # Each design at its own width: no temp files needed,
                # ready RGBA images are passed straight to build_gang.
                srcs = []
                for p, n, w in items:
                    a = load_image(p)
                    if w > 0:
                        a = resize_to_cm(a, w, None, s.dpi)
                    srcs.append(a)
                sub = s.copy()
                sub.width_cm = sub.height_cm = 0
                res = build_gang(srcs, [it[1] for it in items], sub,
                                 progress=lambda m, f: post(lambda: self.info.config(text=m)))
                post(lambda: then(res))
            except Exception as ex:
                traceback.print_exc()
                post(lambda ex=ex: self.info.config(text=tr("Error: {ex}", ex=ex)))
        threading.Thread(target=work, daemon=True).start()

    def build(self):
        s = self._settings()
        prev = s.copy()
        prev.dpi = min(s.dpi, 60)
        self._run(prev, self._show)

    def _show(self, res):
        from core.pipeline import composite_preview
        import cv2
        self.result = res
        img = composite_preview(res, 2500)
        sc = img.shape[1] / res.width_px
        for pl in res.stats["placements"]:
            _, _, x, y, w, h, _ = pl
            if res.settings.mirror:
                x = res.width_px - x - w
            cv2.rectangle(img, (int(x * sc), int(y * sc)), (int((x + w) * sc), int((y + h) * sc)), (0, 140, 255), 1)
        self.view.set_image(img, 25.4 / res.dpi, keep_view=False)
        st = res.stats
        from jobflow.cost import estimate
        c = estimate(res)
        self.info.config(text=tr("{count} pieces · film length {length} cm · efficiency {eff}%\nCost ~{cost}€ · price {price}€",
                                 count=st['count'], length=st['length_cm'], eff=st['efficiency'],
                                 cost=f"{c.total_cost:.2f}", price=f"{c.price:.2f}"))

    def export(self):
        out = filedialog.asksaveasfilename(parent=self.top, defaultextension=".pdf", initialfile="gang_sheet.pdf",
                                           filetypes=[("PDF", "*.pdf")])
        if not out:
            return
        s = self._settings()

        def done(res):
            from core.pipeline import export_result
            try:
                files = export_result(res, out, layout="single")
                self._show(res)
                messagebox.showinfo(tr("Gang"), tr("Saved:") + "\n" + "\n".join(files), parent=self.top)
            except Exception as ex:
                messagebox.showerror(tr("Gang"), str(ex), parent=self.top)
        self._run(s, done)
