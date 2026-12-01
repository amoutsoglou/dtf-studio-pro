"""calib.py - Βαθμονόμηση ύψους ανάγλυφου (τετράγωνα 1…N περασμάτων)."""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from core.settings import JobSettings, apply_mode_defaults


class CalibDialog:
    def __init__(self, app):
        self.app = app
        self.top = tk.Toplevel(app.root)
        self.top.title("Βαθμονόμηση ύψους ανάγλυφου")
        self.top.geometry("600x750")
        
        nb = ttk.Notebook(self.top)
        nb.pack(fill="both", expand=True, padx=8, pady=6)
        
        # Tab 1: Simple calibration
        self.tab_simple = ttk.Frame(nb)
        nb.add(self.tab_simple, text="Απλό (τετράγωνα)")
        self._build_simple(self.tab_simple)
                
        # Results area (shared)
        self.res = ttk.Label(self.top, text="", wraplength=560, justify="left", padding=8)
        self.res.pack(fill="x", padx=8)
        self.value = None

    def _build_simple(self, parent):
        f = ttk.LabelFrame(parent, text="1. Δοκιμαστικό τετράγωνα", padding=8)
        f.pack(fill="x", padx=8, pady=6)
        self.steps = tk.IntVar(value=self.app.s.calib_steps)
        self.sq = tk.DoubleVar(value=self.app.s.calib_square_mm)
        self.gap = tk.DoubleVar(value=self.app.s.calib_gap_mm)
        ttk.Label(f, text="Τετράγωνα (1…N περάσματα):").grid(row=0, column=0, sticky="w")
        ttk.Spinbox(f, from_=2, to=40, textvariable=self.steps, width=6).grid(row=0, column=1)
        ttk.Label(f, text="Πλευρά (mm):").grid(row=1, column=0, sticky="w")
        ttk.Spinbox(f, from_=5, to=40, textvariable=self.sq, width=6).grid(row=1, column=1)
        ttk.Label(f, text="Κενό (mm):").grid(row=2, column=0, sticky="w")
        ttk.Spinbox(f, from_=1, to=20, textvariable=self.gap, width=6).grid(row=2, column=1)
        ttk.Button(f, text="Εξαγωγή PDF δοκιμαστικού…", command=self.export).grid(row=3, column=0, columnspan=2, pady=4, sticky="w")
        ttk.Label(f, text="Κάθε πέρασμα = σελίδα. Τύπωσε όλες με τη σειρά χωρίς να μετακινήσεις το υλικό.",
                  wraplength=520, foreground="#9b9ba6").grid(row=4, column=0, columnspan=2, sticky="w")

        f = ttk.LabelFrame(parent, text="2. Μετρήσεις (ύψος πάνω από το υλικό, mm)", padding=8)
        f.pack(fill="both", expand=True, padx=8, pady=6)
        self.grid = ttk.Frame(f)
        self.grid.pack(fill="both", expand=True)
        ttk.Button(f, text="Ανανέωση πεδίων", command=self._fields).pack(anchor="w")
        self.entries = []
        self._fields()

        b = ttk.Frame(parent, padding=8)
        b.pack(fill="x")
        ttk.Button(b, text="Υπολογισμός", command=self.fit).pack(side="left")
        self.apply_btn = ttk.Button(b, text="Χρήση στο ανάγλυφο", command=self.apply, state="disabled")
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
            messagebox.showinfo("Βαθμονόμηση", "Αποθηκεύτηκε:\n" + "\n".join(files), parent=self.top)
            self._fields()
        except Exception as ex:
            messagebox.showerror("Βαθμονόμηση", str(ex), parent=self.top)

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
            self.res.config(text="Βάλε τουλάχιστον 2 μετρήσεις.")
            return
        um, r2, bad = fit_um_per_pass(m)
        self.value = um
        txt = f"{um:.1f} µm ανά πέρασμα   (R² = {r2:.3f})"
        if bad:
            txt += f"\nΎποπτες μετρήσεις (αγνοήθηκαν): {', '.join(map(str, bad))}"
        if r2 < 0.9:
            txt += "\nΧαμηλό R²: το ύψος δεν ανεβαίνει γραμμικά. Πιθανώς απλώνει το βερνίκι, δοκίμασε μικρότερο tint ή περισσότερο UV."
        txt += f"\n0.5mm ανάγλυφο → {max(1, round(500 / um))} περάσματα"
        self.res.config(text=txt)
        self.apply_btn.state(["!disabled"])

    def apply(self):
        if self.value:
            self.app.apply_changes({"um_per_pass": round(self.value, 1)})
