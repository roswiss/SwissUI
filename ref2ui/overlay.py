"""Teil der Stufe "fit": durchscheinende Overlays (Tooltips, Popups) über anderer UI messen.

Die Hintergrund-Platte kennt nur den Szenen-Hintergrund. Liegt ein Panel über anderen UI-Bausteinen,
ist die Mischung  beobachtet = (1-T)·C(y) + T·darunter  nur mit dem echten "darunter" lösbar.
Ablauf, fest:
  1. Pixelpaare quer zu jeder Overlay-Kante: aussen (3 px) = darunter, innen (hinter Kontur) = Mischung.
     (Die UI darunter ist im Referenzbild selbst schon abgedunkelt, deshalb nicht gegen ein Rendering messen.)
  2. Lineare Regression je Kante und Kanal  innen = a_kante + T·aussen,  T gemeinsam, robust (2 Durchgänge).
  3. Nur übernehmen, wenn "darunter" genug Struktur hat und T plausibel ist.
     Füllung oben/unten = a_oben / (1-T) bzw. a_unten / (1-T) -> vertikaler Verlauf.
Für Slot-Ausschnitte unter dem Overlay wird die Mischung rückgerechnet (darunter = (beob - (1-T)·C) / T).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from .imageops import clip_box, hex_of
from .slots import draw_order


def overlay_candidates(scene):
    """Panels, unter denen früher gezeichnete, fremde UI-Bausteine liegen."""
    order = draw_order(scene)
    pos = {nid: i for i, nid in enumerate(order)}
    nodes = {n["id"]: n for n in scene["nodes"]}
    out = []
    for n in scene["nodes"]:
        if n["kind"] != "panel":
            continue
        sub = _subtree(scene, n["id"])
        bx = n["box"]
        under = [m for m in scene["nodes"] if m["id"] not in sub and m["kind"] not in ("group",)
                 and pos.get(m["id"], 1e9) < pos[n["id"]] and _overlap(bx, m["box"]) > 0.02 * bx[2] * bx[3]
                 and not _is_ancestor(m["id"], n["id"], nodes)]
        if len(under) >= 2:
            out.append(n["id"])
    return out


def measure(fitter, scene, meas, params, renderer_dir: Path = None, log=print):
    """Misst T und Füllung der Overlays über Pixelpaare an der Overlay-Kante: aussen = darunter,
    innen = Mischung. Je Kante  innen_k = a_kante,k + T·aussen_k  (T gemeinsam). Ändert meas/params in place."""
    ref = fitter.ref
    H, W = ref.shape[:2]
    res = {}
    for oid in overlay_candidates(scene):
        p = params[oid]
        x, y, w, h = [int(round(v)) for v in (p["x"], p["y"], p["w"], p["h"])]
        r = int(p.get("corner", 0)) + 3
        din = 3 + int(p.get("stroke", 0)) + 2   # Abstand innen (hinter Kontur und Kantenglättung)
        dout = 3                                 # Abstand aussen
        sub = _subtree(scene, oid)
        block = np.zeros((H, W), bool)
        for n in scene["nodes"]:
            if n["id"] in sub and n["id"] != oid:
                bx0, by0, bx1, by1 = clip_box(n["box"], W, H)
                block[max(0, by0 - 2):by1 + 2, max(0, bx0 - 2):bx1 + 2] = True
        block |= fitter.ignore
        pairs = {"top": [], "bottom": [], "left": [], "right": []}
        for xx in range(x + r, x + w - r):
            pairs["top"].append(((y + din, xx), (y - dout, xx)))
            pairs["bottom"].append(((y + h - 1 - din, xx), (y + h - 1 + dout, xx)))
        for yy in range(y + r, y + h - r):
            pairs["left"].append(((yy, x + din), (yy, x - dout)))
            pairs["right"].append(((yy, x + w - 1 - din), (yy, x + w - 1 + dout)))
        rows, obs, edge_idx = [], [], []
        edges = [e for e in pairs]
        for ei, e in enumerate(edges):
            for (iy, ix), (oy, ox) in pairs[e]:
                if not (0 <= oy < H and 0 <= ox < W and 0 <= iy < H and 0 <= ix < W):
                    continue
                if block[iy, ix] or block[oy, ox]:
                    continue
                rows.append(ref[oy, ox]); obs.append(ref[iy, ix]); edge_idx.append(ei)
        if len(rows) < 60:
            res[oid] = {"applied": False, "reason": "zu wenige Kantenpaare"}
            continue
        U, O, E = np.array(rows), np.array(obs), np.array(edge_idx)
        if U.std(0).mean() < 0.03:
            res[oid] = {"applied": False, "reason": "darunter zu einheitlich"}
            continue
        used = sorted(set(E.tolist()))
        n = len(U)
        A = np.zeros((3 * n, 3 * len(used) + 1), np.float32)
        bvec = np.zeros(3 * n, np.float32)
        for k in range(3):
            for j, ei in enumerate(used):
                A[k * n:(k + 1) * n, 3 * j + k] = (E == ei)
            A[k * n:(k + 1) * n, -1] = U[:, k]
            bvec[k * n:(k + 1) * n] = O[:, k]
        # robust: zweimal lösen, Ausreisser (Kanten von Elementen darunter) beim zweiten Mal weglassen
        keep = np.ones(3 * n, bool)
        for _ in range(2):
            sol, *_ = np.linalg.lstsq(A[keep], bvec[keep], rcond=None)
            resid = np.abs(A @ sol - bvec).reshape(3, n).max(0)
            keep = np.tile(resid < np.percentile(resid, 80), 3)
        T = float(sol[-1])
        if not (0.05 <= T <= 0.9):
            res[oid] = {"applied": False, "reason": f"T={T:.2f} unplausibel"}
            continue
        C = {edges[ei]: np.clip(sol[3 * j:3 * j + 3] / (1 - T), 0, 1) for j, ei in enumerate(used)}
        side = [C[e] for e in ("left", "right") if e in C]
        mid = np.mean(side, 0) if side else None
        c_top = C.get("top", mid if mid is not None else C.get("bottom"))
        c_bot = C.get("bottom", mid if mid is not None else c_top)
        # Transparenz je Zeile aus den Seitenkanten: erkennt Ausblenden nach unten (keine harte Unterkante)
        Cc = c_top
        rows_y0 = y
        prof = []
        for yy in range(y, min(H, y + h + 100)):
            vals = []
            for xi, xo in ((x + din, x - dout), (x + w - 1 - din, x + w - 1 + dout)):
                if not (0 <= xo < W and 0 <= xi < W) or fitter.ignore[yy, xo] or fitter.ignore[yy, xi]:
                    continue
                if yy < y + r or (yy < y + h and block[yy, xi]):
                    continue
                d = ref[yy, xo] - Cc
                ok = np.abs(d) > 0.08
                if ok.sum() >= 2:
                    vals.append(float(np.median(((ref[yy, xi] - Cc) / np.where(ok, d, 1))[ok])))
            prof.append(np.median(vals) if vals else np.nan)
        prof = np.array(prof, float)
        sm = np.array([np.nanmedian(prof[max(0, i - 4):i + 5]) if np.isfinite(prof[max(0, i - 4):i + 5]).any() else np.nan
                       for i in range(len(prof))])
        sm = np.where(np.isfinite(sm), sm, T)
        fade = None
        hi = np.nonzero(sm > T + 0.25)[0]
        hi = hi[hi > 0.3 * h]   # oben stören Ecken und Kinder; Ausblenden beginnt frühestens im unteren Teil
        if len(hi):
            # Ende des Overlays: erste Zeile, ab der es praktisch unsichtbar ist
            end = next((i for i in range(hi[0], len(sm)) if sm[i] >= 0.96), len(sm) - 1)
            h_new = int(end + 1)
            # Modell: T konstant bis zur Zeile s, dann linear bis 1 am Ende; s per robustem Abgleich (Median-Fehler)
            ii = np.arange(h_new)
            fin = np.isfinite(prof[:h_new]) & (ii > 0.3 * h)
            best = (1e9, int(0.5 * h_new))
            for s0 in range(int(0.3 * h), end - 2):
                model = np.where(ii < s0, T, T + (1 - T) * (ii - s0) / max(1, end - s0))
                e = float(np.median(np.abs(model[fin] - prof[:h_new][fin]))) if fin.any() else 0
                best = min(best, (e, s0))
            s0 = best[1]
            Tr = np.where(ii < s0, T, T + (1 - T) * (ii - s0) / max(1, end - s0))
            ts = s0 / max(1, h_new - 1)
            kps = [(0.0, round(T, 3)), (round(ts, 3), round(T, 3)), (1.0, 0.98)]
            fade = {"direction": "down", "keypoints": kps}
            h = h_new
            T_rows = Tr.tolist()
        else:
            T_rows = [T] * h
        mo = meas.setdefault(oid, {})
        mo["fill"] = hex_of(Cc)
        mo.pop("gradient", None)
        if fade:
            mo["fade"] = fade
            mo["transparency"] = 0.0
            mo["box"] = [p["x"], p["y"], p["w"], h]
            params[oid]["T"] = 0.0
            params[oid]["h"] = h
        else:
            mo["transparency"] = round(T, 3)
            params[oid]["T"] = round(T, 3)
        params[oid]["L"] = 0.0
        res[oid] = {"applied": True, "T": round(T, 3), "c0": hex_of(Cc), "c1": hex_of(Cc), "fade": fade,
                    "box": [p["x"], p["y"], p["w"], h], "rows_y0": rows_y0, "T_rows": [round(v, 3) for v in T_rows],
                    "pairs": int(n), "edges": [edges[e] for e in used]}
        log(f"[overlay] {oid}: T={T:.2f}, Füllung {hex_of(Cc)}, " +
            (f"blendet nach unten aus, Höhe {h}px" if fade else "ohne Ausblenden") + f" ({n} Kantenpaare)")
    return res


def unmix(crop, box_xy, overlays, alpha):
    """Ausschnitt unter einem gemessenen Overlay entmischen: darunter = (beob - (1-T(y))·C) / T(y)."""
    h, w = crop.shape[:2]
    out = crop.astype(np.float32) / 255.0
    ox, oy = box_xy
    for info in overlays.values():
        if not info.get("applied"):
            continue
        bx, by, bw, bh = info["box"]
        x0, x1 = max(0, int(bx) - ox), min(w, int(bx + bw) - ox)
        if x1 <= x0:
            continue
        C = np.array([int(info["c0"][i:i + 2], 16) / 255 for i in (1, 3, 5)], np.float32)
        Tr = info.get("T_rows") or [info["T"]] * int(bh)
        for i, T in enumerate(Tr):
            yy = int(info.get("rows_y0", by)) + i - oy
            if not (0 <= yy < h) or T >= 0.97:
                continue
            out[yy, x0:x1] = np.clip((out[yy, x0:x1] - (1 - T) * C) / T, 0, 1)
            alpha[yy, x0:x1] = 255
    return (out * 255).astype(np.uint8), alpha


def _subtree(scene, root):
    out, stack = set(), [root]
    while stack:
        c = stack.pop()
        out.add(c)
        stack.extend(m["id"] for m in scene["nodes"] if m["parent"] == c)
    return out


def _is_ancestor(a, b, nodes):
    p = nodes[b]["parent"]
    while p is not None:
        if p == a:
            return True
        p = nodes[p]["parent"]
    return False


def _overlap(a, b):
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    return max(0, x1 - x0) * max(0, y1 - y0)


def remeasure_under(ref, plate, scene, meas, params, overlays):
    """Bausteine unter einem gemessenen Overlay auf dem entmischten Referenzbild neu messen
    (sonst wären ihre Farben schon abgedunkelt und würden im Nachbau doppelt abgedunkelt)."""
    from . import measure as M, build as B
    ok = {k: v for k, v in overlays.items() if v.get("applied")}
    if not ok:
        return []
    u8 = (np.clip(ref, 0, 1) * 255).astype(np.uint8)
    alpha = np.zeros(u8.shape[:2], np.uint8)
    un, _ = unmix(u8, (0, 0), ok, alpha)
    ref_u = un.astype(np.float32) / 255.0
    inside = set()
    for oid in ok:
        inside |= _subtree(scene, oid)
    affected = [n["id"] for n in scene["nodes"] if n["id"] not in inside and n["kind"] not in ("group", "slot")
                and any(_overlap(n["box"], ok[o]["box"]) > 0 for o in ok)]
    if not affected:
        return []
    mu = M.measure_all(ref_u, plate, scene)
    init = B.initial_params(scene, mu)
    for nid in affected:
        meas[nid] = mu[nid]
        params[nid] = init[nid]
    return affected
