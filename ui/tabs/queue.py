"""queue.py - Διάλογοι ουράς εργασιών και ιστορικού."""
import os
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from jobflow.queue import Job
from jobflow import history
from ui.threads import post

STATUS = {"pending": "αναμονή", "running": "τρέχει", "done": "έτοιμο", "error": "σφάλμα", "cancelled": "ακυρώθηκε"}


class QueueDialog:
    def __init__(self, app):
        self.app = app
        self.q = app.queue()
        self.top = tk.Toplevel(app.root)
        self.top.title("Ουρά εργασιών")
        self.top.geometry("900x480")
        cols = ("name", "mode", "status", "msg")
        self.tree = ttk.Treeview(self.top, columns=cols, show="headings")
        for c, t, w in (("name", "Αρχείο", 220), ("mode", "Λειτουργία", 120), ("status", "Κατάσταση", 90),
                        ("msg", "Μήνυμα", 400)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True, padx=6, pady=6)
        b = ttk.Frame(self.top, padding=6)
        b.pack(fill="x")
        ttk.Button(b, text="+ Αρχεία με τις τρέχουσες ρυθμίσεις", command=self.add_files).pack(side="left")
        ttk.Button(b, text="▲", width=3, command=lambda: self._move(-1)).pack(side="left", padx=2)
        ttk.Button(b, text="▼", width=3, command=lambda: self._move(1)).pack(side="left")
        ttk.Button(b, text="Αφαίρεση", command=self.remove).pack(side="left", padx=4)
        ttk.Button(b, text="Ξανά", command=self.retry).pack(side="left")
        ttk.Button(b, text="Καθάρισμα ολοκληρωμένων", command=self.q.clear_finished).pack(side="left", padx=4)
        ttk.Button(b, text="▶ Έναρξη", command=self.q.start).pack(side="right")
        ttk.Button(b, text="⏸ Παύση", command=self.pause).pack(side="right", padx=4)
        self.q.on_change = lambda: post(self.refresh)
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()

    def close(self):
        self.q.on_change = None
        self.top.destroy()

    def refresh(self):
        if not self.top.winfo_exists():
            return
        sel = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        for j in self.q.jobs:
            msg = j.message + (f" ({j.progress * 100:.0f}%)" if j.status == "running" else "")
            self.tree.insert("", "end", iid=j.id, values=(j.name, j.settings.get("mode"), STATUS.get(j.status, j.status), msg))
        for s in sel:
            if self.tree.exists(s):
                self.tree.selection_add(s)

    def add_files(self):
        paths = filedialog.askopenfilenames(parent=self.top, filetypes=[("Εικόνες", "*.png *.jpg *.jpeg *.tif *.webp")])
        if not paths:
            return
        out = self.app.s.outdir or filedialog.askdirectory(parent=self.top, title="Φάκελος εξόδου")
        if not out:
            return
        for p in paths:
            self.q.add(Job(p, self.app.s.to_dict(), out))

    def _sel(self):
        return list(self.tree.selection())

    def _move(self, d):
        for i in self._sel():
            self.q.move(i, d)

    def remove(self):
        for i in self._sel():
            self.q.remove(i)

    def retry(self):
        for i in self._sel():
            self.q.retry(i)

    def pause(self):
        self.q.paused = not self.q.paused


class HistoryDialog:
    def __init__(self, app):
        self.top = tk.Toplevel(app.root)
        self.top.title("Ιστορικό")
        self.top.geometry("1000x480")
        bar = ttk.Frame(self.top, padding=6)
        bar.pack(fill="x")
        ttk.Label(bar, text="Αναζήτηση:").pack(side="left")
        self.q = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.q, width=30)
        e.pack(side="left", padx=4)
        e.bind("<KeyRelease>", lambda ev: self.fill())
        ttk.Button(bar, text="Εξαγωγή CSV…", command=self.csv).pack(side="right")
        ttk.Button(bar, text="Καθάρισμα", command=self.clear).pack(side="right", padx=4)
        cols = ("time", "mode", "input", "size_mm", "passes", "cost", "price")
        self.tree = ttk.Treeview(self.top, columns=cols, show="headings")
        for c, t, w in (("time", "Ώρα", 120), ("mode", "Λειτουργία", 110), ("input", "Αρχείο", 300),
                        ("size_mm", "mm", 90), ("passes", "Στρώματα", 70), ("cost", "Κόστος €", 80), ("price", "Τιμή €", 80)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True, padx=6, pady=6)
        self.tree.bind("<Double-1>", self.open_out)
        self.fill()

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        self.rows = history.search(self.q.get())
        for i, r in enumerate(self.rows):
            self.tree.insert("", "end", iid=str(i), values=(r.get("time"), r.get("mode"), os.path.basename(r.get("input", "")),
                                                            r.get("size_mm"), r.get("passes"), r.get("cost"), r.get("price")))

    def open_out(self, _e=None):
        sel = self.tree.selection()
        if sel:
            p = self.rows[int(sel[0])].get("output", "")
            d = p if os.path.isdir(p) else os.path.dirname(p)
            if d and os.path.exists(d):
                os.startfile(d)

    def csv(self):
        p = filedialog.asksaveasfilename(parent=self.top, defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if p:
            history.export_csv(p)

    def clear(self):
        if messagebox.askyesno("Ιστορικό", "Διαγραφή όλου του ιστορικού;", parent=self.top):
            history.clear()
            self.fill()
