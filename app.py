#!/usr/bin/env python3
"""DTF Studio Pro - entry point."""
import locale
import os
import sys
import traceback

BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _detect_lang() -> str:
    """Saved language from settings.json, else the OS UI language (Greek -> "el"), else "en"."""
    try:
        import jobflow.storage
        lang = (jobflow.storage.load_json("settings.json", {}) or {}).get("lang")
        if lang:
            return lang
    except Exception:
        pass
    try:
        import ctypes
        if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x08:
            return "el"
    except Exception:
        pass
    try:
        loc = locale.getlocale()[0] or ""
        if loc.startswith("el") or loc.startswith("Greek"):
            return "el"
    except Exception:
        pass
    return "en"


def main():
    import tkinter as tk
    from tkinter import messagebox
    from core.i18n import set_lang, tr
    set_lang(_detect_lang())  # must run before any UI is built
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    ico = os.path.join(BASE, "dtf_studio.ico")
    if os.path.exists(ico):
        try:
            root.iconbitmap(ico)
        except tk.TclError:
            pass

    def report(exc, val, tb):
        traceback.print_exception(exc, val, tb)
        messagebox.showerror("DTF Studio Pro", tr("Unexpected error:\n{err}", err=val))
    root.report_callback_exception = report
    from ui.main_window import MainWindow
    app = MainWindow(root)
    if len(sys.argv) > 1 and os.path.exists(sys.argv[1]):
        root.after(200, lambda: app.open_image(sys.argv[1]))
    root.mainloop()


if __name__ == "__main__":
    main()
