"""Stufe "hybrid": Elemente, die nativ die Schwelle nicht erreichen, als Bild-Stück einsetzen.

Nur mit own_assets (die Grafik gehört der Person). Ablauf, fest:
  1. Export-Rendering gegen die Referenz vergleichen, je Baustein auf seinen eigenen Pixeln
     (Fläche ohne Kinder, Text in seiner Box).
  2. Bausteine unter config.HYBRID_MIN werden zu einem ImageLabel mit dem Referenz-Ausschnitt:
     - panel/divider/bar: Ausschnitt der Box, Ecken mit dem gemessenen Radius maskiert.
       Texte der Kinder, die nativ bleiben, werden im Ausschnitt übermalt (sonst doppelte Schrift).
     - text: Ausschnitt mit Alpha aus der Tinte (Abstand zur lokalen Hintergrundfarbe).
  3. Kinder bleiben native Instanzen darüber. Der Text bleibt als Attribut RuiText erhalten.
Geschützte Bausteine (protected) und Slots werden hier nie angefasst.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from . import config
from .imageops import srgb_to_lab, delta_e, clip_box
from .slots import file_url


def _box(params, nid):
    p = params[nid]
    return [p["x"], p["y"], p["w"], p["h"]]


def node_fidelity(ref, img, scene, params):
    """Treue je Baustein auf seinen eigenen Pixeln (Kinderboxen ausgenommen)."""
    H, W = ref.shape[:2]
    de = delta_e(srgb_to_lab(ref), srgb_to_lab(img))
    kids = {}
    for n in scene["nodes"]:
        kids.setdefault(n["parent"], []).append(n)
    out = {}
    for n in scene["nodes"]:
        if n["kind"] in ("group", "slot"):
            continue
        x0, y0, x1, y1 = clip_box(_box(params, n["id"]), W, H)
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        m = np.zeros((H, W), bool)
        m[y0:y1, x0:x1] = True
        if n["kind"] == "panel":
            for c in kids.get(n["id"], []):
                cx0, cy0, cx1, cy1 = clip_box(_box(params, c["id"]) if c["id"] in params else c["box"], W, H)
                m[cy0:cy1, cx0:cx1] = False
        if m.sum() < 20:
            continue
        d = de[m]
        out[n["id"]] = {"fidelity": float((d < config.DE_OK).mean()), "mean_de": float(d.mean()), "pixels": int(m.sum())}
    return out


def _round_mask(w, h, r, ss=4):
    """Abgerundetes Rechteck mit Kantenglättung (Supersampling)."""
    W, H = w * ss, h * ss
    m = np.zeros((H, W), np.uint8)
    r = int(max(0, min(r * ss, min(W, H) / 2)))
    if r == 0:
        m[:] = 255
    else:
        cv2.rectangle(m, (r, 0), (W - r - 1, H - 1), 255, -1)
        cv2.rectangle(m, (0, r), (W - 1, H - r - 1), 255, -1)
        for cx, cy in ((r, r), (W - r - 1, r), (r, H - r - 1), (W - r - 1, H - r - 1)):
            cv2.circle(m, (cx, cy), r, 255, -1)
    return cv2.resize(m, (w, h), interpolation=cv2.INTER_AREA)


def _ring_color(lab_crop):
    ring = np.concatenate([lab_crop[0], lab_crop[-1], lab_crop[:, 0], lab_crop[:, -1]])
    return np.median(ring, axis=0)


def _text_alpha(rgb):
    """Tinte = Abstand zur Randfarbe des Ausschnitts, weich auslaufend."""
    lab = srgb_to_lab(rgb)
    bg = _ring_color(lab)
    d = np.sqrt(((lab - bg) ** 2).sum(-1))
    a = np.clip((d - 6.0) / 14.0, 0, 1)
    a = cv2.dilate(a, np.ones((3, 3), np.uint8))
    return cv2.GaussianBlur(a, (0, 0), 0.6)


def _erase_texts(rgb, origin, texts, params):
    """Texte der Kinder im Flächen-Ausschnitt übermalen (Inpainting), damit sie nicht doppelt erscheinen."""
    h, w = rgb.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    lab = srgb_to_lab(rgb)
    for t in texts:
        x0, y0, x1, y1 = clip_box(_box(params, t["id"]), w + origin[0], h + origin[1])
        x0, y0, x1, y1 = max(0, x0 - origin[0]), max(0, y0 - origin[1]), x1 - origin[0], y1 - origin[1]
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        sub = lab[y0:y1, x0:x1]
        d = np.sqrt(((sub - _ring_color(sub)) ** 2).sum(-1))
        mask[y0:y1, x0:x1] |= (d > 10).astype(np.uint8) * 255
    if not mask.any():
        return rgb
    mask = cv2.dilate(mask, np.ones((5, 5), np.uint8))
    u8 = (rgb * 255).astype(np.uint8)
    return cv2.inpaint(u8, mask, 4, cv2.INPAINT_TELEA).astype(np.float32) / 255.0


def apply(ref, img, scene, params, outdir: Path, own_assets: bool):
    """Gibt (raster, summary) zurück: raster[nid] = Asset-Info für build_doc."""
    if not own_assets:
        return {}, {"active": False, "reason": "fremde Grafik: kein Bild-Stück aus der Referenz"}
    H, W = ref.shape[:2]
    fid = node_fidelity(ref, img, scene, params)
    nodes = {n["id"]: n for n in scene["nodes"]}
    kids = {}
    for n in scene["nodes"]:
        kids.setdefault(n["parent"], []).append(n)
    fail = {nid for nid, f in fid.items() if f["fidelity"] < config.HYBRID_MIN and not nodes[nid].get("protected")}
    outdir.mkdir(parents=True, exist_ok=True)
    raster, items = {}, []
    for nid in sorted(fail):
        n = nodes[nid]
        x0, y0, x1, y1 = clip_box(_box(params, nid), W, H)
        crop = ref[y0:y1, x0:x1].copy()
        h, w = crop.shape[:2]
        if n["kind"] == "text":
            a = _text_alpha(crop)
        else:
            native_texts = [c for c in _descendants(nid, kids) if c["kind"] == "text" and c["id"] not in fail]
            crop = _erase_texts(crop, (x0, y0), native_texts, params)
            a = _round_mask(w, h, params[nid].get("corner", 0)).astype(np.float32) / 255.0
        rgba = np.dstack([(crop * 255).astype(np.uint8), (a * 255).astype(np.uint8)])
        p = outdir / f"raster-{nid}.png"
        Image.fromarray(rgba).save(p)
        aid = "raster-" + nid
        raster[nid] = {"asset": aid, "box": [x0, y0, x1 - x0, y1 - y0],
                       "info": {"file": f"assets/{p.name}", "preview": file_url(p), "name": aid, "generatedBy": "ref2ui/hybrid"}}
        items.append({"id": nid, "kind": n["kind"], "native_fidelity": round(fid[nid]["fidelity"], 3)})
    return raster, {"active": True, "threshold": config.HYBRID_MIN, "rasterized": items,
                    "native": len(fid) - len(items), "total": len(fid)}


def _descendants(nid, kids):
    out, stack = [], list(kids.get(nid, []))
    while stack:
        c = stack.pop()
        out.append(c)
        stack.extend(kids.get(c["id"], []))
    return out
