"""
materials.py - Υλικά: κάθε υλικό = αλλαγές ρυθμίσεων + κόστος υποστρώματος.
Ο χρήστης μπορεί να προσθέσει/αλλάξει υλικά (αποθηκεύονται στο materials.json).
"""
from dataclasses import dataclass, field, asdict
from typing import Dict, List

from jobflow.storage import load_json, save_json


@dataclass
class Material:
    name: str
    machine: str = "uv"                  # uv / dtf
    overrides: Dict = field(default_factory=dict)
    cost_per_m2: float = 0.0             # € υποστρώματος/φιλμ ανά m²
    note: str = ""


DEFAULT_MATERIALS: List[Material] = [
    Material("UV DTF A+B film", "uv",
             {"white_choke_mm": 0.18, "white_passes": 2, "varnish_tint": 70.0, "mirror": False},
             18.0, "Αυτοκόλλητα UV DTF. Κόλλα στο A-film, μεταφορά με B-film."),
    Material("Ακρυλικό διάφανο", "uv",
             {"white_choke_mm": 0.25, "white_passes": 2, "varnish_tint": 70.0},
             0.0, "Διπλή όψη ή πίσω εκτύπωση. Primer αν δεν πιάνει."),
    Material("Γυαλί", "uv",
             {"white_choke_mm": 0.25, "white_passes": 3, "varnish_tint": 60.0},
             0.0, "Primer απαραίτητο."),
    Material("Ξύλο / MDF", "uv",
             {"white_choke_mm": 0.10, "white_passes": 1, "varnish_tint": 80.0},
             0.0, "Λευκό μόνο σε σκούρο ξύλο."),
    Material("Δέρμα / PU", "uv",
             {"white_choke_mm": 0.12, "white_passes": 1, "varnish_tint": 60.0},
             0.0, "Μαλακό μελάνι αν υπάρχει."),
    Material("Μέταλλο (αλουμίνιο)", "uv",
             {"white_choke_mm": 0.15, "white_passes": 2, "varnish_tint": 70.0},
             0.0, "Primer, καθάρισμα με ισοπροπανόλη."),
    Material("DTF PET film (βαμβάκι)", "dtf",
             {"white_choke_mm": 0.15, "white_passes": 1, "mirror": True, "knockout_black": False},
             6.0, "Ρολό 60cm, σκόνη TPU."),
    Material("DTF σε σκούρο ύφασμα", "dtf",
             {"white_choke_mm": 0.15, "white_passes": 1, "mirror": True, "knockout_black": True,
              "knockout_level": 0.10},
             6.0, "Knockout μαύρου για μαλακό τελείωμα."),
]


class MaterialLibrary:
    FILE = "materials.json"

    def __init__(self):
        data = load_json(self.FILE, None)
        if data:
            self.items = [Material(**d) for d in data]
        else:
            self.items = [Material(**asdict(m)) for m in DEFAULT_MATERIALS]

    def names(self, machine: str = None) -> List[str]:
        return [m.name for m in self.items if machine is None or m.machine == machine]

    def get(self, name: str):
        return next((m for m in self.items if m.name == name), None)

    def upsert(self, m: Material):
        self.items = [x for x in self.items if x.name != m.name] + [m]
        self.save()

    def remove(self, name: str):
        self.items = [x for x in self.items if x.name != name]
        self.save()

    def reset(self):
        self.items = [Material(**asdict(m)) for m in DEFAULT_MATERIALS]
        self.save()

    def save(self):
        save_json(self.FILE, [asdict(m) for m in self.items])

    @staticmethod
    def apply(m: Material, settings):
        for k, v in m.overrides.items():
            if hasattr(settings, k):
                setattr(settings, k, v)
        return settings
