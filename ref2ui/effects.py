"""Stufe "effects": Glows, weiche Schatten und Unschärfe.

Roblox-UI hat keinen Weichzeichner. Lösung, fest im Code:
1. Messen: Helligkeitsprofil im Ring um jede Fläche (Abstand 1..48 px) gegen den Hintergrund
   weiter aussen. Ein abklingender Überschuss = Glow (heller) oder Schatten (dunkler).
   Gemessen werden Farbe, Stärke (Alpha am Rand) und Radius (Gauss-Sigma, Least-Squares).
2. Nachbauen:
   - kleiner Radius (< config.BAKE_GLOW_MIN_RADIUS): nativ als UIShadow (BlurRadius, Color, Transparency)
   - sonst: Glow als PNG "backen" (Gauss-Profil um ein abgerundetes Rechteck, Alpha-Kanal) und als
     9-Slice-ImageLabel hinter die Fläche legen. Das Sprite ist eine eigene Grafik aus Messwerten,
     skaliert verlustfrei, und sieht in Roblox genauso aus wie im Browser.
Hintergrund-Unschärfe (Milchglas) wird nicht live gerechnet: der Hintergrund wird vorab weich
gebacken (slots.py, Farbfeld) oder das Panel bekommt eine halbtransparente Fläche + Verlauf.
"""
from __future__ import annotations

import numpy as np
import cv2
from PIL import Image

from . import config
from .imageops import clip_box, hex_of
from .slots import file_url

D_MAX = 48


def _ring_profile(ref, box, exclude=None):
    H, W = ref.shape[:2]
    x, y, w, h = [int(round(v)) for v in box]
    X0, Y0, X1, Y1 = clip_box((x - D_MAX - 4, y - D_MAX - 4, w + 2 * D_MAX + 8, h + 2 * D_MAX + 8), W, H)
    sub = ref[Y0:Y1, X0:X1]
    inside = np.zeros(sub.shape[:2], np.uint8)
    ix0, iy0 = x - X0, y - Y0
    inside[max(0, iy0):max(0, iy0 + h), max(0, ix0):max(0, ix0 + w)] = 1
    dist = cv2.distanceTransform(1 - inside, cv2.DIST_L2, 3)
    ok = np.ones(sub.shape[:2], bool) if exclude is None else ~exclude[Y0:Y1, X0:X1]
    prof = []
    for d in range(1, D_MAX + 1):
        m = (dist >= d - 0.5) & (dist < d + 0.5) & ok
        prof.append(sub[m].mean(0) if m.sum() > 10 else np.full(3, np.nan))
    return np.array(prof)


def measure_glow(ref, box, exclude=None):
    prof = _ring_profile(ref, box, exclude)
    if np.isnan(prof).any():
        return None
    far = prof[-10:].mean(0)
    ex = prof - far                                  # Überschuss je Abstand
    lum = ex.mean(1)
    near = lum[2:5].mean()
    if abs(near) < 0.035:
        return None
    sign = 1 if near > 0 else -1
    l = np.clip(sign * lum, 0, None)
    # Gauss-Sigma per Least-Squares über ln(l)
    d = np.arange(1, D_MAX + 1, dtype=np.float32)
    m = l > max(0.004, l[2] * 0.05)
    if m.sum() < 4:
        return None
    A = np.stack([np.ones(m.sum()), -(d[m] ** 2) / 2], 1)
    coef, *_ = np.linalg.lstsq(A, np.log(l[m]), rcond=None)
    if coef[1] <= 0:
        return None
    sigma = float(1 / np.sqrt(coef[1]))
    if sigma < 1.5 or sigma > 40:
        return None
    vec = ex[2:5].mean(0)
    # Farbe: so weit in Richtung des Überschusses, bis ein Kanal 0 bzw. 1 erreicht -> Alpha am Rand
    if sign > 0:
        k = np.min(np.where(vec > 1e-4, (1 - far) / np.maximum(vec, 1e-4), np.inf))
    else:
        k = np.min(np.where(vec < -1e-4, far / np.maximum(-vec, 1e-4), np.inf))
    k = float(min(k, 20.0))
    color = np.clip(far + vec * k, 0, 1)
    alpha0 = float(min(1.0, 1.0 / max(k, 1e-3)) * np.exp(0.5 * (3.0 / sigma) ** 2))
    return {"kind": "glow" if sign > 0 else "shadow", "color": hex_of(color), "alpha": round(min(alpha0, 1.0), 3),
            "sigma": round(sigma, 2)}


def bake_sprite(color, alpha, sigma, corner, path):
    """9-Slice-Sprite: abgerundetes Rechteck mit Gauss-Halo. Mitte = Kante der Fläche."""
    pad = int(np.ceil(sigma * 3))
    core = max(2 * corner + 4, 8)
    size = core + 2 * pad
    m = np.zeros((size * 4, size * 4), np.uint8)
    cv2.rectangle(m, (pad * 4, pad * 4), ((pad + core) * 4 - 1, (pad + core) * 4 - 1), 255, -1)
    if corner > 0:
        m[:] = 0
        r = corner * 4
        x0, y0, x1, y1 = pad * 4, pad * 4, (pad + core) * 4 - 1, (pad + core) * 4 - 1
        cv2.rectangle(m, (x0 + r, y0), (x1 - r, y1), 255, -1)
        cv2.rectangle(m, (x0, y0 + r), (x1, y1 - r), 255, -1)
        for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r), (x0 + r, y1 - r), (x1 - r, y1 - r)):
            cv2.circle(m, (cx, cy), r, 255, -1)
    m = cv2.resize(m, (size, size), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    blur = cv2.GaussianBlur(m, (0, 0), sigma)
    a = np.clip(blur / max(blur.max(), 1e-4), 0, 1) * alpha
    rgb = (np.array([int(color[i:i + 2], 16) for i in (1, 3, 5)]) * np.ones((size, size, 3))).astype(np.uint8)
    Image.fromarray(np.dstack([rgb, (a * 255).astype(np.uint8)])).save(path)
    c0, c1 = pad + corner + 1, pad + core - corner - 1
    return size, pad, [c0, c0, c1, c1]


def detect_and_bake(ref, plate, scene, params, outdir):
    """Liefert Effekt-Einträge für build.build_doc (slots['__effects__'])."""
    from .imageops import box_mask
    out = []
    nodes = {n["id"]: n for n in scene["nodes"]}

    def anc(i):
        s = set()
        while nodes[i]["parent"] is not None:
            i = nodes[i]["parent"]
            s.add(i)
        return s

    for n in scene["nodes"]:
        if n["kind"] != "panel":
            continue
        p = params[n["id"]]
        box = [p["x"], p["y"], p["w"], p["h"]]
        if box[2] < 24 or box[3] < 24:
            continue
        # andere Elemente (ausser eigenen Vorfahren/Nachfahren) aus dem Ring ausnehmen
        skip = anc(n["id"]) | {n["id"]}
        others = [[params[m["id"]][k] for k in ("x", "y", "w", "h")] if m["id"] in params else m["box"]
                  for m in scene["nodes"] if m["kind"] != "group" and m["id"] not in skip and n["id"] not in anc(m["id"])]
        excl = box_mask(ref.shape, others, pad=2)
        g = measure_glow(ref, box, excl)
        if not g:
            continue
        corner = int(p.get("corner", 0))
        path = outdir / f"fx-{n['id']}.png"
        size, pad, sl = bake_sprite(g["color"], g["alpha"], g["sigma"], min(corner, 40), path)
        aid = f"img-fx-{n['id']}"
        node = {"id": f"fx-{n['id']}", "name": "Fx" + "".join(s.capitalize() for s in n["id"].split("-")), "className": "ImageLabel",
                "properties": {
                    "Position": {"$type": "UDim2", "value": [0, int(round(box[0] - pad)), 0, int(round(box[1] - pad))]},
                    "Size": {"$type": "UDim2", "value": [0, int(round(box[2] + 2 * pad)), 0, int(round(box[3] + 2 * pad))]},
                    "BackgroundTransparency": 1, "BorderSizePixel": 0, "ZIndex": 1,
                    "Image": {"$type": "Content", "asset": aid},
                    "ScaleType": {"$type": "Enum", "enum": "ScaleType", "value": "Slice"},
                    "SliceCenter": {"$type": "Rect", "value": sl}},
                "attributes": {"RuiEffect": g["kind"], "RuiSigma": g["sigma"]}}
        out.append({"asset": aid, "node": node,
                    "assets": {aid: {"file": f"assets/{path.name}", "preview": file_url(path), "name": aid,
                                     "generatedBy": "ref2ui/baked-glow", "slice": sl}},
                    "summary": {"node": n["id"], **g, "method": "baked-9slice" if g["sigma"] >= config.BAKE_GLOW_MIN_RADIUS else "baked-9slice (UIShadow möglich)"}})
    return out
