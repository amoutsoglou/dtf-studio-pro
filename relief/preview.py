"""
preview.py - Προεπισκόπηση ανάγλυφου.

- render_3d    : κεκλιμένη 3D όψη (painter's algorithm, z-buffer ανά στήλη),
                 φωτισμός Blinn-Phong, γυαλιστερό βερνίκι, ρυθμιζόμενη γωνία/φως/υπερβολή.
- render_shaded: κάτοψη με φωτισμό (σαν φωτογραφία του τελικού)
- render_levels: χρωματικός χάρτης περασμάτων + ισοϋψείς
- render_section: τομή (προφίλ ύψους) σε μια γραμμή, σε mm
Όλα επιστρέφουν RGB uint8.
"""
import numpy as np
import cv2


def _fit(arr, max_side):
    h, w = arr.shape[:2]
    s = min(1.0, max_side / max(h, w))
    if s >= 1.0:
        return arr, 1.0
    nw, nh = max(1, int(w * s)), max(1, int(h * s))
    interp = cv2.INTER_AREA
    if arr.dtype == bool:
        return cv2.resize(arr.astype(np.uint8), (nw, nh), interpolation=cv2.INTER_NEAREST) > 0, s
    return cv2.resize(arr, (nw, nh), interpolation=interp), s


def _normals(z_px: np.ndarray):
    gx = cv2.Sobel(z_px, cv2.CV_32F, 1, 0, ksize=3) / 8.0
    gy = cv2.Sobel(z_px, cv2.CV_32F, 0, 1, ksize=3) / 8.0
    n = np.dstack([-gx, -gy, np.ones_like(z_px)])
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    return n


def _shade(rgb, mask, z_px, light_az=135.0, light_el=40.0, gloss=0.6, film=(0.93, 0.93, 0.95)):
    n = _normals(z_px)
    az, el = np.deg2rad(light_az), np.deg2rad(light_el)
    L = np.array([np.cos(el) * np.cos(az), -np.cos(el) * np.sin(az), np.sin(el)], np.float32)
    V = np.array([0, 0.35, 1.0], np.float32)
    V /= np.linalg.norm(V)
    H = (L + V) / np.linalg.norm(L + V)
    ndl = np.clip((n * L).sum(2), 0, 1)
    ndh = np.clip((n * H).sum(2), 0, 1)
    spec = gloss * np.power(ndh, 60) * (z_px > 0.05)
    base = np.where(mask[..., None], rgb, np.array(film, np.float32))
    col = base * (0.35 + 0.75 * ndl[..., None]) + spec[..., None]
    # ambient occlusion: κοιλότητες πιο σκούρες
    ao = z_px - cv2.GaussianBlur(z_px, (0, 0), 4)
    col *= np.clip(1 + ao[..., None] * 0.04, 0.75, 1.1)
    return np.clip(col, 0, 1)


def render_shaded(rgba, mask, height_mm, dpi, exaggeration=3.0, max_side=900,
                  light_az=135.0, light_el=40.0):
    rgb, s = _fit(rgba[..., :3].astype(np.float32), max_side)
    m, _ = _fit(mask, max_side)
    hz, _ = _fit(height_mm.astype(np.float32), max_side)
    px_mm = dpi * s / 25.4
    z = hz * px_mm * exaggeration
    return (_shade(rgb, m, z, light_az, light_el) * 255).astype(np.uint8)


def render_3d(rgba, mask, height_mm, dpi, tilt_deg=55.0, exaggeration=4.0,
              max_side=800, light_az=135.0, light_el=40.0, bg=(38, 40, 46)):
    """
    Κεκλιμένη όψη. tilt 0 = κάτοψη, 70 = πολύ πλάγια.
    Το exaggeration μεγεθύνει το ύψος (0.5mm σε 10cm δεν φαίνεται αλλιώς).
    """
    rgb, s = _fit(rgba[..., :3].astype(np.float32), max_side)
    m, _ = _fit(mask, max_side)
    hz, _ = _fit(height_mm.astype(np.float32), max_side)
    h, w = m.shape
    px_mm = dpi * s / 25.4
    z = hz * px_mm * exaggeration
    col = _shade(rgb, m, z, light_az, light_el)

    t = np.deg2rad(np.clip(tilt_deg, 0, 80))
    cy, sy = np.cos(t), np.sin(t)
    ytop = (np.arange(h)[:, None] * cy - z * sy)  # προβολή επιφάνειας
    off = int(np.ceil(max(0.0, -ytop.min()))) + 4
    out_h = int(np.ceil(h * cy)) + off + 6
    out = np.empty((out_h, w, 3), np.float32)
    out[:] = np.array(bg, np.float32) / 255.0
    # πλαϊνό τοίχωμα: σκουρότερη εκδοχή του χρώματος
    wall = col * 0.55
    xs = np.arange(w)
    prev_top = np.full(w, np.inf)
    # από πίσω (y=0) προς τα μπρος, κάθε γραμμή καλύπτει τις προηγούμενες
    for y in range(h):
        top = np.floor(ytop[y] + off).astype(np.int32)
        base = int(np.floor(y * cy + off))
        top = np.clip(top, 0, out_h - 1)
        # τοίχωμα από την κορυφή αυτής της γραμμής ως τη βάση (μόνο όπου υπάρχει ύψος)
        span = np.clip(base - top, 0, None)
        if y < h - 1:
            nxt = np.floor(ytop[y + 1] + off).astype(np.int32)
            span = np.minimum(span, np.clip(nxt - top, 0, None))
        mx = int(span.max()) if span.size else 0
        if mx > 0:
            d = np.arange(1, mx + 1)
            sel = d[None, :] <= span[:, None]
            ii = (top[:, None] + d[None, :])[sel]
            jj = np.broadcast_to(xs[:, None], sel.shape)[sel]
            ok = ii < out_h
            out[ii[ok], jj[ok]] = np.repeat(wall[y], sel.sum(1), axis=0)[ok]
        out[top, xs] = col[y]
        prev_top = top
    # σκιά πίσω/κάτω από το φιλμ για βάθος
    out = (np.clip(out, 0, 1) * 255).astype(np.uint8)
    return out


_PALETTE = np.array([
    [40, 60, 160], [30, 120, 200], [20, 170, 190], [40, 190, 120], [140, 210, 60],
    [230, 220, 50], [250, 170, 40], [240, 110, 40], [220, 50, 50], [180, 30, 110],
], np.float32) / 255.0


def level_colors(n):
    if n <= 1:
        return _PALETTE[[4]]
    t = np.linspace(0, len(_PALETTE) - 1, n)
    i0 = np.floor(t).astype(int)
    i1 = np.minimum(i0 + 1, len(_PALETTE) - 1)
    f = (t - i0)[:, None]
    return _PALETTE[i0] * (1 - f) + _PALETTE[i1] * f


def render_levels(levels, mask, n, max_side=900, contour=True):
    lv, _ = _fit(levels.astype(np.float32), max_side)
    m, _ = _fit(mask, max_side)
    lv = np.rint(lv).astype(np.int32)
    cols = np.vstack([[0.2, 0.2, 0.22], level_colors(max(1, n))])
    img = cols[np.clip(lv, 0, n)]
    img[~m] = (0.93, 0.93, 0.95)
    img[m & (lv == 0)] = (0.75, 0.75, 0.78)
    if contour:
        e = cv2.morphologyEx(lv.astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0
        img[e] *= 0.35
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def render_section(height_mm, row_frac, dpi, width=900, height=220, um_per_pass=None):
    """Τομή κατά μήκος μιας γραμμής (row_frac 0..1). Άξονας y σε mm."""
    h, w = height_mm.shape
    r = int(np.clip(row_frac, 0, 1) * (h - 1))
    prof = height_mm[r]
    xs = np.linspace(0, w - 1, width)
    p = np.interp(xs, np.arange(w), prof)
    top = max(0.05, float(height_mm.max()) * 1.15)
    img = np.full((height, width, 3), 250, np.uint8)
    pad = 24
    ph = height - 2 * pad
    ys = (height - pad - p / top * ph).astype(int)
    for x in range(width):
        img[ys[x]:height - pad, x] = (120, 170, 230)
        img[max(0, ys[x] - 1):ys[x] + 1, x] = (20, 60, 140)
    # γραμμές περασμάτων
    if um_per_pass:
        step = um_per_pass / 1000.0
        k = 1
        while k * step < top and k < 200:
            yy = int(height - pad - k * step / top * ph)
            img[yy, ::4] = (200, 200, 200)
            k += 1
    cv2.putText(img, f"{top / 1.15:.2f} mm max   |   {w * 25.4 / dpi:.1f} mm", (8, 16),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (40, 40, 40), 1, cv2.LINE_AA)
    img[height - pad, :] = (60, 60, 60)
    return img
