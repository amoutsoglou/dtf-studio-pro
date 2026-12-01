"""Αυτόματο smoke test του GUI (ανοίγει και κλείνει μόνο του)."""
import os
import sys
import time
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tkinter as tk
from tkinter import messagebox

messagebox.showinfo = messagebox.showerror = lambda *a, **k: print("  [dialog]", a[1][:120] if len(a) > 1 else a)
messagebox.askyesno = lambda *a, **k: False

from core.i18n import set_lang, tr
set_lang(os.environ.get("DTF_LANG", "en"))
from ui.main_window import MainWindow
from core.settings import MODES

errors = []


def main():
    root = tk.Tk()
    root.report_callback_exception = lambda e, v, tb: (errors.append(v), __import__("traceback").print_exception(e, v, tb))
    app = MainWindow(root)
    art = os.path.join(tempfile.gettempdir(), "dtf_test", "art.png")

    def wait(cond, timeout=60):
        t = time.time()
        while not cond() and time.time() - t < timeout:
            root.update()
            time.sleep(0.02)

    root.update()
    # θέμα: σκούρο bg στο root και στα dialogs
    from ui.theme import BG, PANEL, WIDGET
    assert str(root.cget("background")) == BG, f"root bg {root.cget('background')} ≠ {BG}"
    app.open_image(art)
    for mode in [m for m in MODES if m != "gang"]:
        app.result = None
        app.mode_cb.current(app.mode_keys.index(mode))
        app._on_mode()
        wait(lambda: app.result is not None and app.result.settings.mode == mode)
        ok = app.result is not None
        print(f"{mode}: {'OK' if ok else 'TIMEOUT'} · {app.status.cget('text')[:110]}")
        for i in range(4):
            app.nb_view.select(i)
            root.update()
        app.r_view.set("shaded"); app._render_view(); app.r_view.set("height"); app._render_view(); app.r_view.set("3d")
        app.layer_list.selection_clear(0, "end"); app.layer_list.selection_set("end"); app._render_layer()
    # έλεγχος διαχωρισμού UV/DTF στο UI: DTF δεν δείχνει βερνίκι, UV δεν δείχνει knockout
    app.mode_cb.current(app.mode_keys.index("dtf"))
    app._on_mode()
    root.update()
    t1 = app.nb_set.tab(1, "text")
    assert t1 == tr("White / Halftone"), f"DTF: τίτλος καρτέλας {t1!r} αναφέρει βερνίκι"
    assert not app.varnish_sec.winfo_ismapped(), "DTF: η ενότητα βερνικιού είναι ορατή"
    assert not any(sp.kind == "spot" and sp.spot == "RDG_GLOSS" for sp in app.result.separations), \
        "DTF: βγήκε varnish στρώμα"
    assert app.knockout_sec.winfo_ismapped(), "DTF: η ενότητα knockout λείπει"
    app.mode_cb.current(app.mode_keys.index("sticker"))
    app._on_mode()
    wait(lambda: app.result is not None and app.result.settings.mode == "sticker")
    root.update()
    t1 = app.nb_set.tab(1, "text")
    assert t1 == tr("White / Varnish"), f"UV: τίτλος καρτέλας {t1!r}"
    assert app.varnish_sec.winfo_ismapped(), "UV: η ενότητα βερνικιού είναι κρυμμένη"
    assert not app.knockout_sec.winfo_ismapped(), "UV: η ενότητα knockout είναι ορατή"
    print("διαχωρισμός UV/DTF UI: OK")

    # κλείδωμα αναλογίας: αλλάζεις μία κατεύθυνση, το άλλο μεταβάλλεται μόνο του (mm στην οθόνη)
    app.s.size_lock_ratio = True
    app.form.vars["width_cm"].set(100.0)          # 100mm = 10cm
    app.form._commit("width_cm")
    assert abs(app.s.height_cm - 10.0 * 400 / 600) < 0.11, f"lock: ύψος {app.s.height_cm} αντί 6.7"
    assert abs(app.form.vars["height_cm"].get() - 67.0) < 0.6, f"display mm: {app.form.vars['height_cm'].get()}"
    app.form.vars["height_cm"].set(90.0)          # 90mm = 9cm
    app.form._commit("height_cm")
    assert abs(app.s.width_cm - 9.0 * 600 / 400) < 0.11, f"lock: πλάτος {app.s.width_cm} αντί 13.5"
    app.s.size_lock_ratio = False
    print("κλείδωμα αναλογίας / mm: OK")

    # retro + υφή βερνικιού από τη φόρμα
    app.result = None
    app.form.vars["retro_enabled"].set(True)
    app.form._commit("retro_enabled")
    app.form.vars["vtex_enabled"].set(True)
    app.form._commit("vtex_enabled")
    wait(lambda: app.result is not None and app.result.settings.retro_enabled and app.result.settings.vtex_enabled)
    assert app.result is not None and any("texture" in sp.name for sp in app.result.separations), "retro/vtex GUI"
    for k in ("retro_enabled", "vtex_enabled"):
        app.form.vars[k].set(False)
        app.form._commit(k)
    print("retro / υφή βερνικιού: OK")

    # αλλαγή ρύθμισης από φόρμα
    app.form.vars["relief_height_mm"].set(0.8)
    app.form._commit("relief_height_mm")
    wait(lambda: app._pending is None)
    for fn in (app.open_cost, app.open_materials, app.open_history, app.open_queue, app.open_calib,
               app.open_gang, app.open_chat, app.open_ai_settings, app.show_help):
        fn()
        root.update()
        print(f"dialog {fn.__name__}: OK")
    tops = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
    assert tops, "δεν άνοιξε κανένα dialog"
    for tp in tops:
        assert str(tp.cget("background")) == BG, f"dialog bg {tp.cget('background')} ≠ {BG}"
    print("σκούρο θέμα: OK")
    app.suggest(False)
    root.update()
    time.sleep(0.3)
    root.update()
    print("ΣΦΑΛΜΑΤΑ:", len(errors))
    root.destroy()


main()
sys.exit(1 if errors else 0)
