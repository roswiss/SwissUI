"""Stufe "measure": alle Zahlen, die das Aussehen bestimmen, kommen aus dem Bild, nicht vom Modell.

Für jeden Baustein der Szene:
- panel:   Kanten (Gradienten-Snap), Füllfarbe + Transparenz gegen die Hintergrund-Platte,
           Verlauf (lineare Regression über die Fläche), Ausblenden (fade, Spalten-Alpha),
           Eckradius (IoU gegen abgerundete Masken), Rand (UIStroke: Band zwischen innen und aussen)
- text:    Tinte (Abweichung von der Platte), Füllfarbe, vertikaler Farbverlauf, Kontur (Farbe, Dicke),
           Tintenbox -> Startwert für TextSize
- bar:     Spur- und Füllfarbe, Füllende
- divider: Farbe und Transparenz
- slot:    Box (Tinte) und Farbpalette (für generierte Ersatzbilder)
"""
from __future__ import annotations

import numpy as np
import cv2

from .imageops import srgb_to_lab, delta_e, hex_of, rgb_of, clip_box

DESCENDERS = set("gjpqy,")


# ---------------------------------------------------------------- Grundbausteine
def _lab(a):
    return srgb_to_lab(a.reshape(-1, 1, 3)).reshape(a.shape)


def ink_mask(ref, plate, box, pad=4, thr=10.0):
    """Pixel, die sich deutlich von der Hintergrund-Platte unterscheiden (Tinte eines Elements)."""
    H, W = ref.shape[:2]
    x0, y0, x1, y1 = clip_box((box[0] - pad, box[1] - pad, box[2] + 2 * pad, box[3] + 2 * pad), W, H)
    r, p = ref[y0:y1, x0:x1], plate[y0:y1, x0:x1]
    de = delta_e(srgb_to_lab(r), srgb_to_lab(p))
    return de > thr, (x0, y0), de


def bbox_of(mask, origin):
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    return [int(xs.min() + origin[0]), int(ys.min() + origin[1]), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)]


def snap_edges(ref, box, search=6):
    """Kanten einer Fläche auf das Maximum des Farbgradienten ziehen (je Seite unabhängig)."""
    H, W = ref.shape[:2]
    lab = srgb_to_lab(ref)
    gx = np.abs(np.diff(lab, axis=1)).sum(-1)
    gy = np.abs(np.diff(lab, axis=0)).sum(-1)
    x, y, w, h = [int(round(v)) for v in box]
    out = [x, y, x + w, y + h]
    # Mittleres Drittel jeder Kante benutzen (Ecken sind abgerundet)
    ys = slice(max(0, y + h // 3), min(H, y + 2 * h // 3))
    xs = slice(max(0, x + w // 3), min(W, x + 2 * w // 3))
    best = []
    for side, c in (("l", x), ("r", x + w), ("t", y), ("b", y + h)):
        cands = range(c - search, c + search + 1)
        scores = []
        for k in cands:
            if side in "lr":
                if 0 < k < W - 1:
                    scores.append(gx[ys, k - 1].mean())
                else:
                    scores.append(-1)
            else:
                if 0 < k < H - 1:
                    scores.append(gy[k - 1, xs].mean())
                else:
                    scores.append(-1)
        scores = np.array(scores)
        i = int(np.argmax(scores))
        # nur verschieben, wenn die Kante klar ist (deutlich über dem Median der Umgebung)
        if scores[i] > 1.6 * max(1e-3, np.median(scores)) and scores[i] > 6:
            best.append(list(cands)[i])
        else:
            best.append(c)
    l, r, t, b = best
    if r - l < 4 or b - t < 4:
        return [x, y, w, h], False
    return [l, t, r - l, b - t], True


# ---------------------------------------------------------------- Flächen
def solve_fill(obs, bg, valid=None):
    """Füllfarbe C und Transparenz T aus obs = (1-T)*C + T*bg (je Pixel).

    Für jedes T wird C so gewählt, dass der Mittelwert stimmt; gewählt wird das T mit dem kleinsten
    Restfehler über die Pixel (der Hintergrund scheint durch). Bei Gleichstand (gleichmässiger
    Hintergrund) gewinnt das kleinste T. Die Diff-Schleife stimmt T danach am Rendering nach.
    """
    o = obs.reshape(-1, 3)
    b = bg.reshape(-1, 3)
    if valid is not None:
        v = valid.reshape(-1)
        if v.sum() >= 20:
            o, b = o[v], b[v]
    om, bm = o.mean(0), b.mean(0)
    res = []
    for T in np.arange(0.0, 0.951, 0.05):
        C = bm + (om - bm) / (1 - T)
        if C.min() < -0.02 or C.max() > 1.02:
            continue
        C = np.clip(C, 0, 1)
        pred = (1 - T) * C + T * b
        res.append((float(np.abs(pred - o).mean()), float(T), C))
    if not res:
        return om, 0.0
    best = min(r[0] for r in res)
    T, C = next((r[1], r[2]) for r in res if r[0] <= best * 1.05 + 1e-4)
    return C, T


def fit_gradient(obs, valid):
    """Lineare Regression Farbe ~ a + b*u + c*v. Liefert (rotation, c0, c1) oder None (einfarbig)."""
    h, w = obs.shape[:2]
    vv, uu = np.mgrid[0:h, 0:w]
    u = (uu / max(1, w - 1)).ravel()[valid.ravel()]
    v = (vv / max(1, h - 1)).ravel()[valid.ravel()]
    y = obs.reshape(-1, 3)[valid.ravel()]
    if len(y) < 30:
        return None
    A = np.stack([np.ones_like(u), u - 0.5, v - 0.5], 1)
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    a, bu, bv = coef
    # Farbänderung über die ganze Fläche in Lab
    c_u0, c_u1 = a - bu / 2, a + bu / 2
    c_v0, c_v1 = a - bv / 2, a + bv / 2
    du = delta_e(_lab(np.clip(c_u0, 0, 1)[None]), _lab(np.clip(c_u1, 0, 1)[None]))[0]
    dv = delta_e(_lab(np.clip(c_v0, 0, 1)[None]), _lab(np.clip(c_v1, 0, 1)[None]))[0]
    if max(du, dv) < 6:
        return None
    # Richtung: Roblox-Rotation 0 = links->rechts, 90 = oben->unten
    ang = float(np.degrees(np.arctan2(np.abs(bv).sum(), np.abs(bu).sum())))
    rot = 90 if dv > du * 1.5 else 0 if du > dv * 1.5 else round(ang / 15) * 15
    if rot == 90:
        c0, c1 = a - bv / 2, a + bv / 2
    elif rot == 0:
        c0, c1 = a - bu / 2, a + bu / 2
    else:
        r = np.radians(rot)
        dirv = bu * np.cos(r) + bv * np.sin(r)
        c0, c1 = a - dirv / 2, a + dirv / 2
    return {"rotation": int(rot), "c0": hex_of(c0), "c1": hex_of(c1)}


def corner_radius(ref, plate, box, fill_rgb):
    """Eckradius: welcher Radius erklärt die Ecken am besten (Pixel näher an Füllung als an Platte)."""
    H, W = ref.shape[:2]
    x0, y0, x1, y1 = clip_box(box, W, H)
    w, h = x1 - x0, y1 - y0
    if w < 8 or h < 8:
        return 0
    r = ref[y0:y1, x0:x1]
    p = plate[y0:y1, x0:x1]
    dl = delta_e(srgb_to_lab(r), srgb_to_lab(np.broadcast_to(fill_rgb, r.shape).astype(np.float32)))
    db = delta_e(srgb_to_lab(r), srgb_to_lab(p))
    inside = dl < db
    best, best_score = 0, -1
    rmax = int(min(w, h) / 2)
    yy, xx = np.mgrid[0:h, 0:w]
    for rad in range(0, rmax + 1, 1 if rmax < 24 else 2):
        m = np.ones((h, w), bool)
        if rad > 0:
            for cx, cy in ((rad, rad), (w - rad - 1, rad), (rad, h - rad - 1), (w - rad - 1, h - rad - 1)):
                q = ((xx < rad) if cx == rad else (xx > w - rad - 1)) & ((yy < rad) if cy == rad else (yy > h - rad - 1))
                m[q & ((xx - cx) ** 2 + (yy - cy) ** 2 > rad * rad)] = False
        # nur Eckregionen bewerten
        k = max(3, rad + 2)
        reg = np.zeros((h, w), bool)
        reg[:k, :k] = reg[:k, -k:] = reg[-k:, :k] = reg[-k:, -k:] = True
        score = (m[reg] == inside[reg]).mean()
        if score > best_score + 1e-4:
            best, best_score = rad, score
    return int(best)


def stroke_band(ref, box, fill_rgb, outside_rgb):
    """Rand: Band an der Kante, das sich von innen UND aussen abhebt. -> (dicke, farbe) oder None."""
    H, W = ref.shape[:2]
    x, y, w, h = [int(round(v)) for v in box]
    lab = srgb_to_lab(ref)
    fl = _lab(np.asarray(fill_rgb, np.float32)[None])[0]
    ol = _lab(np.asarray(outside_rgb, np.float32)[None])[0]
    samples = []
    # Profil quer zur linken und oberen Kante (Mitte), von innen nach aussen
    for t in range(0, 8):
        cols = []
        yy = slice(max(0, y + h // 3), min(H, y + 2 * h // 3))
        if 0 <= x + t < W:
            cols.append(lab[yy, x + t].mean(0))
        xx = slice(max(0, x + w // 3), min(W, x + 2 * w // 3))
        if 0 <= y + t < H:
            cols.append(lab[y + t, xx].mean(0))
        if cols:
            samples.append(np.mean(cols, 0))
    thick = 0
    band = []
    for s in samples:
        if np.linalg.norm(s - fl) > 12 and np.linalg.norm(s - ol) > 8:
            thick += 1
            band.append(s)
        else:
            break
    if thick == 0:
        return None
    # Lab -> RGB über OpenCV
    lab_mean = np.mean(band, 0).astype(np.float32)[None, None]
    rgb = cv2.cvtColor(lab_mean, cv2.COLOR_LAB2RGB)[0, 0]
    return thick, hex_of(rgb)


def fade_profile(obs, bg, C, direction):
    """Transparenz entlang der Ausblend-Richtung: Spalten/Zeilen-Alpha, als 3 Keypoints."""
    o = obs - bg
    d = (C - bg)
    denom = (d * d).sum(-1)
    alpha = np.clip((o * d).sum(-1) / np.maximum(denom, 1e-4), 0, 1)
    if direction in ("right", "left"):
        prof = np.median(alpha, axis=0)
    else:
        prof = np.median(alpha, axis=1)
    if direction in ("left", "up"):
        prof = prof[::-1]
    n = len(prof)
    a0 = float(np.median(prof[: max(1, n // 5)]))
    if a0 < 0.05:
        return None
    # wo fällt Alpha unter die Hälfte bzw. auf ~0
    half = next((i for i in range(n) if prof[i] < a0 * 0.5), n - 1) / max(1, n - 1)
    start = max(0.0, min(0.9, half - 0.25))
    seq = [(0.0, 1 - a0), (round(start, 3), 1 - a0), (1.0, 1.0)]
    if direction in ("left", "up"):
        seq = [(round(1 - t, 3), v) for t, v in reversed(seq)]
    return seq, a0


def measure_panel(ref, plate, node, child_boxes=()):
    H, W = ref.shape[:2]
    box, snapped = snap_edges(ref, node["box"])
    x0, y0, x1, y1 = clip_box(box, W, H)
    inset = max(2, int(min(x1 - x0, y1 - y0) * 0.12))
    sl = (slice(y0 + inset, y1 - inset), slice(x0 + inset, x1 - inset))
    if y1 - y0 <= 2 * inset or x1 - x0 <= 2 * inset:
        sl = (slice(y0, y1), slice(x0, x1))
    obs, bg = ref[sl], plate[sl]
    # Inhalte (Texte, Bilder, Unter-Panels) aus der Messung der Füllung ausnehmen
    valid = np.ones(obs.shape[:2], bool)
    for cb in child_boxes:
        cx0, cy0, cx1, cy1 = clip_box(cb, W, H)
        valid[max(0, cy0 - sl[0].start):max(0, cy1 - sl[0].start), max(0, cx0 - sl[1].start):max(0, cx1 - sl[1].start)] = False
    out_valid = valid.copy()
    fade = node.get("fade", "none")
    if fade == "none":
        C, T = solve_fill(obs, bg, valid)
    else:
        C, T = solve_fill(_leading(obs, fade), _leading(bg, fade), _leading(valid, fade))
    out = {"box": box, "snapped": snapped, "fill": hex_of(C), "transparency": round(float(T), 3)}
    if fade != "none":
        fp = fade_profile(obs, bg, C, fade)
        if fp:
            seq, a0 = fp
            out["transparency"] = 0.0
            out["fade"] = {"direction": fade, "keypoints": [[t, round(v, 3)] for t, v in seq]}
    elif T < 0.1:
        g = fit_gradient(obs, out_valid)
        if g:
            out["gradient"] = g
    # Aussenfarbe (Ring um die Fläche) für Rand-Erkennung
    ring = _ring(ref, box, 3, 8)
    fill_vis = (1 - T) * C + T * bg.reshape(-1, 3).mean(0)
    out["corner"] = corner_radius(ref, plate, box, fill_vis) if not child_boxes or _corners_free(box, child_boxes) else _corner_from_edges(ref, plate, box, fill_vis)
    st = stroke_band(ref, box, fill_vis, ring)
    if st:
        out["stroke"] = {"thickness": st[0], "color": st[1]}
    return out


def _corners_free(box, child_boxes):
    x, y, w, h = box
    k = min(w, h) * 0.3
    corners = [(x, y), (x + w - k, y), (x, y + h - k), (x + w - k, y + h - k)]
    for cx, cy in corners:
        for bx, by, bw, bh in child_boxes:
            if cx < bx + bw and cx + k > bx and cy < by + bh and cy + k > by:
                return False
    return True


def _corner_from_edges(ref, plate, box, fill_rgb):
    """Ecken teilweise verdeckt: nur die unteren Ecken (Karten mit Bild oben) oder Standardwert."""
    x, y, w, h = box
    hb = max(8, int(h * 0.3))
    r = corner_radius(ref, plate, (x, y + h - hb * 2, w, hb * 2), fill_rgb)
    return min(r, hb)


def _leading(a, direction):
    """Teil der Fläche vor dem Ausblenden (erstes Viertel in Ausblend-Richtung)."""
    h, w = a.shape[:2]
    if direction == "right":
        return a[:, : max(1, w // 4)]
    if direction == "left":
        return a[:, -max(1, w // 4):]
    if direction == "down":
        return a[: max(1, h // 4)]
    return a[-max(1, h // 4):]


def _ring(ref, box, d0, d1):
    H, W = ref.shape[:2]
    x, y, w, h = [int(round(v)) for v in box]
    outer = ref[max(0, y - d1):min(H, y + h + d1), max(0, x - d1):min(W, x + w + d1)]
    m = np.ones(outer.shape[:2], bool)
    m[d1 - d0:-(d1 - d0) or None, d1 - d0:-(d1 - d0) or None] = False
    return outer[m].mean(0) if m.any() else ref[y, x]


# ---------------------------------------------------------------- Text
def measure_text(ref, plate, node, on_panel=False):
    H, W = ref.shape[:2]
    if on_panel:
        # Hintergrund = Panel unter dem Text: Median eines Rings um die Textbox (nicht die Platte)
        x0, y0, x1, y1 = clip_box((node["box"][0] - 3, node["box"][1] - 3, node["box"][2] + 6, node["box"][3] + 6), W, H)
        sub0 = ref[y0:y1, x0:x1]
        ringm = np.ones(sub0.shape[:2], bool); ringm[3:-3, 3:-3] = False
        bgc = np.median(sub0[ringm], 0)
        de = delta_e(srgb_to_lab(sub0), srgb_to_lab(np.broadcast_to(bgc, sub0.shape).astype(np.float32)))
        m, origin = de > 14.0, (x0, y0)
    else:
        m, origin, de = ink_mask(ref, plate, node["box"], pad=3, thr=14.0)
    m8 = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)) > 0
    raw = m8
    m8 = _glyph_components(m8, node["box"], origin)
    bb = bbox_of(m8, origin)
    bx = node["box"]
    if bb is None or ((bb[3] < 0.45 * bx[3] or bb[2] < 0.3 * bx[2]) and len(node.get("text", "")) > 1):
        # unplausibel (Text auf Bild nicht sauber trennbar): Box aus der Szene, Farben aus der Tinte in der Box
        bb = None
        inbox = np.zeros_like(raw)
        ix0, iy0 = bx[0] - origin[0], bx[1] - origin[1]
        inbox[max(0, iy0):max(0, iy0 + bx[3]), max(0, ix0):max(0, ix0 + bx[2])] = True
        m8 = raw & inbox
        if m8.sum() < 10:
            return {"ink": None}
    out = {"ink": bb}
    x0, y0 = origin
    sub = ref[y0:y0 + m.shape[0], x0:x0 + m.shape[1]]
    bgs = plate[y0:y0 + m.shape[0], x0:x0 + m.shape[1]] if not on_panel else np.broadcast_to(bgc, sub.shape).astype(np.float32)
    # Kern der Glyphen (erodiert) = Füllung; Ring um die Glyphen mit dunkler Farbe = Kontur
    core = cv2.erode(m8.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    if core.sum() < 10:
        core = m8
    lab = srgb_to_lab(sub)
    L = lab[..., 0]
    # Füllung = Teil des Kerns, der sich am stärksten vom Hintergrund abhebt (Kontur und
    # Kantenglättung liegen näher am Hintergrund oder sind dunkler); bei gleichem Abstand hell vor dunkel
    dbg = delta_e(lab, srgb_to_lab(bgs)) + 0.25 * L
    hi = core & (dbg >= np.percentile(dbg[core], 70))
    fill = np.median(sub[hi], 0)
    out["color"] = hex_of(fill)
    # Vertikaler Verlauf in der Füllung
    ys, xs = np.nonzero(hi)
    if len(ys) > 40:
        top = sub[hi & (np.arange(sub.shape[0])[:, None] < ys.min() + (ys.max() - ys.min()) * 0.3)]
        bot = sub[hi & (np.arange(sub.shape[0])[:, None] > ys.min() + (ys.max() - ys.min()) * 0.7)]
        if len(top) > 8 and len(bot) > 8:
            ct, cb = np.median(top, 0), np.median(bot, 0)
            if delta_e(_lab(ct[None]), _lab(cb[None]))[0] > 10:
                out["gradient"] = {"rotation": 90, "c0": hex_of(ct), "c1": hex_of(cb)}
        # Waagrechter Verlauf (links -> rechts), wenn stärker als der senkrechte
        lft = sub[hi & (np.arange(sub.shape[1])[None, :] < xs.min() + (xs.max() - xs.min()) * 0.25)]
        rgt = sub[hi & (np.arange(sub.shape[1])[None, :] > xs.min() + (xs.max() - xs.min()) * 0.75)]
        if len(lft) > 8 and len(rgt) > 8:
            cl, cr = np.median(lft, 0), np.median(rgt, 0)
            dh = delta_e(_lab(cl[None]), _lab(cr[None]))[0]
            dv = out.get("gradient") and delta_e(_lab(rgb_of(out["gradient"]["c0"])[None]), _lab(rgb_of(out["gradient"]["c1"])[None]))[0] or 0
            if dh > 12 and dh > dv:
                out["gradient"] = {"rotation": 0, "c0": hex_of(cl), "c1": hex_of(cr)}
    # Unplausible Verläufe (Text über Bildern: die "Füllung" greift Bildpixel) verwerfen:
    # echte Schriftverläufe ändern vor allem den Farbton, kaum die Helligkeit um mehr als 45 L*
    g = out.get("gradient")
    if g and abs(_lab(rgb_of(g["c0"])[None])[0, 0] - _lab(rgb_of(g["c1"])[None])[0, 0]) > 45:
        out.pop("gradient")
    # Kontur: Band am Rand der Glyphen, das deutlich dunkler ist als Füllung UND Hintergrund
    fillL = float(np.median(L[hi]))
    bgL = srgb_to_lab(bgs)[..., 0]
    inner = cv2.erode(m8.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    band = m8 & ~inner
    if band.sum() > 20:
        bL = L[band]
        darkband = band & (L < fillL - 20) & (L < bgL - 12)
        if darkband.sum() > 0.25 * band.sum():
            col = np.median(sub[darkband], 0)
            # Dicke: Anteil dunkler Pixel an der Tinte / Umfang
            dark_all = m8 & (L < fillL - 20) & (L < bgL - 12)
            th = int(np.clip(round(dark_all.sum() / max(1, _perimeter(m8))), 1, 6))
            out["stroke"] = {"color": hex_of(col), "thickness": th}
    # Startwert TextSize: Tintenhöhe / Anteil an der Zeilenhöhe
    text = node.get("text", "")
    has_desc = any(c in DESCENDERS for c in text)
    has_asc = any(c.isupper() or c.isdigit() or c in "bdfhklt" for c in text)
    ratio = 0.72 if has_asc else 0.52
    if has_desc:
        ratio += 0.18
    stroke = out.get("stroke", {}).get("thickness", 0)
    if bb is None:
        out.pop("gradient", None)  # auf Bildern nicht verlässlich messbar
    if bb is not None:
        out["text_size"] = int(round((bb[3] - 2 * stroke) / ratio))
    return out


def _glyph_components(m, box, origin):
    """Nur Zusammenhangskomponenten, die zur Schrift gehören: nicht am Fensterrand (Panelkanten,
    Nachbarn) und nicht höher als die Textbox der Szene."""
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), 8)
    h, w = m.shape
    keep = np.zeros_like(m)
    bh = box[3]
    for i in range(1, n):
        x, y, cw, ch, area = stats[i]
        touches = x == 0 or y == 0 or x + cw >= w or y + ch >= h
        if area < 3 or ch > bh * 1.4 or (touches and (ch > bh * 1.15 or cw > box[2] * 0.8)):
            continue
        keep |= lab == i
    # Glyphen über die Kontur mit Nachbarn am Rand verbunden: dann die Tinte innerhalb der Szenen-Box nehmen
    inbox = np.zeros_like(m)
    ix0, iy0 = box[0] - origin[0], box[1] - origin[1]
    inbox[max(0, iy0 - 2):max(0, iy0 + box[3] + 2), max(0, ix0 - 2):max(0, ix0 + box[2] + 2)] = True
    cand = m & inbox
    if keep.sum() < 0.3 * cand.sum():
        return cand
    return keep if keep.any() else m


def _perimeter(mask):
    cs, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    return sum(len(c) for c in cs)


# ---------------------------------------------------------------- Balken, Linien, Slots
def measure_bar(ref, plate, node):
    H, W = ref.shape[:2]
    x, y, w, h = node["box"]
    m, origin, de = ink_mask(ref, plate, node["box"], pad=2, thr=12.0)
    bb = bbox_of(m, origin) or node["box"]
    bx, by, bw, bh = bb
    # Profil entlang der Mittellinie (nur die mittleren Zeilen)
    cy = by + bh // 2
    row = ref[max(0, cy - 1):cy + 2, bx:bx + bw].mean(0)
    lab = _lab(row)
    # Füllende: grösster Farbsprung im hinteren Bereich
    dif = np.linalg.norm(np.diff(lab, axis=0), axis=1)
    lo = int(bw * 0.15)
    end = lo + int(np.argmax(dif[lo:bw - 4])) + 1 if bw > lo + 8 else bw
    fill = np.median(row[int(bw * 0.1):max(int(bw * 0.1) + 1, end - 2)], 0)
    track = np.median(row[min(bw - 1, end + 2):], 0) if end < bw - 3 else fill * 0.5
    # Höhe der Spur: Zeilen, die deutlich von der Platte abweichen, in Spaltenmitte
    col = m[:, (bx - origin[0]) + bw // 3] if bw > 3 else m[:, 0]
    thick = int(max(2, col.sum()))
    return {"box": [bx, cy - thick // 2, bw, thick], "fill": hex_of(fill), "track": hex_of(track),
            "ratio": round(end / max(1, bw), 3)}


def measure_divider(ref, plate, node):
    m, origin, de = ink_mask(ref, plate, node["box"], pad=3, thr=8.0)
    bb = bbox_of(m, origin) or node["box"]
    x0, y0 = bb[0], bb[1]
    obs = ref[y0:y0 + bb[3], x0:x0 + bb[2]]
    bg = plate[y0:y0 + bb[3], x0:x0 + bb[2]]
    C, T = solve_fill(obs, bg) if obs.size else (np.ones(3), 0.5)
    return {"box": bb, "fill": hex_of(C), "transparency": round(float(T), 3)}


def measure_slot(ref, plate, node):
    m, origin, de = ink_mask(ref, plate, node["box"], pad=4, thr=12.0)
    bb = bbox_of(m, origin) or node["box"]
    x0, y0 = origin
    sub = ref[y0:y0 + m.shape[0], x0:x0 + m.shape[1]]
    px = sub[m] if m.sum() > 20 else sub.reshape(-1, 3)
    # Palette: 4 Farben per k-Means (feste Seeds)
    k = 4 if len(px) >= 4 else 1
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 0.5)
    cv2.setRNGSeed(7)
    _, labels, centers = cv2.kmeans(px.astype(np.float32), k, None, crit, 3, cv2.KMEANS_PP_CENTERS)
    counts = np.bincount(labels.ravel(), minlength=k)
    order = np.argsort(-counts)
    palette = [hex_of(centers[i]) for i in order]
    return {"ink": bb, "palette": palette}


def measure_all(ref, plate, scene):
    nodes = {n["id"]: n for n in scene["nodes"]}
    kids = {}
    for n in scene["nodes"]:
        kids.setdefault(n["parent"], []).append(n)

    def descendants(i):
        for c in kids.get(i, []):
            yield c
            yield from descendants(c["id"])

    def on_panel(n):
        p = n["parent"]
        while p is not None:
            if nodes[p]["kind"] == "panel":
                return True
            p = nodes[p]["parent"]
        return False

    out = {}
    for n in scene["nodes"]:
        k = n["kind"]
        if k == "panel":
            out[n["id"]] = measure_panel(ref, plate, n, [c["box"] for c in descendants(n["id"])])
        elif k == "text":
            out[n["id"]] = measure_text(ref, plate, n, on_panel(n))
        elif k == "bar":
            out[n["id"]] = measure_bar(ref, plate, n)
        elif k == "divider":
            out[n["id"]] = measure_divider(ref, plate, n)
        elif k == "slot":
            out[n["id"]] = measure_slot(ref, plate, n)
    return out
