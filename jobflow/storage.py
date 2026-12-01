"""storage.py - Αποθήκευση ρυθμίσεων/δεδομένων εφαρμογής."""
import json
import os


def app_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "DTF_Studio_Pro")
    os.makedirs(d, exist_ok=True)
    return d


def load_json(name: str, default):
    p = os.path.join(app_dir(), name)
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except Exception:
        # χαλασμένο αρχείο: κράτα αντίγραφο, ξεκίνα από την αρχή
        try:
            os.replace(p, p + ".bad")
        except OSError:
            pass
        return default


def save_json(name: str, data) -> None:
    p = os.path.join(app_dir(), name)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, p)
