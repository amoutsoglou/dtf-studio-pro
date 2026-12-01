"""
theme.py - Σκούρο (black) θέμα: ttk styles + tk option database.

Καλείται μία φορά στην εκκίνηση (MainWindow._style). Τα widgets που έχουν
ρητό χρώμα (hardcoded) παίρνουν τις σταθερές από εδώ.
"""
import tkinter as tk
from tkinter import ttk

# ---- παλέτα
BG = "#1b1c20"        # παράθυρο / φόντο
PANEL = "#232429"     # πλαίσια, ενότητες, καρτέλες
WIDGET = "#2b2c33"    # entries, listbox, text, treeview
TAB = "#2f3038"       # ενεργή καρτέλα / headings
FG = "#e8e8ed"        # κείμενο
DIM = "#9b9ba6"       # δευτερεύον κείμενο
ACCENT = "#4f8fd6"    # μπλε accent
LINK = "#8fb8e8"      # ανοιχτό μπλε κείμενο
SELECT = "#2f5f96"    # επιλογή
BORDER = "#3a3b44"    # περιγράμματα
WARN = "#e0a33d"      # προειδοποιήσεις
ERR = "#ff8080"       # σφάλματα
CANVAS = "#141519"    # viewer
BTN = "#33343c"       # κουμπιά
BTN_ACTIVE = "#40424d"
TOOLTIP_BG = "#2f3038"


def apply_theme(root: tk.Tk):
    st = ttk.Style(root)
    try:
        st.theme_use("clam")          # clam δέχεται πλήρη restyle
    except tk.TclError:
        pass

    st.configure(".", background=PANEL, foreground=FG, fieldbackground=WIDGET,
                 bordercolor=BORDER, lightcolor=PANEL, darkcolor=PANEL,
                 troughcolor=WIDGET, selectbackground=SELECT, selectforeground=FG,
                 insertcolor=FG, focuscolor=PANEL)
    st.configure("TFrame", background=PANEL)
    st.configure("TLabel", background=PANEL, foreground=FG)
    st.configure("Title.TLabel", font=("Segoe UI", 11, "bold"), foreground=FG)
    st.configure("Warn.TLabel", foreground=WARN)
    st.configure("TButton", background=BTN, foreground=FG, bordercolor=BORDER,
                 lightcolor=BTN, darkcolor=BTN, focuscolor=PANEL, padding=(8, 3))
    st.map("TButton", background=[("active", BTN_ACTIVE), ("pressed", SELECT)],
           foreground=[("disabled", DIM)])
    st.configure("Big.TButton", font=("Segoe UI", 10, "bold"), padding=(12, 6),
                 background=SELECT, foreground=FG)
    st.map("Big.TButton", background=[("active", ACCENT), ("pressed", "#26497a")])
    st.configure("TCheckbutton", background=PANEL, foreground=FG, focuscolor=PANEL)
    st.map("TCheckbutton", background=[("active", PANEL)], foreground=[("disabled", DIM)])
    st.configure("TRadiobutton", background=PANEL, foreground=FG, focuscolor=PANEL)
    st.map("TRadiobutton", background=[("active", PANEL)])
    st.configure("TEntry", fieldbackground=WIDGET, foreground=FG, insertcolor=FG,
                 bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER)
    st.configure("TSpinbox", fieldbackground=WIDGET, foreground=FG, arrowcolor=FG,
                 bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER, background=WIDGET)
    st.map("TSpinbox", fieldbackground=[("disabled", PANEL)], foreground=[("disabled", DIM)])
    st.configure("TCombobox", fieldbackground=WIDGET, foreground=FG, background=WIDGET,
                 arrowcolor=FG, bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER,
                 insertcolor=FG)
    st.map("TCombobox", fieldbackground=[("readonly", WIDGET)],
           foreground=[("readonly", FG)], selectbackground=[("readonly", WIDGET)],
           selectforeground=[("readonly", FG)])
    st.configure("TScale", background=PANEL, troughcolor=WIDGET, bordercolor=PANEL,
                 lightcolor=ACCENT, darkcolor=ACCENT)
    st.configure("TNotebook", background=PANEL, bordercolor=BORDER, borderwidth=0)
    st.configure("TNotebook.Tab", background=TAB, foreground=DIM, padding=(12, 5),
                 borderwidth=0, focuscolor=PANEL)
    st.map("TNotebook.Tab", background=[("selected", PANEL), ("active", BTN_ACTIVE)],
           foreground=[("selected", FG), ("active", FG)])
    st.configure("TLabelframe", background=PANEL, bordercolor=BORDER, borderwidth=1)
    st.configure("TLabelframe.Label", background=PANEL, foreground=LINK, font=("Segoe UI", 9, "bold"))
    st.configure("TPanedwindow", background=BORDER)
    st.configure("TSeparator", background=BORDER)
    st.configure("TScrollbar", background=WIDGET, troughcolor=PANEL, bordercolor=PANEL,
                 arrowcolor=FG, lightcolor=BTN, darkcolor=BTN)
    st.map("TScrollbar", background=[("active", BTN_ACTIVE), ("pressed", SELECT)])
    st.configure("Vertical.TScrollbar", background=WIDGET, troughcolor=PANEL, bordercolor=PANEL,
                 arrowcolor=FG, lightcolor=BTN, darkcolor=BTN)
    st.map("Vertical.TScrollbar", background=[("active", BTN_ACTIVE), ("pressed", SELECT)])
    st.configure("TProgressbar", troughcolor=WIDGET, background=ACCENT, bordercolor=BORDER,
                 lightcolor=ACCENT, darkcolor=ACCENT)
    st.configure("Treeview", background=WIDGET, foreground=FG, fieldbackground=WIDGET,
                 bordercolor=BORDER, rowheight=24)
    st.map("Treeview", background=[("selected", SELECT)], foreground=[("selected", FG)])
    st.configure("Treeview.Heading", background=TAB, foreground=FG, relief="flat",
                 padding=(6, 5))
    st.map("Treeview.Heading", background=[("active", BTN_ACTIVE)])
    st.configure("TLabelframe.Label", background=PANEL, foreground=LINK)

    # ---- tk widgets (Text, Listbox, Menu, Canvas, Toplevel)
    root.configure(bg=BG)
    root.option_add("*Background", BG)
    root.option_add("*Foreground", FG)
    root.option_add("*Toplevel.background", BG)
    root.option_add("*Menu.background", BG)
    root.option_add("*Menu.foreground", FG)
    root.option_add("*Menu.activeBackground", SELECT)
    root.option_add("*Menu.activeForeground", FG)
    root.option_add("*Text.background", WIDGET)
    root.option_add("*Text.foreground", FG)
    root.option_add("*Text.insertBackground", FG)
    root.option_add("*Entry.background", WIDGET)
    root.option_add("*Entry.foreground", FG)
    root.option_add("*Listbox.background", WIDGET)
    root.option_add("*Listbox.foreground", FG)
    root.option_add("*Listbox.selectBackground", SELECT)
    root.option_add("*Listbox.selectForeground", FG)
    root.option_add("*Canvas.background", CANVAS)
    root.option_add("*Label.foreground", FG)
    # αναδυόμενη λίστα του Combobox
    root.option_add("*TCombobox*Listbox.background", WIDGET)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", SELECT)
    root.option_add("*TCombobox*Listbox.selectForeground", FG)


def menu(parent, **kw):
    """tk.Menu με σκούρα χρώματα (σε Windows ίσως αγνοηθούν — native rendering)."""
    return tk.Menu(parent, tearoff=0, bg=BG, fg=FG, activebackground=SELECT,
                   activeforeground=FG, **kw)
