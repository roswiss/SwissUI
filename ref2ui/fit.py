"""Stufe "fit": Render-Diff-Schleife.

Rendern -> mit dem Referenzbild vergleichen (dE je Pixel) -> Parameter nachjustieren -> bis der
Fehler nicht mehr sinkt (config.FIT_MIN_GAIN) oder FIT_MAX_ROUNDS erreicht ist.

Trick für Geschwindigkeit: gleichzeitige Störung. Pro Rendering wird EIN Parametertyp (z. B. "x")
bei ALLEN Bausteinen um +Schritt verändert, im nächsten um -Schritt. Jeder Baustein wird in seinem
eigenen Bereich (ROI) bewertet und übernimmt den besten der drei Werte. So braucht eine Runde nur
drei Renderings pro Parametertyp und Schrittweite statt drei pro Baustein.

Vor der Schleife wählt das Font-Matching die Schrift: alle Kandidaten aus config.FONT_CANDIDATES
werden gerendert, gewinnt der kleinste Fehler über alle Text-Bereiche.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

import numpy as np
from PIL import Image

from . import config
from .build import build_doc
from .imageops import srgb_to_lab, delta_e, box_mask, clip_box

PARAM_STEPS = {
    "x": (4, 2, 1), "y": (4, 2, 1), "w": (4, 2, 1), "h": (4, 2, 1),
    "ts": (4, 2, 1), "T": (0.1, 0.05), "L": (0.2, 0.1, 0.05), "corner": (4, 2), "stroke": (1,), "ratio": (0.02, 0.01),
}
PARAM_LIMITS = {"L": (-0.9, 0.9), "T": (0.0, 0.98), "corner": (0, 400), "stroke": (0, 12), "ratio": (0.0, 1.0), "ts": (6, 200), "w": (2, 4000), "h": (2, 4000)}
# welche Parameter die Schleife je Art verändern darf
KIND_PARAMS = {
    "panel": ("x", "y", "w", "h", "T", "L", "corner", "stroke"),
    "text": ("x", "y", "ts", "stroke", "L"),
    "bar": ("x", "y", "w", "h", "ratio"),
    "divider": ("x", "y", "w", "h", "T"),
}


class Fitter:
    def __init__(self, renderer, workdir: Path, ref_rgb, scene, meas, slots, plate_url, ignore_mask, font):
        self.r = renderer
        self.dir = workdir
        self.ref = ref_rgb
        self.ref_lab = srgb_to_lab(ref_rgb)
        self.scene = scene
        self.meas = meas
        self.slots = slots
        self.plate_url = plate_url
        self.ignore = ignore_mask
        self.font = dict(font)
        self.W, self.H = scene["image"]["width"], scene["image"]["height"]
        self.nodes = [n for n in scene["nodes"] if n["kind"] in KIND_PARAMS]
        self.renders = 0
        self.history = []

    # ---------------------------------------------------------- Rendering + Fehler
    def render(self, params, tag="fit"):
        doc = build_doc(self.scene, self.meas, params, self.slots, self.font, mode="fit", plate_preview=self.plate_url)
        dp = self.dir / f"{tag}.json"
        # eigener Dateiname je Rendering (Windows sperrt frisch gelesene Dateien gelegentlich)
        op = self.dir / f"{tag}-{self.renders % 16:02d}.png"
        dp.write_text(json.dumps(doc), encoding="utf8")
        self.r.render(dp, op, self.W, self.H)
        self.renders += 1
        with Image.open(op) as im:
            img = np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0
        self.last_png = op
        return img

    def de(self, img):
        d = delta_e(self.ref_lab, srgb_to_lab(img))
        d[self.ignore] = 0
        return np.minimum(d, config.DE_CAP)

    def roi(self, p, pad=4):
        return clip_box((p["x"] - pad, p["y"] - pad, p["w"] + 2 * pad, p["h"] + 2 * pad), self.W, self.H)

    def node_losses(self, de, params):
        out = {}
        for n in self.nodes:
            x0, y0, x1, y1 = self.roi(params[n["id"]])
            sub = de[y0:y1, x0:x1]
            out[n["id"]] = float(sub.mean()) / config.DE_CAP if sub.size else 0.0
        return out

    def total(self, de, params):
        m = box_mask(de.shape, [[params[n["id"]][k] for k in ("x", "y", "w", "h")] for n in self.nodes], pad=4) & ~self.ignore
        return float(de[m].mean()) / config.DE_CAP

    # ---------------------------------------------------------- Font-Matching
    def match_font(self, params):
        texts = [n for n in self.nodes if n["kind"] == "text"]
        tm = box_mask((self.H, self.W), [[params[n["id"]][k] for k in ("x", "y", "w", "h")] for n in texts], pad=4) & ~self.ignore
        results = []
        for fam in config.FONT_CANDIDATES:
            for wt in config.FONT_WEIGHTS.get(fam, ["Regular"]):
                self.font = {"family": fam, "weight": wt}
                de = self.de(self.render(params, "font"))
                results.append((float(de[tm].mean()), fam, wt))
        results.sort()
        best = results[0]
        self.font = {"family": best[1], "weight": best[2]}
        return self.font, [{"family": f, "weight": w, "mean_de": round(e, 2)} for e, f, w in results]

    # ---------------------------------------------------------- Schleife
    def run(self, params, kinds=None, rounds=None, log=print):
        rng = random.Random(config.FIT_SEED)
        params = json.loads(json.dumps(params))
        img = self.render(params)
        de = self.de(img)
        cur_total = self.total(de, params)
        start_total = cur_total
        names = list(PARAM_STEPS)
        for rnd in range(rounds or config.FIT_MAX_ROUNDS):
            order = names[:]
            rng.shuffle(order)
            before = cur_total
            for pn in order:
                for step in PARAM_STEPS[pn]:
                    targets = [n for n in self.nodes if pn in KIND_PARAMS[n["kind"]] and (kinds is None or n["kind"] in kinds)
                               and pn in params[n["id"]]]
                    if not targets:
                        continue
                    base_l = self.node_losses(de, params)
                    cand = {}
                    for sgn in (+1, -1):
                        trial = json.loads(json.dumps(params))
                        for n in targets:
                            trial[n["id"]][pn] = self._clamp(pn, trial[n["id"]][pn] + sgn * step)
                        tde = self.de(self.render(trial))
                        cand[sgn] = (trial, self.node_losses(tde, trial))
                    changed = 0
                    for n in targets:
                        i = n["id"]
                        best_s, best_l = 0, base_l[i]
                        for sgn in (+1, -1):
                            l = cand[sgn][1][i]
                            if l < best_l - 1e-5:
                                best_s, best_l = sgn, l
                        if best_s:
                            params[i][pn] = cand[best_s][0][i][pn]
                            changed += 1
                    if changed:
                        de = self.de(self.render(params))
                        cur_total = self.total(de, params)
            gain = before - cur_total
            self.history.append({"round": rnd + 1, "loss": round(cur_total, 5), "renders": self.renders})
            log(f"  Runde {rnd + 1}: Fehler {cur_total:.4f} (Gewinn {gain:.4f}, {self.renders} Renderings)")
            if gain < config.FIT_MIN_GAIN:
                break
        return params, {"start": round(start_total, 5), "end": round(cur_total, 5), "history": self.history}

    @staticmethod
    def _clamp(pn, v):
        lo, hi = PARAM_LIMITS.get(pn, (-1e9, 1e9))
        v = min(hi, max(lo, v))
        return round(v, 3) if isinstance(v, float) else v
