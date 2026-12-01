"""Γρήγορο end-to-end test του backend. Τρέξιμο: python tests/test_backend.py"""
import os
import sys
import time
import tempfile
import numpy as np
import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.settings import JobSettings, apply_mode_defaults, MODES
from core.pipeline import build_print, export_result, composite_preview
from core.image_io import save_rgba
from core.halftone import apply_halftone, compensate_dot_gain
from core.masks import apply_choke
from relief.preview import render_3d, render_levels, render_shaded, render_section
from relief.calibration import fit_um_per_pass
from rip_export.gang import build_gang, pack
from jobflow.cost import estimate
from ai.advisor import analyze_image, rule_suggest, validate
from ai.client import extract_json

OUT = os.path.join(tempfile.gettempdir(), "dtf_test")
os.makedirs(OUT, exist_ok=True)


def make_art(path, w=600, h=400):
    img = np.zeros((h, w, 4), np.uint8)
    cv2.circle(img, (200, 200), 150, (230, 40, 40, 255), -1)
    cv2.rectangle(img, (330, 80), (560, 320), (40, 90, 220, 255), -1)
    cv2.putText(img, "DTF", (360, 230), cv2.FONT_HERSHEY_SIMPLEX, 3, (255, 255, 255, 255), 8)
    cv2.circle(img, (200, 200), 60, (250, 220, 30, 255), -1)
    # ημιδιάφανη σκιά
    sh = np.zeros((h, w), np.uint8)
    cv2.ellipse(sh, (300, 370), (220, 20), 0, 0, 360, 120, -1)
    sh = cv2.GaussianBlur(sh, (0, 0), 8)
    m = img[..., 3] == 0
    img[m, 3] = sh[m]
    from PIL import Image
    Image.fromarray(img, "RGBA").save(path)
    return path


def check(cond, msg):
    print(("  OK   " if cond else "  FAIL ") + msg)
    if not cond:
        check.fails += 1


check.fails = 0


def main():
    art = make_art(os.path.join(OUT, "art.png"))

    print("halftone / masks")
    c = compensate_dot_gain(np.array([0.5], np.float32), 0.12)
    check(abs(c[0] + 4 * 0.12 * c[0] * (1 - c[0]) - 0.5) < 1e-4, f"dot gain inverse ({c[0]:.3f})")
    ramp = np.tile(np.linspace(0, 1, 512, dtype=np.float32), (128, 1))
    for mode in ("am", "fm", "bayer"):
        t = time.time()
        d = apply_halftone(ramp, mode, dpi=720)
        cov = d[:, 240:272].mean()
        check(abs(cov - 0.5) < 0.08, f"{mode}: κάλυψη 50% -> {cov:.2f} ({time.time() - t:.2f}s)")
    sq = np.zeros((200, 200), bool)
    sq[50:150, 50:150] = True
    ch = apply_choke(sq, 0.5, 254)  # 5px
    check(ch.sum() == 90 * 90 or abs(ch.sum() - 8100) < 400, f"choke 5px: {ch.sum()} (~8100)")

    for mode in MODES:
        if mode == "gang":
            continue
        print(f"mode {mode}")
        s = apply_mode_defaults(JobSettings(), mode)
        s.dpi = 300
        s.width_cm = 6
        s.relief_height_mm = 0.3
        s.calib_steps = 5
        t = time.time()
        r = build_print(art, s)
        check(len(r.separations) > 0, f"{len(r.separations)} στρώματα: {r.sequence_text()} ({time.time() - t:.1f}s)")
        shapes = {x.rgba.shape[:2] if x.rgba is not None else x.mask.shape for x in r.separations if x.kind != 'cut'}
        check(len(shapes) == 1, f"ίδιο μέγεθος στρωμάτων {shapes}")
        for wmsg in r.warnings:
            print("       ! " + wmsg)
        files = export_result(r, os.path.join(OUT, f"{mode}.pdf"), pngs=True)
        check(all(os.path.exists(f) for f in files), f"export {len(files)} αρχεία")
        from pypdf import PdfReader
        rd = PdfReader(files[0])
        check(len(rd.pages) >= 1, f"PDF ανοίγει με pypdf, σελίδες: {len(rd.pages)}")
        cs = str(rd.pages[0]["/Resources"].get("/ColorSpace", {}))
        prev = composite_preview(r, 500)
        cv2.imwrite(os.path.join(OUT, f"{mode}_preview.png"), prev[..., ::-1])
        if r.relief is not None:
            hm = r.relief.levels.astype(np.float32) * r.relief.um_per_pass / 1000
            img3 = render_3d(r.art_rgba, r.art_mask, hm, r.dpi, max_side=400)
            cv2.imwrite(os.path.join(OUT, f"{mode}_3d.png"), img3[..., ::-1])
            render_levels(r.relief.levels, r.art_mask, r.relief.n_passes, 400)
            render_shaded(r.art_rgba, r.art_mask, hm, r.dpi, max_side=400)
            render_section(hm, 0.5, r.dpi)
            check(r.relief.stats["max_height_mm"] > 0, f"ανάγλυφο max {r.relief.stats['max_height_mm']:.2f}mm, "
                                                        f"{r.relief.n_passes} περάσματα")
            ps = r.relief.passes
            check(all((ps[i] <= ps[i - 1]).all() for i in range(1, len(ps))), "ένθεση περασμάτων (k ⊂ k-1)")
        c = estimate(r)
        check(c.price > 0, f"κόστος {c.total_cost:.2f}€ / τιμή {c.price:.2f}€")

    print("αφαίρεση φόντου")
    from core.bg_removal import remove_background
    # λογότυπο: λευκό φόντο + μαύρες λωρίδες άκρων + μαύρα γράμματα
    im = np.ones((400, 900, 4), np.float32)
    im[:40, :, :3] = 0
    im[-40:, :, :3] = 0
    cv2.rectangle(im, (250, 150), (650, 250), (0, 0, 0, 1), -1)
    out = remove_background(im, "auto", 0.12, None, 0.0, 300)
    a = out[..., 3]
    check(float(a[100, 50]) == 0.0, "auto: λευκό φόντο αφαιρέθηκε")
    check(float(a[10, 450]) == 0.0, "auto: μαύρες λωρίδες άκρων αφαιρέθηκαν")
    check(float(a[200, 450]) == 1.0, "auto: μαύρα γράμματα έμειναν")
    # φωτογραφία με γαλάζιο gradient φόντο: auto δεν τσακίζει τον στόχο
    im2 = np.ones((300, 400, 4), np.float32)
    im2[..., 0] *= 0.4
    im2[..., 1] *= 0.7
    im2[..., 2] *= 0.95
    cv2.circle(im2, (200, 150), 60, (1, 0, 0, 1), -1)
    out2 = remove_background(im2, "auto", 0.12, None, 0.0, 300)
    check(float(out2[10, 10, 3]) == 0.0 and float(out2[150, 200, 3]) == 1.0,
          "auto: gradient φόντο εκκαθάριση, στόχος κρατήθηκε")

    print("PDF δομή / διαχωρισμός μηχανών")
    from pypdf import PdfReader
    # DTF: κανένα varnish spot, χωρίς Lab alternate RDG_GLOSS
    rd = PdfReader(os.path.join(OUT, "dtf.pdf"))
    res0 = rd.pages[0]["/Resources"]
    seps = [v.get_object()[1] for v in res0.get("/ColorSpace", {}).values()
            if isinstance(v.get_object(), list) and v.get_object()[0] == "/Separation"]
    check("RDG_GLOSS" not in seps, f"DTF PDF χωρίς RDG_GLOSS (separations: {seps})")
    # UV: RDG_GLOSS με Lab alternate, overprint, OCGs
    rd = PdfReader(os.path.join(OUT, "sticker.pdf"))
    root = rd.trailer["/Root"]
    ocgs = [o.get_object().get("/Name") for o in root.get("/OCProperties", {}).get("/OCGs", [])]
    check(any("Varnish" in str(o) for o in ocgs), f"UV PDF OCGs: {ocgs}")
    ok_lab = ok_op = ok_icc = False
    for pg in rd.pages:
        r = pg["/Resources"]
        for v in r.get("/ColorSpace", {}).values():
            o = v.get_object()
            if isinstance(o, list) and o[0] == "/Separation" and o[1] == "/RDG_GLOSS":
                ok_lab = isinstance(o[2], list) and o[2][0] == "/Lab"
        # το CMYK είναι εικόνα: ICCBased στο ColorSpace του XObject
        for v in r.get("/XObject", {}).values():
            o = v.get_object()
            cs = o.get("/ColorSpace")
            if isinstance(cs, list) and cs[0] == "/ICCBased":
                ok_icc = True
            elif hasattr(cs, "get_object") and isinstance(cs.get_object(), list) and cs.get_object()[0] == "/ICCBased":
                ok_icc = True
        for v in r.get("/ExtGState", {}).values():
            o = v.get_object()
            if o.get("/OP") and o.get("/op") and o.get("/OPM") == 1:
                ok_op = True
    check(ok_lab, "UV PDF: RDG_GLOSS με Lab alternate")
    from rip_export.pdf import _profile_path
    if _profile_path():
        check(ok_icc, "UV PDF: CMYK με ICCBased προφίλ")
    else:
        print("  --   UV PDF: χωρίς profiles/ISOcoated_v2_eci.icc → DeviceCMYK (δες profiles/README.md)")
    check(ok_op, "UV PDF: overprint /OP /op true /OPM 1")
    # UV halftone: binary alpha
    s = apply_mode_defaults(JobSettings(), "sticker")
    s.dpi, s.halftone_alpha = 300, True
    rh = build_print(art, s)
    a = next(x.rgba[..., 3] for x in rh.separations if x.kind == "rgb")
    check(set(np.unique(a).tolist()) <= {0.0, 1.0}, f"UV halftone: binary alpha ({len(np.unique(a))} τιμές)")
    # αλλαγή mode σβήνει τιμές βερνικιού
    s2 = apply_mode_defaults(JobSettings(), "sticker")
    check(s2.varnish_enabled, "sticker: varnish_enabled=True")
    apply_mode_defaults(s2, "dtf")
    check(not s2.varnish_enabled, "dtf: varnish_enabled=False μετά την αλλαγή mode")

    print("gang")
    pl, H = pack([(100, 50, 3), (60, 60, 2)], 300, 5, 5)
    ov = any(not (a.x + a.w <= b.x or b.x + b.w <= a.x or a.y + a.h <= b.y or b.y + b.h <= a.y)
             for i, a in enumerate(pl) for b in pl[i + 1:])
    check(not ov and len(pl) == 5, f"pack χωρίς επικάλυψη, ύψος {H}")
    s = apply_mode_defaults(JobSettings(), "gang")
    s.dpi = 150
    s.width_cm = 8
    s.roll_width_cm = 30
    g = build_gang([art, art], [3, 2], s)
    check(g.stats["count"] == 5, f"gang {g.stats['count']} τεμ., {g.stats['length_cm']}cm, απόδοση {g.stats['efficiency']}%")
    export_result(g, os.path.join(OUT, "gang.pdf"))

    print("calibration / ai")
    um, r2, bad = fit_um_per_pass([(1, 0.03), (2, 0.061), (3, 0.09), (4, 0.5), (5, 0.15)])
    check(abs(um - 30) < 2 and 4 in bad, f"fit {um:.1f}µm/πέρασμα, ύποπτα {bad}")
    from core.image_io import load_image
    info = analyze_image(load_image(art))
    ch, why = rule_suggest(info, apply_mode_defaults(JobSettings(), "sticker_relief"))
    check(isinstance(ch, dict), f"κανόνες: {ch}")
    v = validate({"white_choke_mm": 9, "relief_source": "xx", "ht_mode": "fm", "bogus": 1})
    check(v == {"white_choke_mm": 1.0, "ht_mode": "fm"}, f"validate {v}")
    check(extract_json('bla ```json\n{"a": {"b": 1}}\n```') == {"a": {"b": 1}}, "extract_json")

    print("audit regressions")
    # AM: ζητούμενη κάλυψη = πραγματική, για κάθε σχήμα
    for shp in ("round", "square", "line", "ellipse"):
        errs = [abs(float(apply_halftone(np.full((300, 300), c, np.float32), "am", 45, 22.5, shp, 720).mean()) - c)
                for c in (0.1, 0.25, 0.5, 0.75, 0.9)]
        check(max(errs) < 0.02, f"AM {shp}: max σφάλμα κάλυψης {max(errs):.3f}")
    # vector paths: εμβαδόν = μάσκα (χωρίς συρρίκνωση 0.25px)
    from rip_export.pdf import mask_paths
    mk = np.random.default_rng(1).random((40, 50)) > 0.7
    ops, _ = mask_paths(mk, 1.0, 40.0)
    area, cur = 0.0, []
    for ln in ops.splitlines():
        t = ln.split()
        if t[-1] in ("m", "l"):
            cur.append((float(t[0]), float(t[1])))
        elif t[-1] == "h":
            p = np.array(cur)
            area += 0.5 * (np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(p[:, 1], np.roll(p[:, 0], -1)))
            cur = []
    check(abs(abs(area) - mk.sum()) < 0.5, f"paths εμβαδόν {abs(area):.1f} = μάσκα {mk.sum()}")
    # DTF: λευκό κάτω από (σχεδόν) όλες τις κουκκίδες χρώματος
    g = np.zeros((300, 300, 4), np.float32); g[..., 0] = 0.8
    yy, xx = np.mgrid[0:300, 0:300]
    g[..., 3] = np.clip(1 - np.hypot(yy - 150, xx - 150) / 140, 0, 1)
    sd = apply_mode_defaults(JobSettings(), "dtf"); sd.width_cm = 0; sd.height_cm = 0
    rd = build_print(g, sd)
    ink = next(x for x in rd.separations if x.kind == "rgb").rgba[..., 3] > 0.5
    wm = next(x for x in rd.separations if x.name == "White").mask
    miss = float((ink & ~wm).sum()) / max(1, ink.sum())
    check(miss < 0.02, f"DTF: χρώμα χωρίς λευκό {miss * 100:.1f}%")
    # UV PDF: η εικόνα CMYK με overprint (δεν σβήνει το White), CutContour πάχος 0
    import re
    from pypdf import PdfReader
    su = apply_mode_defaults(JobSettings(), "sticker"); su.dpi = 150; su.width_cm = 5; su.height_cm = 5
    im = np.zeros((200, 200, 4), np.float32); im[50:150, 50:150] = (0.1, 0.4, 0.8, 1)
    fu = export_result(build_print(im, su), os.path.join(OUT, "ov.pdf"), pngs=False)[0]
    pgc = PdfReader(fu).pages[0].get_contents().get_data().decode("latin-1")
    check(re.findall(r"/(GS\w+) gs\s+[\d.]+ 0 0 [\d.]+ 0 0 cm", pgc) == ["GSop"], "UV PDF: CMYK εικόνα με overprint")
    check(" 0 w" in "\n" + pgc or "\n0 w" in pgc, "CutContour: stroke πάχους 0")
    # layout επανέρχεται σε single μετά το calib
    sl = apply_mode_defaults(apply_mode_defaults(JobSettings(), "calib"), "sticker")
    check(sl.layout == "single", f"layout μετά από calib -> sticker: {sl.layout}")

    print("retro / μοτίβα")
    for shp in ("cross", "dash", "wave", "crosswave", "dashwave", "circles"):
        errs = [abs(float(apply_halftone(np.full((300, 300), c, np.float32), "am", 30, 15, shp, 720).mean()) - c)
                for c in (0.1, 0.5, 0.9)]
        check(max(errs) < 0.03, f"μοτίβο {shp}: max σφάλμα κάλυψης {max(errs):.3f}")
    errs = [abs(float(apply_halftone(np.full((300, 300), c, np.float32), "am", 45, 22.5, "round", 720,
                                     roughness=60).mean()) - c) for c in (0.2, 0.5, 0.8)]
    check(max(errs) < 0.03, f"τραχύτητα: τόνος διατηρείται ({max(errs):.3f})")
    from core.retro import build_lut, lut_lookup, hex_rgb, stack
    inks = [hex_rgb("#1d2a4a"), hex_rgb("#d8452b")]
    paper = hex_rgb("#f3ead8")
    lut = build_lut(paper, inks, 0.6, False)
    px = np.array([[[0.85, 0.27, 0.17], [0.95, 0.92, 0.85]]], np.float32)
    cv = lut_lookup(px, lut)
    check(cv[0, 0, 1] > 0.7 and cv[0, 0, 0] < 0.3, f"LUT: κόκκινο -> μελάνι 2 ({cv[0, 0]})")
    check(cv[0, 1].max() < 0.2, f"LUT: χαρτί -> χωρίς μελάνι ({cv[0, 1]})")
    sr = apply_mode_defaults(JobSettings(), "sticker"); sr.width_cm = 0; sr.height_cm = 0
    sr.retro_enabled = True; sr.retro_inks = 3; sr.retro_dust = 40; sr.retro_drift_mm = 0.3
    sr.vtex_enabled = True; sr.vtex_pattern = "wave"; sr.vtex_passes = 2; sr.border_style = "none"
    rr = build_print(art, sr)
    names = [x.name for x in rr.separations]
    check(sum("texture" in n for n in names) == 2 and "retro_coverage_pct" in rr.stats,
          f"retro sticker: {names}")
    cm = next(x for x in rr.separations if x.kind == "rgb").rgba
    wmk = next(x for x in rr.separations if x.name == "White").mask
    inkm = cm[..., 3] > 0.5
    check(float((wmk & ~inkm).sum()) / max(1, wmk.sum()) < 0.01, "retro: λευκό μόνο κάτω από μελάνι")
    export_result(rr, os.path.join(OUT, "retro.pdf"), pngs=False)
    sdr = apply_mode_defaults(JobSettings(), "dtf"); sdr.width_cm = 0; sdr.height_cm = 0
    sdr.retro_enabled = True; sdr.retro_pattern = "cross"
    rd2 = build_print(art, sdr)
    check(rd2.separations[0].rgba[..., 3].mean() > 0.01, "retro DTF")

    print("halftone εικόνας (CMYK / FM / mono)")
    from core.screen import screen_image
    st = JobSettings(); st.dpi = 300; st.dot_gain = 0; st.hti_min_dot = 0
    for md in ("cmyk", "fm", "mono"):
        st.hti_mode = md
        errs = []
        for g in (0.25, 0.5, 0.75):
            r_ = screen_image(np.full((240, 240, 3), g, np.float32), np.ones((240, 240), np.float32), st)
            check(set(np.unique(r_.cmyk).tolist()) <= {0, 255}, f"{md}: μόνο 0/100% ({g})")
            if md == "mono":
                errs.append(abs(float(r_.rgb.mean()) - g))
            else:
                from core.screen import _to_cmyk
                want = _to_cmyk(np.full((1, 1, 3), g, np.float32))[0, 0]
                errs.append(float(np.abs(r_.cmyk.mean((0, 1)) / 255 - want).max()))
        check(max(errs) < 0.03, f"{md}: κάλυψη πλακών = ζητούμενη ({max(errs):.3f})")
    for md in ("sticker", "dtf"):
        sh = apply_mode_defaults(JobSettings(), md); sh.width_cm = 0; sh.height_cm = 0
        sh.hti_mode = "cmyk"; sh.hti_lpi = 25
        rh2 = build_print(art, sh)
        cs = next(x for x in rh2.separations if x.kind == "rgb")
        check(cs.cmyk is not None and cs.cmyk.shape[:2] == cs.rgba.shape[:2], f"{md}: pre-screened CMYK")
        if md == "dtf":
            wm2 = next(x for x in rh2.separations if x.name == "White").mask
            check(not (wm2 & ~(cs.rgba[..., 3] > 0.5)).any(), "dtf: λευκό μόνο κάτω από κουκκίδες")
        f2 = export_result(rh2, os.path.join(OUT, f"hti_{md}.pdf"), pngs=False)
        check(b"/DeviceCMYK" in open(f2[0], "rb").read(), f"{md}: PDF DeviceCMYK")

    print(f"\nΑποτελέσματα στο {OUT}")
    print("ΑΠΟΤΥΧΙΕΣ:", check.fails)
    return check.fails


if __name__ == "__main__":
    sys.exit(main())
