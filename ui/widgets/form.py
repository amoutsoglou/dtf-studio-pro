"""
form.py - Settings form bound to a dataclass (JobSettings).
Each field: slider + spinbox / checkbox / list / file / colour.
Value change -> setattr on settings -> on_change(key).
Labels, tooltips and choice labels are passed through tr() at display time.
"""
import tkinter as tk
from tkinter import ttk, filedialog, colorchooser

from core.i18n import tr
from ui.theme import TOOLTIP_BG, FG as THEME_FG, PANEL


class ScrollFrame(ttk.Frame):
    def __init__(self, parent, **kw):
        super().__init__(parent, **kw)
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0, bg=PANEL)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas, padding=(6, 4))
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        for w in (self.canvas, self.inner):
            w.bind("<Enter>", lambda e: self._bind(True))
            w.bind("<Leave>", lambda e: self._bind(False))

    def _bind(self, on):
        if on:
            self.canvas.bind_all("<MouseWheel>", self._wheel)
        else:
            self.canvas.unbind_all("<MouseWheel>")

    def _wheel(self, e):
        # don't scroll the form while the pointer is over a slider/spinbox
        w = e.widget
        if isinstance(w, (ttk.Scale, tk.Scale, ttk.Spinbox, ttk.Combobox)):
            return
        self.canvas.yview_scroll(int(-e.delta / 120), "units")


class SettingsForm:
    def __init__(self, settings, on_change):
        self.s = settings
        self.on_change = on_change
        self.vars = {}
        self.kinds = {}
        self.rows = {}
        self._mute = False

    # ---------------- builders
    def section(self, parent, title):
        f = ttk.LabelFrame(parent, text=tr(title), padding=(6, 3))
        f.pack(fill="x", pady=(4, 2))
        f.columnconfigure(1, weight=1)
        return f

    def _row(self, parent, key, label, tip=None):
        r = parent.grid_size()[1]
        lb = ttk.Label(parent, text=label)
        lb.grid(row=r, column=0, sticky="w", padx=(0, 6), pady=1)
        if tip:
            Tooltip(lb, tip)
        self.rows.setdefault(key, []).append(lb)
        return r

    def num(self, parent, key, label, lo, hi, step=0.01, tip=None, integer=False, unit="", scale=1.0):
        """scale: display/settings unit multiplier (e.g. 10 -> cm in settings, mm on screen)."""
        r = self._row(parent, key, tr(label) + (f" ({unit})" if unit else ""), tip)
        var = tk.DoubleVar(value=getattr(self.s, key) * scale)
        sc = ttk.Scale(parent, from_=lo, to=hi, variable=var, orient="horizontal")
        sc.grid(row=r, column=1, sticky="ew", padx=2)
        fmt = "%.0f" if integer else ("%.2f" if step < 0.1 else "%.1f")
        sp = ttk.Spinbox(parent, from_=lo, to=hi, increment=step, textvariable=var, width=7, format=fmt)
        sp.grid(row=r, column=2, sticky="e")
        sp.bind("<Return>", lambda e: self._commit(key))
        sp.bind("<FocusOut>", lambda e: self._commit(key))
        sc.bind("<ButtonRelease-1>", lambda e: self._commit(key))
        sc.bind("<MouseWheel>", lambda e, v=var: (v.set(min(hi, max(lo, v.get() + (step if e.delta > 0 else -step)))),
                                                    self._commit(key)))
        var.trace_add("write", lambda *a: self._live(key))
        self.vars[key], self.kinds[key] = var, ("int" if integer else "float", lo, hi, scale)
        self.rows[key] += [sc, sp]

    def check(self, parent, key, label, tip=None):
        r = parent.grid_size()[1]
        var = tk.BooleanVar(value=bool(getattr(self.s, key)))
        cb = ttk.Checkbutton(parent, text=tr(label), variable=var, command=lambda: self._commit(key))
        cb.grid(row=r, column=0, columnspan=3, sticky="w", pady=1)
        if tip:
            Tooltip(cb, tip)
        self.vars[key], self.kinds[key] = var, ("bool",)
        self.rows[key] = [cb]

    def choice(self, parent, key, label, options, tip=None, width=22):
        """options: [(value, label)]; labels are shown translated."""
        r = self._row(parent, key, tr(label), tip)
        labels = [tr(l) for _, l in options]
        var = tk.StringVar()
        cb = ttk.Combobox(parent, values=labels, textvariable=var, state="readonly", width=width)
        cb.grid(row=r, column=1, columnspan=2, sticky="ew", padx=2)
        cb.bind("<<ComboboxSelected>>", lambda e: self._commit(key))
        self.vars[key], self.kinds[key] = var, ("choice", options)
        self.rows[key].append(cb)
        self._set_var(key, getattr(self.s, key))

    def text(self, parent, key, label, tip=None, browse=None, color=False):
        r = self._row(parent, key, tr(label), tip)
        var = tk.StringVar(value=str(getattr(self.s, key)))
        e = ttk.Entry(parent, textvariable=var)
        e.grid(row=r, column=1, sticky="ew", padx=2)
        e.bind("<Return>", lambda ev: self._commit(key))
        e.bind("<FocusOut>", lambda ev: self._commit(key))
        self.vars[key], self.kinds[key] = var, ("str",)
        self.rows[key].append(e)
        if browse or color:
            def pick():
                if color:
                    c = colorchooser.askcolor(var.get() or "#ffffff")[1]
                    v = c
                else:
                    v = filedialog.askopenfilename(filetypes=browse)
                if v:
                    var.set(v)
                    self._commit(key)
            b = ttk.Button(parent, text="…", width=3, command=pick)
            b.grid(row=r, column=2, sticky="e")
            self.rows[key].append(b)

    # ---------------- sync
    def _value(self, key):
        k = self.kinds[key]
        v = self.vars[key].get()
        sc = k[3] if len(k) > 3 else 1.0
        if k[0] == "float":
            return float(min(k[2], max(k[1], float(v)))) / sc
        if k[0] == "int":
            return int(round(min(k[2], max(k[1], float(v))) / sc))
        if k[0] == "bool":
            return bool(v)
        if k[0] == "choice":
            for val, lab in k[1]:
                if tr(lab) == v:
                    return val
            return getattr(self.s, key)
        return str(v)

    def _live(self, key):
        # slider moving: only update the value (commit happens on release)
        if self._mute:
            return
        try:
            setattr(self.s, key, self._value(key))
        except (tk.TclError, ValueError):
            pass

    def _commit(self, key):
        if self._mute:
            return
        try:
            v = self._value(key)
        except (tk.TclError, ValueError):
            self._set_var(key, getattr(self.s, key))
            return
        setattr(self.s, key, v)
        if self.kinds[key][0] in ("float", "int"):
            sc = self.kinds[key][3] if len(self.kinds[key]) > 3 else 1.0
            self._mute = True
            self.vars[key].set(round(v * sc, 3) if isinstance(v, float) else v * sc)
            self._mute = False
        self.on_change(key)

    def _set_var(self, key, v):
        k = self.kinds[key]
        if k[0] == "choice":
            lab = next((tr(l) for val, l in k[1] if val == v), tr(k[1][0][1]) if k[1] else "")
            self.vars[key].set(lab)
        elif k[0] == "bool":
            self.vars[key].set(bool(v))
        elif k[0] in ("float", "int") and len(k) > 3:
            self.vars[key].set(v * k[3])
        else:
            self.vars[key].set(v)

    def load(self, settings=None):
        if settings is not None:
            self.s = settings
        self._mute = True
        for key in self.vars:
            if hasattr(self.s, key):
                self._set_var(key, getattr(self.s, key))
        self._mute = False

    def enable(self, key, on=True):
        for w in self.rows.get(key, []):
            try:
                w.state(["!disabled"] if on else ["disabled"])
            except (AttributeError, tk.TclError):
                pass


class Tooltip:
    def __init__(self, widget, text):
        self.w, self.text, self.tip = widget, text, None
        widget.bind("<Enter>", self.show, add="+")
        widget.bind("<Leave>", self.hide, add="+")

    def show(self, _e=None):
        if self.tip:
            return
        x = self.w.winfo_rootx() + 20
        y = self.w.winfo_rooty() + self.w.winfo_height() + 2
        self.tip = tk.Toplevel(self.w)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry(f"+{x}+{y}")
        tk.Label(self.tip, text=tr(self.text), background=TOOLTIP_BG, foreground=THEME_FG, relief="solid",
                 borderwidth=1, wraplength=320, justify="left", padx=4, pady=2).pack()

    def hide(self, _e=None):
        if self.tip:
            self.tip.destroy()
            self.tip = None
