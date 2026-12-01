#!/usr/bin/env python3
"""DTF Studio Pro - σημείο εκκίνησης."""
import os
import sys
import traceback

BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main():
    import tkinter as tk
    from tkinter import messagebox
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
        messagebox.showerror("DTF Studio Pro", f"Απρόσμενο σφάλμα:\n{val}")
    root.report_callback_exception = report
    from ui.main_window import MainWindow
    app = MainWindow(root)
    if len(sys.argv) > 1 and os.path.exists(sys.argv[1]):
        root.after(200, lambda: app.open_image(sys.argv[1]))
    root.mainloop()


if __name__ == "__main__":
    main()
