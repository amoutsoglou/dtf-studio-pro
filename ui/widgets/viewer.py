"""
viewer.py - Image canvas with zoom (mouse wheel, around the pointer), pan (drag),
double click = fit, mm rulers and position readout.
Keeps the original image and renders only the visible part (fast on large images).
"""
import tkinter as tk
import numpy as np
from PIL import Image, ImageTk


class ImageViewer(tk.Canvas):
    def __init__(self, parent, bg="#2a2c31", **kw):
        super().__init__(parent, bg=bg, highlightthickness=0, **kw)
        self.img = None            # PIL Image
        self.mm_per_px = None      # for position readout in mm
        self.zoom = 1.0
        self.ox = self.oy = 0.0    # canvas position (px) of image pixel (0,0)
        self._tk = None
        self._drag = None
        self._fit_pending = True
        self.on_click = None       # callback(x_img, y_img)
        self.status_cb = None
        self.bind("<Configure>", lambda e: self._fit() if self._fit_pending else self._render())
        self.bind("<MouseWheel>", self._wheel)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._move)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Double-Button-1>", lambda e: self.fit())
        self.bind("<Motion>", self._motion)

    def set_image(self, arr, mm_per_px=None, keep_view=True):
        if arr is None:
            self.img = None
            self.delete("all")
            return
        if isinstance(arr, np.ndarray):
            arr = Image.fromarray(arr)
        same = self.img is not None and self.img.size == arr.size
        old = self.img.size if self.img is not None else None
        self.img = arr
        self.mm_per_px = mm_per_px
        if keep_view and same:
            self._render()
        elif keep_view and old and self.winfo_width() > 1:
            # new resolution of the same image: keep the same view
            f = old[0] / arr.size[0]
            self.zoom *= f
            self._render()
        else:
            self._fit_pending = True
            self._fit()

    def fit(self):
        self._fit_pending = True
        self._fit()

    def _fit(self):
        if self.img is None:
            return
        cw, ch = self.winfo_width(), self.winfo_height()
        if cw < 10 or ch < 10:
            return
        w, h = self.img.size
        self.zoom = min(cw / w, ch / h) * 0.95
        self.ox = (cw - w * self.zoom) / 2
        self.oy = (ch - h * self.zoom) / 2
        self._fit_pending = False
        self._render()

    def zoom_100(self):
        if self.img is None:
            return
        cw, ch = self.winfo_width(), self.winfo_height()
        cx, cy = (cw / 2 - self.ox) / self.zoom, (ch / 2 - self.oy) / self.zoom
        self.zoom = 1.0
        self.ox, self.oy = cw / 2 - cx, ch / 2 - cy
        self._render()

    def _wheel(self, e):
        if self.img is None:
            return
        f = 1.25 if e.delta > 0 else 0.8
        nz = min(32.0, max(0.02, self.zoom * f))
        f = nz / self.zoom
        self.ox = e.x - (e.x - self.ox) * f
        self.oy = e.y - (e.y - self.oy) * f
        self.zoom = nz
        self._render()

    def _press(self, e):
        self._drag = (e.x, e.y, self.ox, self.oy, False)

    def _move(self, e):
        if not self._drag:
            return
        x0, y0, ox, oy, _ = self._drag
        if abs(e.x - x0) + abs(e.y - y0) > 3:
            self._drag = (x0, y0, ox, oy, True)
            self.ox, self.oy = ox + e.x - x0, oy + e.y - y0
            self._render()

    def _release(self, e):
        if self._drag and not self._drag[4] and self.on_click and self.img is not None:
            x, y = (e.x - self.ox) / self.zoom, (e.y - self.oy) / self.zoom
            if 0 <= x < self.img.size[0] and 0 <= y < self.img.size[1]:
                self.on_click(x, y)
        self._drag = None

    def _motion(self, e):
        if self.status_cb is None or self.img is None:
            return
        x, y = (e.x - self.ox) / self.zoom, (e.y - self.oy) / self.zoom
        if 0 <= x < self.img.size[0] and 0 <= y < self.img.size[1]:
            t = f"x {x:.0f}  y {y:.0f} px"
            if self.mm_per_px:
                t = f"x {x * self.mm_per_px:.1f}  y {y * self.mm_per_px:.1f} mm"
            self.status_cb(f"{t}   zoom {self.zoom * 100:.0f}%")

    def _render(self):
        self.delete("all")
        if self.img is None:
            return
        cw, ch = self.winfo_width(), self.winfo_height()
        w, h = self.img.size
        # visible region in image coordinates
        x0 = max(0, int((0 - self.ox) / self.zoom))
        y0 = max(0, int((0 - self.oy) / self.zoom))
        x1 = min(w, int((cw - self.ox) / self.zoom) + 2)
        y1 = min(h, int((ch - self.oy) / self.zoom) + 2)
        if x1 <= x0 or y1 <= y0:
            return
        crop = self.img.crop((x0, y0, x1, y1))
        tw = max(1, int(round((x1 - x0) * self.zoom)))
        th = max(1, int(round((y1 - y0) * self.zoom)))
        # >= 100%: nearest (sharp halftone dots), below: smooth
        res = Image.NEAREST if self.zoom >= 1 else Image.BILINEAR
        if tw * th > 12e6:
            return
        crop = crop.resize((tw, th), res)
        self._tk = ImageTk.PhotoImage(crop)
        self.create_image(self.ox + x0 * self.zoom, self.oy + y0 * self.zoom, image=self._tk, anchor="nw")
        # image border
        self.create_rectangle(self.ox, self.oy, self.ox + w * self.zoom, self.oy + h * self.zoom,
                              outline="#55585f")
