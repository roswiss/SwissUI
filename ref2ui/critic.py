"""Stufe "critic": feste Prüfliste auf Messwerten und Score (kein freies Urteil, deterministisch).

Ein frei formulierender Visual-Critic (Modell) ist optional und ändert nichts am Dokument; er kann
nur Befunde ergänzen. Die Prüfliste hier entscheidet, was als Problem gilt.
"""
from __future__ import annotations

from . import config


def review(scene, meas, params, score, effects, manifest):
    f = []

    def add(sev, node, msg):
        f.append({"severity": sev, "node": node, "message": msg})

    for k, v in (score.get("areas") or {}).items():
        if v["fidelity"] < config.GATE["ui_fidelity"]:
            add("warn", k, f"Bereich {k}: nur {v['fidelity']:.0%} gleiche Pixel (mittleres dE {v['mean_de']})")
    for n in scene["nodes"]:
        m = meas.get(n["id"], {})
        if n["kind"] == "text" and not m.get("ink"):
            add("error", n["id"], "Text im Bild nicht gefunden (Box der Szene falsch?)")
        if n["kind"] == "panel" and params[n["id"]].get("T", 0) >= 0.95:
            add("info", n["id"], "Fläche fast unsichtbar (Transparenz >= 0.95), evtl. überflüssig")
        if n["kind"] == "slot" and n.get("protected"):
            add("info", n["id"], "Geschützte Figur/Marke: Ersatzbild, nie Ausschnitt; eigenes Motiv nötig")
    font = (score.get("font") or {})
    if score["geometry_px"] > config.GATE["geometry_px"]:
        add("warn", None, f"Geometrie im Median {score['geometry_px']} px daneben (Gate {config.GATE['geometry_px']} px)")
    for e in effects:
        s = e["summary"]
        add("info", s["node"], f"{s['kind']} gebacken (Sigma {s['sigma']} px, Alpha {s['alpha']})")
    gen = [m for m in manifest if m["method"].startswith("placeholder")]
    if gen:
        add("todo", None, f"{len(gen)} Bild-Slots mit Platzhalter: mit eigenem Bild oder Generator füllen (assets/slots.json)")
    return f
