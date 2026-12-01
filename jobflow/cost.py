"""
cost.py - Κοστολόγηση από την ΠΡΑΓΜΑΤΙΚΗ κάλυψη κάθε στρώματος.

Μελάνι (ml) = εμβαδόν κάλυψης (m²) * ml/m² ανά 100% πέρασμα * περάσματα.
Τυπικές τιμές UV (720dpi, 100%): CMYK ~ 8-12 ml/m² (μέσος όρος), λευκό ~ 10-14,
βερνίκι ~ 10-15 ml/m² ανά πέρασμα. Ρυθμίζονται από τον χρήστη (cost.json).
"""
from dataclasses import dataclass, asdict, field, fields
from typing import Dict

from jobflow.storage import load_json, save_json


@dataclass
class CostRates:
    cmyk_ml_m2: float = 10.0
    white_ml_m2: float = 12.0
    varnish_ml_m2: float = 12.0
    cmyk_eur_l: float = 90.0
    white_eur_l: float = 110.0
    varnish_eur_l: float = 100.0
    substrate_eur_m2: float = 18.0
    machine_eur_h: float = 6.0
    labour_eur_h: float = 12.0
    print_speed_m2_h: float = 1.2      # ανά πέρασμα (ταχύτητα σε 720dpi)
    markup_pct: float = 60.0
    min_price: float = 2.0

    @classmethod
    def load(cls):
        d = load_json("cost.json", {})
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})

    def save(self):
        save_json("cost.json", asdict(self))


@dataclass
class CostBreakdown:
    ink_ml: Dict[str, float] = field(default_factory=dict)
    ink_eur: float = 0.0
    substrate_eur: float = 0.0
    machine_eur: float = 0.0
    labour_eur: float = 0.0
    total_cost: float = 0.0
    price: float = 0.0
    print_time_min: float = 0.0
    area_m2: float = 0.0

    def lines(self):
        out = [f"Επιφάνεια: {self.area_m2 * 1e4:.1f} cm²",
               f"Χρόνος εκτύπωσης: ~{self.print_time_min:.1f} λεπτά"]
        for k, v in self.ink_ml.items():
            out.append(f"Μελάνι {k}: {v:.2f} ml")
        out += [f"Μελάνια: {self.ink_eur:.2f} €", f"Υλικό: {self.substrate_eur:.2f} €",
                f"Μηχανή: {self.machine_eur:.2f} €", f"Εργασία: {self.labour_eur:.2f} €",
                f"Κόστος: {self.total_cost:.2f} €", f"Τιμή πώλησης: {self.price:.2f} €"]
        return out


def estimate(result, rates: CostRates = None, copies: int = 1, labour_min: float = 3.0) -> CostBreakdown:
    r = rates or CostRates.load()
    s = result.settings
    dpi = result.dpi
    area = result.width_px * result.height_px * (0.0254 / dpi) ** 2  # m²
    ml = {"CMYK": 0.0, "White": 0.0, "Varnish": 0.0}
    passes_total = 0
    for sp in result.separations:
        if sp.kind == "cut":
            continue
        cov_m2 = sp.coverage_mm2(dpi) / 1e6
        if sp.kind == "rgb":
            # CMYK: μέση πυκνότητα ~ (1 - φωτεινότητα) * 1.6 (TAC), καλυμμένα pixels
            a = sp.rgba
            al = a[..., 3]
            if al.sum() > 0:
                dens = float(((1 - a[..., :3].mean(-1)) * al).sum() / al.sum())
            else:
                dens = 0
            ml["CMYK"] += cov_m2 * r.cmyk_ml_m2 * (0.4 + 1.2 * dens)
            passes_total += 1
        elif sp.spot == s.spot_white:
            n = max(1, s.white_passes)
            ml["White"] += cov_m2 * r.white_ml_m2 * n
            passes_total += n
        else:
            ml["Varnish"] += cov_m2 * r.varnish_ml_m2
            passes_total += 1
    ml = {k: v * copies for k, v in ml.items() if v > 0}
    ink = (ml.get("CMYK", 0) * r.cmyk_eur_l + ml.get("White", 0) * r.white_eur_l +
           ml.get("Varnish", 0) * r.varnish_eur_l) / 1000.0
    sub = area * copies * r.substrate_eur_m2
    t_h = area * copies * passes_total / max(0.05, r.print_speed_m2_h)
    mach = t_h * r.machine_eur_h
    lab = labour_min / 60.0 * r.labour_eur_h
    total = ink + sub + mach + lab
    price = max(r.min_price, total * (1 + r.markup_pct / 100.0))
    return CostBreakdown({k: round(v, 3) for k, v in ml.items()}, round(ink, 3), round(sub, 3),
                         round(mach, 3), round(lab, 3), round(total, 2), round(price, 2),
                         round(t_h * 60, 1), area * copies)
