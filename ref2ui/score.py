"""Stufe "score": Pixel-Treue gegen das Referenzbild, je Bereich, plus Heatmap.

Metrik: Delta E 76 in Lab je Pixel. "gleich" = dE < DE_OK (Video-Kompression im Referenzbild).
- fidelity  = Anteil gleicher Pixel
- mean_de   = mittleres dE
Störflächen (ignore) zählen nie. Bild-Slots werden getrennt ausgewiesen.
"""
from __future__ import annotations

import numpy as np
import cv2
from pathlib import Path
from PIL import Image

from . import config
from .imageops import srgb_to_lab, delta_e, box_mask


def de_map(ref_lab, img):
    return delta_e(ref_lab, srgb_to_lab(img))


def region_stats(de, mask):
    if mask.sum() == 0:
        return None
    d = de[mask]
    return {"fidelity": round(float((d < config.DE_OK).mean()), 4), "mean_de": round(float(d.mean()), 2), "pixels": int(mask.sum())}


def heatmap(ref, de, ignore, out_png):
    """Referenz abgedunkelt, Abweichung als Farbe darüber (grün = gleich, gelb/rot = abweichend)."""
    base = (ref * 0.35 * 255).astype(np.uint8)
    v = np.clip(de / config.DE_CAP, 0, 1)
    col = cv2.applyColorMap((v * 255).astype(np.uint8), cv2.COLORMAP_TURBO)[..., ::-1]
    a = np.clip(v * 1.5, 0.15, 0.9)[..., None]
    out = (base * (1 - a) + col * a).astype(np.uint8)
    out[ignore] = (out[ignore] * 0.3).astype(np.uint8)
    Image.fromarray(out).save(out_png)


def node_masks(scene, shape, params=None):
    """Masken je Bereich: Gruppen der obersten Ebene + alle Slots."""
    nodes = {n["id"]: n for n in scene["nodes"]}
    def box(n):
        if params and n["id"] in params:
            p = params[n["id"]]
            return [p["x"], p["y"], p["w"], p["h"]]
        return n["box"]
    def top(n):
        while n["parent"] is not None:
            n = nodes[n["parent"]]
        return n
    areas = {}
    for n in scene["nodes"]:
        if n["kind"] == "group" or n["parent"] is not None:
            continue
        areas[n["id"]] = []
    for n in scene["nodes"]:
        if n["kind"] in ("group",):
            continue
        t = top(n)
        areas.setdefault(t["id"], []).append(box(n))
    masks = {k: box_mask(shape, v, pad=2) for k, v in areas.items() if v}
    slots = box_mask(shape, [box(n) for n in scene["nodes"] if n["kind"] == "slot"], pad=0)
    return masks, slots


def _snap(img, box):
    from .measure import snap_edges
    b, ok = snap_edges(img, box, search=4)
    return b if ok else None


def evaluate(ref, fit_img, prev, scene, params, ignore, out, final_is_export=False):
    from .measure import measure_text
    H, W = ref.shape[:2]
    ref_lab = srgb_to_lab(ref)
    de_fit = de_map(ref_lab, fit_img)
    de_exp = de_map(ref_lab, prev)
    valid = ~ignore
    masks, slot_mask = node_masks(scene, ref.shape, params)
    ui_nodes = [n for n in scene["nodes"] if n["kind"] not in ("group", "slot")]
    ui_mask = box_mask(ref.shape, [[params[n["id"]][k] for k in ("x", "y", "w", "h")] for n in ui_nodes], pad=2) & valid & ~slot_mask
    res = {"ui_native": region_stats(de_fit, ui_mask)}
    res["ui_export"] = region_stats(de_exp, ui_mask)
    # "ui" = gewertete UI-Treue: nativ (Messmodus) bzw. Export, wenn die Hybrid-Stufe Bild-Stücke gesetzt hat
    de_ui = de_exp if final_is_export else de_fit
    res["ui"] = res["ui_export"] if final_is_export else res["ui_native"]
    res["ui_source"] = "export (hybrid)" if final_is_export else "native (fit)"
    res["areas"] = {k: region_stats(de_ui, m & valid & ~slot_mask) for k, m in masks.items()}
    res["areas"] = {k: v for k, v in res["areas"].items() if v}
    res["slots_export"] = region_stats(de_exp, slot_mask & valid)
    res["export_full"] = region_stats(de_exp, valid)
    res["background_export"] = region_stats(de_exp, valid & ~box_mask(ref.shape, [n["box"] for n in scene["nodes"] if n["kind"] != "group"], pad=6))
    # Geometrie: Tintenbox der Texte und Kanten der Flächen, Rendering gegen Referenz
    errs = []
    with Image.open(Path(out) / "work" / "plate.png") as _im:
        plate = np.asarray(_im.convert("RGB"), dtype=np.float32) / 255.0
    nodes = {n["id"]: n for n in scene["nodes"]}
    def on_panel(n):
        p = n["parent"]
        while p is not None:
            if nodes[p]["kind"] == "panel":
                return True
            p = nodes[p]["parent"]
        return False
    for n in ui_nodes:
        if n["kind"] == "text":
            a = measure_text(ref, plate, n, on_panel(n)).get("ink")
            b = measure_text(fit_img, plate, n, on_panel(n)).get("ink")
            if a and b:
                errs.append(np.abs(np.array(a) - np.array(b)).mean())
        elif n["kind"] == "panel":
            p = params[n["id"]]
            box = [p["x"], p["y"], p["w"], p["h"]]
            a, b = _snap(ref, box), _snap(fit_img, box)
            if a and b:
                errs.append(np.abs(np.array(a) - np.array(b)).mean())
    res["geometry_px"] = round(float(np.median(errs)) if errs else 99.0, 2)
    res["geometry_px_mean"] = round(float(np.mean(errs)) if errs else 99.0, 2)
    heatmap(ref, de_ui, ignore, Path(out) / "heatmap.png")
    # Vergleichsbild
    with Image.open(Path(out) / "heatmap.png") as _im:
        hm = np.asarray(_im.convert("RGB"))
    tiles = [(ref * 255).astype(np.uint8), (prev * 255).astype(np.uint8), (fit_img * 255).astype(np.uint8), hm]
    small = [np.asarray(Image.fromarray(t).resize((W // 2, H // 2), Image.LANCZOS)) for t in tiles]
    grid = np.vstack([np.hstack(small[:2]), np.hstack(small[2:])])
    Image.fromarray(grid).save(Path(out) / "compare.png")
    return res
