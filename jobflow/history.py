"""history.py - Ιστορικό εργασιών (τελευταίες 200)."""
import csv
import time
from typing import List, Dict

from jobflow.storage import load_json, save_json

FILE = "history.json"
MAX = 200


def load() -> List[Dict]:
    return load_json(FILE, [])


def add(entry: Dict) -> None:
    h = load()
    entry = dict(entry)
    entry.setdefault("time", time.strftime("%Y-%m-%d %H:%M"))
    h.insert(0, entry)
    save_json(FILE, h[:MAX])


def clear() -> None:
    save_json(FILE, [])


def search(text: str) -> List[Dict]:
    t = (text or "").lower()
    return [e for e in load() if not t or t in " ".join(str(v) for v in e.values()).lower()]


def export_csv(path: str) -> str:
    rows = load()
    keys = ["time", "mode", "input", "output", "size_mm", "passes", "cost", "price", "status"]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, keys, extrasaction="ignore", delimiter=";")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return path
