"""
main_window.py - Κύριο παράθυρο.

Αριστερά : ρυθμίσεις σε καρτέλες (Εργασία, Λευκό/Βερνίκι, Αυτοκόλλητο, Ανάγλυφο, Έξοδος)
Κέντρο   : προεπισκόπηση σε καρτέλες (Σύνθεση, Στρώματα, Ανάγλυφο 3D, Επίπεδα, Τομή)
Κάτω     : κατάσταση, προειδοποιήσεις, κόστος

Ζωντανή προεπισκόπηση: κάθε αλλαγή -> (καθυστέρηση 350ms) -> υπολογισμός σε
χαμηλότερη ανάλυση σε thread. Η εξαγωγή γίνεται πάντα στην πλήρη ανάλυση.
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

APP_TITLE = "DTF Studio Pro"
PREVIEW_MAX_PX = 1400
IMG_TYPES = [("Εικόνες", "*.png *.jpg *.jpeg *.tif *.tiff *.webp *.bmp"), ("Όλα", "*.*")]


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
        self.result = None            # προεπισκόπηση (χαμηλή ανάλυση)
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

    # ================================================================== UI
    def _style(self):
        from ui.theme import apply_theme
        apply_theme(self.root)

    def _build_menu(self):
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=0)
        f.add_command(label="Άνοιγμα εικόνας…", accelerator="Ctrl+O", command=self.open_image)
        self.recent_menu = tk.Menu(f, tearoff=0)
        f.add_cascade(label="Πρόσφατα", menu=self.recent_menu)
        f.add_separator()
        f.add_command(label="Εξαγωγή PDF για Flexi…", accelerator="Ctrl+E", command=self.export)
        f.add_command(label="Εξαγωγή PNG στρωμάτων…", command=lambda: self.export(pngs_only=True))
        f.add_separator()
        f.add_command(label="Αποθήκευση ρυθμίσεων ως…", command=self.save_preset)
        f.add_command(label="Φόρτωση ρυθμίσεων…", command=self.load_preset)
        f.add_separator()
        f.add_command(label="Έξοδος", command=self.on_close)
        m.add_cascade(label="Αρχείο", menu=f)

        t = tk.Menu(m, tearoff=0)
        t.add_command(label="Gang sheet (ρολό)…", accelerator="Ctrl+G", command=self.open_gang)
        t.add_command(label="Ουρά εργασιών (batch)…", accelerator="Ctrl+B", command=self.open_queue)
        t.add_command(label="Βαθμονόμηση ύψους ανάγλυφου…", command=self.open_calib)
        t.add_command(label="Κοστολόγηση…", accelerator="Ctrl+K", command=self.open_cost)
        t.add_command(label="Υλικά…", command=self.open_materials)
        t.add_command(label="Ιστορικό…", accelerator="Ctrl+H", command=self.open_history)
        m.add_cascade(label="Εργαλεία", menu=t)

        a = tk.Menu(m, tearoff=0)
        a.add_command(label="Αυτόματες προτάσεις (χωρίς AI)", command=lambda: self.suggest(False))
        a.add_command(label="Προτάσεις με AI", accelerator="Ctrl+I", command=lambda: self.suggest(True))
        a.add_command(label="Βοηθός (chat)…", accelerator="Ctrl+J", command=self.open_chat)
        a.add_command(label="Ρυθμίσεις AI…", command=self.open_ai_settings)
        m.add_cascade(label="AI", menu=a)

        v = tk.Menu(m, tearoff=0)
        v.add_command(label="Προσαρμογή", accelerator="0", command=lambda: self._viewer().fit())
        v.add_command(label="100%", accelerator="1", command=lambda: self._viewer().zoom_100())
        v.add_command(label="Ανανέωση προεπισκόπησης", accelerator="F5", command=self.refresh)
        m.add_cascade(label="Προβολή", menu=v)

        h = tk.Menu(m, tearoff=0)
        h.add_command(label="Οδηγός σειρών εκτύπωσης", command=self.show_help)
        h.add_command(label="Συντομεύσεις", command=self.show_keys)
        m.add_cascade(label="Βοήθεια", menu=h)
        self.root.config(menu=m)
        self._fill_recent()

    def _build_layout(self):
        # ---- toolbar
        tb = ttk.Frame(self.root, padding=(6, 4))
        tb.pack(fill="x")
        ttk.Button(tb, text="📂 Άνοιγμα", command=self.open_image).pack(side="left")
        ttk.Label(tb, text="  Λειτουργία:").pack(side="left")
        self.mode_var = tk.StringVar()
        self.mode_keys = list(MODES)
        labels = [f"{'UV' if MODES[k][0] == 'uv' else 'DTF'} · {MODES[k][1]}" for k in self.mode_keys]
        self.mode_cb = ttk.Combobox(tb, values=labels, state="readonly", width=34, textvariable=self.mode_var)
        self.mode_cb.pack(side="left", padx=4)
        self.mode_cb.bind("<<ComboboxSelected>>", self._on_mode)
        ttk.Label(tb, text="Υλικό:").pack(side="left", padx=(8, 0))
        self.mat_var = tk.StringVar(value="—")
        self.mat_cb = ttk.Combobox(tb, state="readonly", width=24, textvariable=self.mat_var)
        self.mat_cb.pack(side="left", padx=4)
        self.mat_cb.bind("<<ComboboxSelected>>", self._on_material)
        self.seq_lbl = ttk.Label(tb, text="", foreground=LINK)
        self.seq_lbl.pack(side="left", padx=10)
        ttk.Button(tb, text="Εξαγωγή PDF ▶", style="Big.TButton", command=self.export).pack(side="right")
        ttk.Button(tb, text="+ Ουρά", command=self.add_to_queue).pack(side="right", padx=4)
        ttk.Button(tb, text="✨ Προτάσεις", command=lambda: self.suggest(False)).pack(side="right", padx=4)

        pw = ttk.PanedWindow(self.root, orient="horizontal")
        pw.pack(fill="both", expand=True)

        # ---- αριστερά: ρυθμίσεις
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
        # αρχική ορατότητα spot_cut
        rows = self.form.rows.get("spot_cut")
        if rows:
            for w in rows:
                if not self.s.cut_contour:
                    w.grid_remove()

        # ---- κέντρο: προεπισκόπηση
        right = ttk.Frame(pw)
        pw.add(right, weight=1)
        self.nb_view = ttk.Notebook(right)
        self.nb_view.pack(fill="both", expand=True)
        self.nb_view.bind("<<NotebookTabChanged>>", lambda e: self._render_view())

        self.v_comp = self._view_tab("Σύνθεση")
        self.v_comp_opts = ttk.Frame(self.v_comp.master)
        self.show_white = tk.BooleanVar(value=True)
        self.show_orig = tk.BooleanVar(value=False)
        ttk.Checkbutton(self.v_comp_opts, text="Λευκό", variable=self.show_white,
                        command=self._render_view).pack(side="left")
        ttk.Checkbutton(self.v_comp_opts, text="Πρωτότυπο (χωρίς επεξεργασία)", variable=self.show_orig,
                        command=self._render_view).pack(side="left", padx=8)
        self.v_comp_opts.pack(fill="x", before=self.v_comp)

        # στρώματα
        f = ttk.Frame(self.nb_view)
        self.nb_view.add(f, text="Στρώματα")
        side = ttk.Frame(f, width=220)
        side.pack(side="left", fill="y")
        self.layer_list = tk.Listbox(side, width=30, activestyle="none", exportselection=False)
        self.layer_list.pack(fill="both", expand=True, padx=4, pady=4)
        self.layer_list.bind("<<ListboxSelect>>", lambda e: self._render_view())
        self.layer_info = ttk.Label(side, text="", wraplength=210, justify="left")
        self.layer_info.pack(fill="x", padx=4, pady=4)
        self.v_layer = ImageViewer(f)
        self.v_layer.pack(side="left", fill="both", expand=True)

        # ανάγλυφο 3D
        f = ttk.Frame(self.nb_view)
        self.nb_view.add(f, text="Ανάγλυφο 3D")
        ctl = ttk.Frame(f)
        ctl.pack(fill="x")
        self.r_view = tk.StringVar(value="3d")
        for val, lab in (("3d", "3D"), ("shaded", "Κάτοψη φωτισμένη"), ("height", "Χάρτης ύψους")):
            ttk.Radiobutton(ctl, text=lab, value=val, variable=self.r_view,
                            command=self._render_view).pack(side="left", padx=3)
        self.r_tilt = tk.DoubleVar(value=55)
        self.r_exag = tk.DoubleVar(value=4)
        self.r_light = tk.DoubleVar(value=135)
        for lab, var, lo, hi in (("Κλίση", self.r_tilt, 0, 80), ("Υπερβολή ύψους", self.r_exag, 1, 15),
                                 ("Φως", self.r_light, 0, 360)):
            ttk.Label(ctl, text="  " + lab).pack(side="left")
            sc = ttk.Scale(ctl, from_=lo, to=hi, variable=var, length=110)
            sc.pack(side="left")
            sc.bind("<ButtonRelease-1>", lambda e: self._render_view())
        self.v_relief = ImageViewer(f)
        self.v_relief.pack(fill="both", expand=True)

        # επίπεδα + τομή
        f = ttk.Frame(self.nb_view)
        self.nb_view.add(f, text="Επίπεδα / Τομή")
        ttk.Label(f, text="Κλικ στην εικόνα για τομή σε εκείνη τη γραμμή. Χρώμα = αριθμός περασμάτων.").pack(anchor="w")
        self.v_levels = ImageViewer(f, height=400)
        self.v_levels.pack(fill="both", expand=True)
        self.v_levels.on_click = self._on_section_click
        self.section_lbl = tk.Label(f, bg=PANEL, fg=DIM)
        self.section_lbl.pack(fill="x")
        self.levels_legend = ttk.Label(f, text="")
        self.levels_legend.pack(anchor="w")

        # ---- κάτω: κατάσταση
        bottom = ttk.Frame(self.root, padding=(6, 2))
        bottom.pack(fill="x")
        self.progress = ttk.Progressbar(bottom, length=160, mode="determinate", maximum=1.0)
        self.progress.pack(side="right")
        self.pos_lbl = ttk.Label(bottom, text="", width=34)
        self.pos_lbl.pack(side="right")
        self.status = ttk.Label(bottom, text="Άνοιξε μια εικόνα (Ctrl+O) ή σύρε τη διαδρομή εδώ.")
        self.status.pack(side="left")
        self.warn_lbl = ttk.Label(self.root, text="", style="Warn.TLabel", padding=(6, 0, 6, 4),
                                  wraplength=1300, justify="left")
        self.warn_lbl.pack(fill="x")
        for v in (self.v_comp, self.v_layer, self.v_relief, self.v_levels):
            v.status_cb = lambda t: self.pos_lbl.config(text=t)

    def _view_tab(self, title):
        f = ttk.Frame(self.nb_view)
        self.nb_view.add(f, text=title)
        v = ImageViewer(f)
        v.pack(fill="both", expand=True)
        return v

    def _viewer(self):
        return [self.v_comp, self.v_layer, self.v_relief, self.v_levels][self.nb_view.index("current")]

    # ------------------------------------------------------------ settings tabs
    def _scroll_tab(self, title):
        sf = ScrollFrame(self.nb_set)
        self.nb_set.add(sf, text=title)
        return sf.inner

    def _tab_job(self):
        p = self._scroll_tab("Εργασία")
        F = self.form
        self.machine_lbl = ttk.Label(p, text="", style="Title.TLabel")
        self.machine_lbl.pack(anchor="w", pady=(0, 4))
        sec = F.section(p, "Μέγεθος")
        F.num(sec, "dpi", "DPI", 150, 1440, 1, integer=True,
              tip="Grando: 720 (ποιότητα) ή 1440 (λεπτομέρεια). DTF: 300-360.")
        F.num(sec, "width_cm", "Πλάτος", 0, 1200, 1, unit="mm", scale=10.0,
              tip="0 = από το αρχείο. Με ύψος 0 κρατά αναλογία.")
        F.num(sec, "height_cm", "Ύψος", 0, 3000, 1, unit="mm", scale=10.0)
        F.check(sec, "size_lock_ratio", "Κλείδωμα αναλογίας",
                tip="Αλλάζεις πλάτος ή ύψος → το άλλο μεταβάλλεται μόνο του κρατώντας την αναλογία της εικόνας.")
        F.check(sec, "mirror", "Mirror (καθρέφτης)", tip="DTF ρούχα: ON. UV DTF αυτοκόλλητα: OFF.")
        self.size_lbl = ttk.Label(sec, text="", foreground=DIM)
        self.size_lbl.grid(column=0, columnspan=3, sticky="w")

        sec = F.section(p, "Φόντο")
        F.choice(sec, "bg_mode", "Αφαίρεση φόντου", [("none", "Όχι"), ("auto", "Αυτόματα (από άκρες)"),
                                                    ("white", "Λευκό"), ("black", "Μαύρο"), ("color", "Χρώμα…")])
        F.text(sec, "bg_color", "Χρώμα", color=True)
        F.num(sec, "bg_tolerance", "Ανοχή", 0.02, 0.5, 0.01,
              tip="Πόσο κοντά στο χρώμα φόντου θεωρείται φόντο. Αφαιρείται μόνο ό,τι αγγίζει τις άκρες.")
        F.num(sec, "alpha_threshold", "Κατώφλι διαφάνειας", 0.0, 0.5, 0.01,
              tip="Pixels με alpha κάτω από αυτό θεωρούνται διάφανα (χωρίς λευκό/βερνίκι).")

        sec = F.section(p, "Διπλή όψη")
        F.text(sec, "back_path", "Πίσω εικόνα", browse=IMG_TYPES,
               tip="Η εικόνα που φαίνεται από την πίσω πλευρά. Γίνεται mirror αυτόματα.")

    def _tab_inks(self):
        p = self._scroll_tab("Λευκό / Βερνίκι")
        F = self.form
        self.white_sec = F.section(p, "Λευκό")
        sec = self.white_sec
        F.check(sec, "white_enabled", "Λευκό στρώμα")
        F.num(sec, "white_choke_mm", "Choke", 0, 1, 0.01, unit="mm",
              tip="Πόσο μέσα από την άκρη σταματά το λευκό ώστε να μη φαίνεται. Grando: 0.18, DTF: 0.15.")
        F.num(sec, "white_passes", "Περάσματα (στο RIP)", 1, 4, 1, integer=True,
              tip="Ρυθμίζεται στο Flexi. Εδώ μετράει για κόστος/χρόνο.")
        F.num(sec, "white_tint", "Ένταση", 0, 100, 1, unit="%", integer=True)

        self.varnish_sec = F.section(p, "Βερνίκι (μόνο UV)")
        sec = self.varnish_sec
        F.check(sec, "varnish_enabled", "Βερνίκι (σφράγισμα/γυαλάδα)")
        F.num(sec, "varnish_tint", "Ένταση", 0, 100, 1, unit="%", integer=True, tip="Grando: 70%.")
        F.num(sec, "varnish_seal_passes", "Περάσματα σφραγίσματος", 1, 3, 1, integer=True)
        F.num(sec, "varnish_spread_mm", "Spread", 0, 2, 0.05, unit="mm",
              tip="Το βερνίκι βγαίνει λίγο έξω από το σχέδιο ώστε να το καλύπτει πλήρως.")

        self.halftone_sec = F.section(p, "Halftone (UV + DTF)")
        sec = self.halftone_sec
        F.check(sec, "halftone_alpha", "Ημιδιαφάνειες σε κουκκίδες",
                tip="Σκιές/glow γίνονται κουκκίδες: μαλακές μεταβάσεις χωρίς 'πλαστικό'. UV + DTF.")
        F.choice(sec, "ht_mode", "Μέθοδος", [("am", "AM (κουκκίδες)"), ("fm", "FM (stochastic)"),
                                             ("bayer", "Bayer"), ("threshold", "Κατώφλι")])
        F.num(sec, "ht_lpi", "LPI", 20, 85, 1, integer=True, tip="Grando: 45 LPI.")
        F.num(sec, "ht_angle", "Γωνία", 0, 90, 0.5, unit="°")
        F.choice(sec, "ht_shape", "Σχήμα / μοτίβο", SHAPE_LABELS,
                 tip="Κουκκίδες ή μοτίβα (γραμμές, κύματα, σταυρωτά…). Ισχύει μόνο για AM.")
        F.num(sec, "ht_roughness", "Τραχύτητα", 0, 100, 1, unit="%", integer=True,
              tip="Οργανικές/ακανόνιστες άκρες κουκκίδων (vintage). Κρύβει και το moiré. 0 = καθαρές.")
        F.num(sec, "dot_gain", "Dot gain", 0, 30, 0.5, unit="%", tip="Αντιστάθμιση. Grando: 12%.")
        F.check(sec, "white_soft_edges", "Halftone στις άκρες του λευκού",
                tip="Μαλακή μετάβαση λευκού στα όρια αντί σκληρής γραμμής.")

        self.knockout_sec = F.section(p, "Knockout μαύρου (DTF ρούχο)")
        sec = self.knockout_sec
        F.check(sec, "knockout_black", "Knockout μαύρου (το ύφασμα δίνει το μαύρο)")
        F.num(sec, "knockout_level", "Όριο μαύρου", 0, 0.5, 0.01)
        F.num(sec, "knockout_soft", "Μαλακή μετάβαση", 0.01, 0.3, 0.01)

    def _tab_sticker(self):
        p = self._scroll_tab("Αυτοκόλλητο")
        F = self.form
        sec = F.section(p, "Περίγραμμα")
        F.choice(sec, "border_style", "Περιθώριο", [("white", "Λευκό περιθώριο"), ("clear", "Διάφανο (μόνο βερνίκι)"),
                                                    ("none", "Χωρίς (κοπή στο σχέδιο)")])
        F.num(sec, "border_mm", "Πλάτος", 0, 10, 0.1, unit="mm")
        F.num(sec, "border_smooth_mm", "Εξομάλυνση", 0, 5, 0.1, unit="mm",
              tip="Στρογγυλεύει εσοχές ώστε η κοπή να είναι καθαρή.")
        sec = F.section(p, "Κοπή")
        F.num(sec, "cut_offset_mm", "Μετατόπιση κοπής", -2, 2, 0.05, unit="mm",
              tip="+ έξω από το σχήμα, − μέσα (bleed).\nΧρησιμοποιείται μόνο αν είναι ενεργοποιημένη η γραμμή κοπής στην καρτέλα Έξοδος.")

    def _tab_relief(self):
        p = self._scroll_tab("Ανάγλυφο")
        F = self.form
        sec = F.section(p, "Ύψος")
        F.num(sec, "relief_height_mm", "Μέγιστο ύψος", 0.05, 3, 0.05, unit="mm")
        F.num(sec, "um_per_pass", "Πάχος/πέρασμα", 5, 100, 0.5, unit="µm",
              tip="Από τη βαθμονόμηση (Εργαλεία → Βαθμονόμηση).")
        F.num(sec, "passes_override", "Περάσματα (0=αυτόματα)", 0, 100, 1, integer=True)
        self.passes_lbl = ttk.Label(sec, text="", foreground=LINK)
        self.passes_lbl.grid(column=0, columnspan=3, sticky="w")
        F.choice(sec, "relief_ink", "Μελάνι ανάγλυφου", [("varnish", "Βερνίκι (RDG_GLOSS)"), ("white", "Λευκό")])
        F.num(sec, "relief_tint", "% μελανιού ανά πέρασμα", 10, 100, 5, unit="%", integer=True,
              tip="Ίδιο % χρησιμοποιεί και η βαθμονόμηση· αν το αλλάξεις, ξανακάνε βαθμονόμηση.")

        sec = F.section(p, "Πηγή ύψους")
        F.choice(sec, "relief_source", "Πηγή", [
            ("hybrid", "Hybrid (φούσκωμα + λεπτομέρεια)"), ("volume", "Φούσκωμα (inflate)"),
            ("detail", "Λεπτομέρεια / υφή"), ("luma", "Φωτεινότητα (άσπρο=ψηλά)"),
            ("edges", "Γραμμές περιγράμματος"), ("ai", "AI βάθος (ONNX)"), ("file", "Δικός μου χάρτης")])
        F.num(sec, "volume_mm", "Ακτίνα φουσκώματος", 0.3, 15, 0.1, unit="mm",
              tip="Πόσο απότομα ανεβαίνει από την άκρη. Μεγάλο = πιο στρογγυλό.")
        F.check(sec, "volume_regions", "Φούσκωμα ανά χρωματική περιοχή",
                tip="Κάθε χρώμα (μάτια, γράμματα, σχήματα) φουσκώνει ξεχωριστά.")
        F.num(sec, "regions_k", "Πλήθος χρωμάτων", 2, 12, 1, integer=True)
        F.num(sec, "detail_weight", "Λεπτομέρεια", 0, 1, 0.01)
        F.num(sec, "detail_mm", "Κλίμακα λεπτομέρειας", 0.2, 5, 0.1, unit="mm")
        F.num(sec, "luma_weight", "Φωτεινότητα", 0, 1, 0.01)
        F.num(sec, "edge_width_mm", "Πλάτος γραμμών", 0.1, 3, 0.05, unit="mm")
        F.text(sec, "depth_file", "Χάρτης ύψους", browse=IMG_TYPES)
        F.text(sec, "ai_model", "Μοντέλο .onnx", browse=[("ONNX", "*.onnx")],
               tip="Depth-Anything V2 small ONNX. Χρειάζεται: pip install onnxruntime")

        sec = F.section(p, "Επεξεργασία")
        F.num(sec, "relief_gamma", "Gamma", 0.3, 3, 0.05, tip="<1 φουσκώνει τα χαμηλά, >1 τονίζει τις κορυφές.")
        F.num(sec, "relief_cut", "Αποκοπή χαμηλών", 0, 0.5, 0.01)
        F.num(sec, "relief_base", "Βάση", 0, 0.8, 0.01, tip="Ελάχιστο ύψος σε όλο το σχέδιο.")
        F.num(sec, "relief_blur_mm", "Εξομάλυνση", 0, 2, 0.05, unit="mm")
        F.num(sec, "edge_slope_mm", "Ράμπα άκρων", 0, 3, 0.05, unit="mm",
              tip="Ομαλή άνοδος στις άκρες: σταθερή στοίβα, χωρίς χτύπημα κεφαλής.")
        F.num(sec, "min_island_mm2", "Αφαίρεση νησίδων <", 0, 5, 0.05, unit="mm²")
        F.check(sec, "relief_invert", "Αντιστροφή (χαραγμένο)")
        F.choice(sec, "pass_order", "Σειρά περασμάτων", [("bottom_up", "Από κάτω προς τα πάνω (φαρδύ πρώτα)"),
                                                         ("top_down", "Από πάνω (στενό πρώτα)")])

    def _tab_output(self):
        p = self._scroll_tab("Έξοδος")
        F = self.form
        sec = F.section(p, "PDF για Flexi")
        F.choice(sec, "layout", "Διάταξη PDF", [("single", "Ένα PDF, μία σελίδα (όλα τα στρώματα spot — για Flexi)"),
                                                ("pages", "Ένα PDF, σελίδα ανά στρώμα"),
                                                ("files", "Ξεχωριστό PDF ανά στρώμα")],
                 tip="Flexi: ένα PDF με όλα τα στρώματα σε μία σελίδα (όπως το CorelDRAW).\nΑν υπάρχουν πολλά περάσματα ίδιου spot (ανάγλυφο), γίνεται αυτόματα σελίδα ανά στρώμα.")
        F.text(sec, "spot_white", "Spot λευκού", tip="Το όνομα πρέπει να ταιριάζει με το Flexi (π.χ. White, W1).")
        F.text(sec, "spot_varnish", "Spot βερνικιού", tip="Grando/Flexi: RDG_GLOSS.")
        F.check(sec, "cut_contour", "Γραμμή κοπής (CutContour)", tip="Το μηχάνημα δεν κάνει κοπή. Ξετσέκαρε για να μην βγαίνει στο PDF.")
        F.text(sec, "spot_cut", "Spot κοπής", tip="Όνομα spot (π.χ. CutContour). Χρησιμοποιείται μόνο αν είναι ενεργοποιημένη η γραμμή κοπής.")
        F.num(sec, "spot_white_override_pct", "Override % λευκού (0=από καρτέλα)", 0, 100, 1, unit="%", integer=True,
              tip="Αν >0, γράφει αυτό το % λευκού στο PDF αντί για την τιμή της καρτέλας Λευκό.")
        F.num(sec, "spot_varnish_override_pct", "Override % βερνικιού (0=από καρτέλα)", 0, 100, 1, unit="%", integer=True,
              tip="Αν >0, γράφει αυτό το % βερνικιού στο PDF αντί για την τιμή της καρτέλας Βερνίκι.")
        F.check(sec, "export_pngs", "Και PNG ανά στρώμα (+16-bit χάρτης ύψους)")
        F.text(sec, "outdir", "Φάκελος εξόδου", tip="Κενό = δίπλα στην εικόνα.")
        b = ttk.Button(sec, text="Επιλογή φακέλου…", command=self._pick_outdir)
        b.grid(column=1, sticky="w", pady=2)
        sec = F.section(p, "Σειρά εκτύπωσης")
        self.seq_text = tk.Text(sec, height=12, wrap="word", relief="flat",
                                background=WIDGET, foreground=FG, insertbackground=FG,
                                highlightthickness=1, highlightbackground="#3a3b44")
        self.seq_text.grid(column=0, columnspan=3, sticky="ew")

    def _tab_retro(self):
        p = self._scroll_tab("Retro / Υφή")
        F = self.form
        sec = F.section(p, "Retro look 1–4 χρωμάτων")
        F.check(sec, "retro_enabled", "Ενεργό (εικόνα σε 1–4 μελάνια + χαρτί)",
                tip="Η εικόνα ξαναχρωματίζεται σαν παλιό τύπωμα μεταξοτυπίας/offset με λίγα χρώματα. "
                    "Τυπώνεται ως CMYK.")
        F.num(sec, "retro_inks", "Πλήθος μελανιών", 1, 4, 1, integer=True)
        for i in range(1, 5):
            F.text(sec, f"retro_ink{i}", f"Μελάνι {i}", color=True)
        F.text(sec, "retro_paper", "Χαρτί / φόντο", color=True,
               tip="Χρώμα υποστρώματος. Δεν τυπώνεται (εκτός αν ενεργοποιήσεις το παρακάτω).")
        F.check(sec, "retro_print_paper", "Τύπωσε και το χρώμα χαρτιού",
                tip="Για υπόστρωμα που δεν έχει το χρώμα του χαρτιού: τυπώνεται όλη η επιφάνεια.")
        F.choice(sec, "retro_sep", "Διαχωρισμός", [("match", "Ταίριασμα χρώματος"),
                                                    ("tint", "Ζώνες φωτεινότητας (duotone)")])
        F.check(sec, "retro_auto_sort", "Αυτόματη σειρά μελανιών",
                tip="Ανοιχτά πρώτα, σκούρα από πάνω. Σε σκούρο χαρτί το πρώτο γίνεται καλυπτική βάση.")
        F.check(sec, "retro_opaque_first", "Πρώτο μελάνι καλυπτικό")
        F.num(sec, "retro_multiply", "Διαφάνεια μελανιών", 0, 100, 1, unit="%", integer=True,
              tip="100 = τα χρώματα αναμειγνύονται (overprint), 0 = το καθένα σκεπάζει το από κάτω.")
        F.choice(sec, "retro_pattern", "Μοτίβο", SHAPE_LABELS + [("fm", "FM (κόκκος)"), ("solid", "Συμπαγές")])
        F.num(sec, "retro_lpi", "LPI", 5, 85, 1, integer=True, tip="Χαμηλό = μεγάλες ορατές κουκκίδες (retro).")
        F.num(sec, "retro_angle", "Γωνία", 0, 90, 0.5, unit="°",
              tip="Κάθε μελάνι παίρνει δική του γωνία (απόσταση 90°/N ή 180°/N για γραμμές).")
        F.num(sec, "retro_roughness", "Τραχύτητα", 0, 100, 1, unit="%", integer=True)
        F.num(sec, "retro_brightness", "Φωτεινότητα", -50, 50, 1, integer=True)
        F.num(sec, "retro_contrast", "Αντίθεση", -50, 50, 1, integer=True)
        F.num(sec, "retro_fade", "Ξεθώριασμα", 0, 100, 1, unit="%", integer=True)
        F.num(sec, "retro_dust", "Σκόνη / γρατζουνιές", 0, 100, 1, unit="%", integer=True)
        F.num(sec, "retro_grain", "Κόκκος χαρτιού", 0, 100, 1, unit="%", integer=True,
              tip="Φαίνεται μόνο αν τυπώνεται το χρώμα χαρτιού.")
        F.num(sec, "retro_drift_mm", "Μετατόπιση πλακών", 0, 3, 0.05, unit="mm",
              tip="Ψεύτικη κακή εγγραφή (misregistration) για εφέ. 0 = ακριβές.")
        F.num(sec, "retro_seed", "Seed τυχαιότητας", 0, 999, 1, integer=True)

        self.vtex_sec = F.section(p, "Υφή βερνικιού από μοτίβο (μόνο UV)")
        sec = self.vtex_sec
        F.check(sec, "vtex_enabled", "Ενεργό (μοτίβο σε RDG_GLOSS πάνω από το σχέδιο)",
                tip="Τυπώνει το μοτίβο σε βερνίκι για ανάγλυφη/γυαλιστερή υφή, πριν το σφράγισμα.")
        F.choice(sec, "vtex_pattern", "Μοτίβο", SHAPE_LABELS + [("grain", "Κόκκος (χαρτί/άμμος)")])
        F.choice(sec, "vtex_source", "Πυκνότητα", [("fixed", "Σταθερή"), ("luma", "Από φωτεινότητα (άσπρο=πυκνό)"),
                                                   ("dark", "Από σκιές (μαύρο=πυκνό)")])
        F.num(sec, "vtex_coverage", "Κάλυψη", 5, 100, 1, unit="%", integer=True)
        F.num(sec, "vtex_lpi", "LPI", 3, 60, 1, integer=True, tip="Χαμηλό = χοντρές γραμμές/κουκκίδες που πιάνονται στο χέρι.")
        F.num(sec, "vtex_angle", "Γωνία", 0, 180, 0.5, unit="°")
        F.num(sec, "vtex_roughness", "Τραχύτητα", 0, 100, 1, unit="%", integer=True)
        F.num(sec, "vtex_passes", "Περάσματα (ύψος)", 1, 10, 1, integer=True,
              tip="Περισσότερα = πιο ψηλή υφή. Κάθε πέρασμα 100% βερνίκι.")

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
        # Halftone: και για τις δύο μηχανές (UV + DTF)
        for key in ("halftone_alpha", "ht_mode", "ht_lpi", "ht_angle", "ht_shape", "dot_gain",
                    "white_soft_edges"):
            self.form.enable(key, True)
        # Knockout: μόνο DTF ρούχο. Βερνίκι/relief: μόνο UV.
        for key in ("knockout_black", "knockout_level", "knockout_soft"):
            self.form.enable(key, is_dtf)
        for key in ("varnish_enabled", "varnish_tint", "varnish_seal_passes", "varnish_spread_mm"):
            self.form.enable(key, not is_dtf)
        vtex_ok = not is_dtf and s.mode not in ("double", "calib")
        for key in ("vtex_enabled", "vtex_pattern", "vtex_source", "vtex_coverage", "vtex_lpi",
                    "vtex_angle", "vtex_roughness", "vtex_passes"):
            self.form.enable(key, vtex_ok)
        # Ενότητες/τίτλοι: DTF δεν έχει βερνίκι, UV δεν έχει knockout
        self.nb_set.tab(1, text="Λευκό / Βερνίκι" if not is_dtf else "Λευκό / Halftone")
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
        tag = "DTF — ρούχο (ρολό 60cm)" if s.machine == "dtf" else "UV — Grando 6090 flatbed"
        self.machine_lbl.config(text=f"{tag}   ·   {mdesc}")
        self.passes_lbl.config(text=f"→ {s.relief_passes()} περάσματα × {s.um_per_pass:.1f}µm "
                                    f"= {s.relief_passes() * s.um_per_pass / 1000:.2f}mm")
        txt = MODES[s.mode][2]
        self.seq_lbl.config(text=txt)
        if self.src_rgba is not None:
            h, w = self.src_rgba.shape[:2]
            from core.transform import target_size_px
            tw, th = target_size_px((h, w), s.width_cm, s.height_cm, s.dpi)
            self.size_lbl.config(text=f"Αρχείο {w}×{h}px → {tw * 25.4 / s.dpi:.1f}×{th * 25.4 / s.dpi:.1f} mm, "
                                      f"{tw}×{th}px @ {s.dpi}dpi")
        self.seq_text.delete("1.0", "end")
        self.seq_text.insert("end", SEQ_HELP.get(s.mode, ""))

    def _on_setting(self, key):
        if key in ("relief_source",) and self.s.relief_source == "file" and not self.s.depth_file:
            messagebox.showinfo(APP_TITLE, "Διάλεξε αρχείο χάρτη ύψους στο πεδίο 'Χάρτης ύψους'.")
        # Κλείδωμα αναλογίας: αλλάζεις τη μία κατεύθυνση → το άλλο μέγεθος μόνο του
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
        # Εμφάνιση/απόκρυψη spot_cut ανάλογα με το cut_contour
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
        self.status.config(text=f"Υλικό: {m.name}. {m.note}")
        self.refresh()

    def _on_section_click(self, x, y):
        if self.result is None or self.result.relief is None:
            return
        img_h = self.v_levels.img.size[1]
        self.section_row = y / img_h
        self._render_section()

    # ================================================================ image
    def open_image(self, path=None):
        path = path or filedialog.askopenfilename(filetypes=IMG_TYPES)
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
        """Ίδιες ρυθμίσεις σε χαμηλότερο DPI (όλα είναι σε mm, οπότε το αποτέλεσμα είναι ίδιο)."""
        s = self.s.copy()
        h, w = self.src_rgba.shape[:2] if self.src_rgba is not None else (1000, 1000)
        if s.width_cm <= 0 and s.height_cm <= 0:
            s.width_cm = w / s.dpi * 2.54
        from core.transform import target_size_px
        tw, th = target_size_px((h, w), s.width_cm, s.height_cm, s.dpi)
        scale = min(1.0, PREVIEW_MAX_PX / max(tw, th))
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
        self.status.config(text="Υπολογισμός…")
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
            self.status.config(text=f"Σφάλμα: {err}")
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
        txt = f"Έτοιμο σε {dt:.1f}s · {res.width_mm:.1f}×{res.height_mm:.1f} mm · {len(res.separations)} στρώματα"
        if res.relief is not None:
            txt += f" · ανάγλυφο {res.relief.stats.get('max_height_mm', 0):.2f} mm σε {res.relief.n_passes} περάσματα"
        try:
            from jobflow.cost import estimate
            c = estimate(res)
            txt += f" · ~{c.total_cost:.2f}€ κόστος / {c.price:.2f}€ τιμή"
        except Exception:
            pass
        self.status.config(text=txt + f"   (προεπισκόπηση {res.dpi} dpi)")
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
            self.status.config(text=f"Σφάλμα προβολής: {ex}")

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
            # μαύρο = μελάνι (όπως το βλέπει το RIP)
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
        info = f"{sp.name}\nΤύπος: {'CMYK (RGB εικόνα)' if sp.kind == 'rgb' else ('Spot ' + sp.spot if sp.kind == 'spot' else 'Vector κοπή')}"
        if sp.kind == "spot":
            info += f"\nTint: {sp.tint * 100:.0f}%\nΚάλυψη: {cov / 100:.1f} cm²"
        if sp.kind == "cut":
            info += f"\nΚαμπύλες: {len(sp.paths_mm)}\nΜήκος: {sum(np.linalg.norm(np.diff(p, axis=0), axis=1).sum() for p in sp.paths_mm) / 10:.1f} cm"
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
                                      text="Η λειτουργία δεν έχει ανάγλυφο. Διάλεξε 'Αυτοκόλλητο με ανάγλυφο' ή 'Ανάγλυφο σε αντικείμενο'.")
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
        self.levels_legend.config(text="Εμβαδόν ανά πέρασμα (cm²): " +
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
            messagebox.showinfo(APP_TITLE, "Άνοιξε πρώτα μια εικόνα.")
            return
        if self.s.mode == "gang":
            self.open_gang()
            return
        d, stem = self._out_base()
        if pngs_only:
            out = filedialog.askdirectory(initialdir=d, title="Φάκελος για PNG")
            if not out:
                return
        else:
            out = filedialog.asksaveasfilename(initialdir=d, initialfile=stem + ".pdf",
                                               defaultextension=".pdf", filetypes=[("PDF", "*.pdf")])
            if not out:
                return
        s = self.s.copy()
        src = self.src_rgba
        self.status.config(text="Εξαγωγή σε πλήρη ανάλυση…")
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
                    APP_TITLE, "Δεν φτάνει η μνήμη. Μείωσε DPI ή μέγεθος."))
            except Exception as ex:
                traceback.print_exc()
                post(lambda ex=ex: messagebox.showerror(APP_TITLE, f"Η εξαγωγή απέτυχε:\n{ex}"))
        threading.Thread(target=work, daemon=True).start()

    def _exported(self, files, res):
        self.progress["value"] = 1.0
        self.status.config(text=f"Αποθηκεύτηκαν {len(files)} αρχεία · {res.width_mm:.1f}×{res.height_mm:.1f}mm @ {res.dpi}dpi")
        msg = "Αποθηκεύτηκαν:\n" + "\n".join(os.path.basename(f) for f in files[:12])
        if len(files) > 12:
            msg += f"\n… και {len(files) - 12} ακόμα"
        msg += f"\n\nΣειρά: {res.sequence_text()}"
        if res.settings.mirror and res.settings.mode != "calib":
            msg += ("\n\n⚠ Το αρχείο είναι ΗΔΗ καθρεφτισμένο (mirror).\n"
                    "Στο Flexi κράτα το Mirror ΚΛΕΙΣΤΟ, αλλιώς θα τυπωθεί ανάποδα.")
        if messagebox.askyesno(APP_TITLE, msg + "\n\nΆνοιγμα φακέλου;"):
            try:
                os.startfile(os.path.dirname(os.path.abspath(files[0])))
            except Exception:
                pass

    def add_to_queue(self):
        if not self.path:
            messagebox.showinfo(APP_TITLE, "Άνοιξε πρώτα μια εικόνα.")
            return
        from jobflow.queue import Job
        d, _ = self._out_base()
        self.queue().add(Job(self.path, self.s.to_dict(), d))
        self.status.config(text=f"Προστέθηκε στην ουρά: {os.path.basename(self.path)}")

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
            messagebox.showinfo(APP_TITLE, "Άνοιξε πρώτα μια εικόνα.")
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
        p = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("Ρυθμίσεις", "*.json")])
        if p:
            import json
            with open(p, "w", encoding="utf-8") as f:
                json.dump(self.s.to_dict(), f, indent=2, ensure_ascii=False)

    def load_preset(self):
        p = filedialog.askopenfilename(filetypes=[("Ρυθμίσεις", "*.json")])
        if not p:
            return
        import json
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
            new = JobSettings.from_dict(d)
        except Exception as ex:
            messagebox.showerror(APP_TITLE, f"Άκυρο αρχείο: {ex}")
            return
        for k, v in new.to_dict().items():
            setattr(self.s, k, v)
        self.form.load()
        self._mode_ui()
        self.refresh()

    def show_help(self):
        top = tk.Toplevel(self.root)
        top.title("Σειρές εκτύπωσης")
        t = tk.Text(top, wrap="word", width=90, height=32,
                    background=WIDGET, foreground=FG, insertbackground=FG,
                    relief="flat", highlightthickness=0)
        t.pack(fill="both", expand=True)
        for k, (mach, title, seq) in MODES.items():
            t.insert("end", f"■ {title}  [{MACHINES[mach]}]\n{seq}\n{SEQ_HELP.get(k, '')}\n\n")
        t.config(state="disabled")

    def show_keys(self):
        messagebox.showinfo(APP_TITLE, "Ctrl+O άνοιγμα · Ctrl+E εξαγωγή · F5 ανανέωση\n"
                                       "Ctrl+1..4 καρτέλες προεπισκόπησης · 0 προσαρμογή · 1 = 100%\n"
                                       "Ροδέλα: zoom · Σύρσιμο: μετακίνηση · Διπλό κλικ: προσαρμογή\n"
                                       "Ctrl+G gang sheet · Ctrl+B ουρά · Ctrl+K κόστος · Ctrl+H ιστορικό\n"
                                       "Ctrl+I προτάσεις AI · Ctrl+J βοηθός")

    def on_close(self):
        try:
            save_json("settings.json", {"job": self.s.to_dict(), "recent": self.recent})
        except Exception:
            pass
        if self._queue is not None and self._queue.running:
            if not messagebox.askyesno(APP_TITLE, "Η ουρά τρέχει ακόμα. Κλείσιμο;"):
                return
        self.root.destroy()


SEQ_HELP = {
    "sticker": "1. White (choke, συνήθως 2 περάσματα) – πάνω στην κόλλα του A-film\n"
               "2. CMYK\n3. Varnish (σφράγισμα/γυαλάδα)\nMirror OFF. CutContour για plotter/κοπτικό.\n"
               "Στο Flexi: White & RDG_GLOSS ως spot, overprint ON.",
    "sticker_relief": "1. White\n2. CMYK\n3. Relief 1…N (RDG_GLOSS, σωρευτικά: το 1ο φαρδύτερο)\n4. Varnish seal\n"
                      "Κάθε πέρασμα είναι ξεχωριστή σελίδα στο PDF: τύπωσέ τες με τη σειρά, χωρίς μετακίνηση του υλικού.",
    "photo_relief": "1. (White αν το υλικό είναι σκούρο/διάφανο)\n2. CMYK\n3. Relief 1…N\n4. Varnish seal\n"
                    "Για ξύλο, δέρμα, μέταλλο, καμβά.",
    "double": "1. Back CMYK (mirror: διαβάζεται σωστά από πίσω)\n2. White blocker (χωρίζει τις δύο όψεις)\n"
              "3. Front CMYK\n4. Varnish\nΓια διάφανο ακρυλικό/γυαλί.",
    "calib": "Τυπώνει τετράγωνα με 1…N περάσματα βερνικιού. Μέτρησε το ύψος κάθε τετραγώνου\n"
             "(μικρόμετρο, αφαιρώντας το πάχος του υλικού) και βάλε τις τιμές στο Εργαλεία → Βαθμονόμηση.",
    "dtf": "1. CMYK\n2. White (choke 0.15mm)\nMirror ON στο αρχείο → στο Flexi Mirror ΚΛΕΙΣΤΟ.\n"
           "Μετά: σκόνη TPU, φούρνος, πρέσα.\n"
           "Ημιδιαφάνειες → κουκκίδες για μαλακό αποτέλεσμα.",
    "gang": "Πολλά σχέδια σε ρολό 60cm με αυτόματη τοποθέτηση. CMYK → White.\n"
            "Mirror ON στο αρχείο → στο Flexi Mirror ΚΛΕΙΣΤΟ.",
}
