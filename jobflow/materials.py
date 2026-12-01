"""
materials.py - Materials: each material = settings overrides + substrate cost.
The user can add/change materials (stored in materials.json).
"""
from dataclasses import dataclass, field, asdict
from typing import Dict, List

from jobflow.storage import load_json, save_json


@dataclass
class Material:
    name: str
    machine: str = "uv"                  # uv / dtf
    overrides: Dict = field(default_factory=dict)
    cost_per_m2: float = 0.0             # € substrate/film per m²
    note: str = ""


DEFAULT_MATERIALS: List[Material] = [
    Material("UV DTF A+B film", "uv",
             {"white_choke_mm": 0.18, "white_passes": 2, "varnish_tint": 70.0, "mirror": False},
             18.0, "Self-adhesive UV DTF. Glue on A-film, transfer with B-film."),
    Material("Clear acrylic", "uv",
             {"white_choke_mm": 0.25, "white_passes": 2, "varnish_tint": 70.0},
             0.0, "Double-sided or back printing. Primer if it does not stick."),
    Material("Glass", "uv",
             {"white_choke_mm": 0.25, "white_passes": 3, "varnish_tint": 60.0},
             0.0, "Primer required."),
    Material("Wood / MDF", "uv",
             {"white_choke_mm": 0.10, "white_passes": 1, "varnish_tint": 80.0},
             0.0, "White only on dark wood."),
    Material("Leather / PU", "uv",
             {"white_choke_mm": 0.12, "white_passes": 1, "varnish_tint": 60.0},
             0.0, "Soft ink if available."),
    Material("Metal (aluminium)", "uv",
             {"white_choke_mm": 0.15, "white_passes": 2, "varnish_tint": 70.0},
             0.0, "Primer, clean with isopropyl alcohol."),
    Material("DTF PET film (cotton)", "dtf",
             {"white_choke_mm": 0.15, "white_passes": 1, "mirror": True, "knockout_black": False},
             6.0, "60cm roll, TPU powder."),
    Material("DTF on dark fabric", "dtf",
             {"white_choke_mm": 0.15, "white_passes": 1, "mirror": True, "knockout_black": True,
              "knockout_level": 0.10},
             6.0, "Black knockout for softer hand feel."),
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
