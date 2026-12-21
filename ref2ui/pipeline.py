"""Der feste Ablauf "Bild rein, Roblox-UI raus". Einziger Einstiegspunkt für CLI und MCP-Tool.

Stufen (config.STAGES), immer in dieser Reihenfolge:
  normalize -> vision -> measure -> build -> fit -> effects -> slots -> score -> critic -> report

Ausgabe in <out>/:
  ui.json            Roblox-UI-Dokument (Schema v2), Slots mit Ersatzbildern
  assets/            Ersatzbilder, Hintergrund, gebackene Effekte, slots.json (Manifest für Generatoren)
  preview.png        Browser-Rendering des Exports
  fit.png            Rendering im Messmodus (UI über Messhintergrund + Referenz-Ausschnitten)
  heatmap.png        Abweichung je Pixel (Messmodus)
  compare.png        Referenz | Export | Heatmap nebeneinander
  report.json/.md    Treue je Bereich, Gate-Ergebnis, Font-Matching, Fit-Verlauf, Critic-Befunde
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import numpy as np
from PIL import Image

from . import config, vision, measure, build, fit, slots as slotmod, score, effects, critic, report, hybrid, overlay
from .imageops import to_float, box_mask, background_plate
from .render import Renderer


def normalize(image_path: Path, out: Path):
    im = Image.open(image_path).convert("RGB")
    w, h = im.size
    W = config.TARGET_WIDTH
    H = int(round(h * W / w))
    im = im.resize((W, H), Image.LANCZOS) if (w, h) != (W, H) else im
    p = out / "reference.png"
    im.save(p)
    return im, p


def run(image: str, out: str, vision_file: str | None = None, own_assets: bool = False,
        refresh_vision: bool = False, rounds: int | None = None, log=print, thread: str | None = None) -> dict:
    """Wie _run, meldet dabei per Live-Heartbeat (.rui-live/) an die Web-App, welches Dokument entsteht."""
    import os
    from .live import Live
    outp = Path(out).resolve()
    live = Live(thread or os.environ.get("RUI_THREAD") or f"Referenz-Nachbau {Path(image).stem}", outp / "ui.json")
    live.beat("Start: Bild normalisieren", force=True)

    def llog(msg):
        log(msg)
        live.beat(str(msg).strip())
    try:
        res = _run(image, out, vision_file, own_assets, refresh_vision, rounds, llog)
    except BaseException as e:
        live.done(f"abgebrochen: {type(e).__name__}")
        raise
    g = res["gate"]
    live.done(f"fertig, UI-Treue {res['stages']['score']['ui']['fidelity'] * 100:.1f} %, Gate "
              f"{'bestanden' if g['passed'] else 'nicht bestanden'}")
    return res


def _run(image: str, out: str, vision_file: str | None = None, own_assets: bool = False,
        refresh_vision: bool = False, rounds: int | None = None, log=print) -> dict:
    t0 = time.time()
    out = Path(out).resolve()
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    (out / "assets").mkdir(exist_ok=True)
    stages = {}

    # 1 normalize
    im, ref_png = normalize(Path(image), out)
    ref = to_float(im)
    H, W = ref.shape[:2]
    stages["normalize"] = {"size": [W, H]}
    log(f"[normalize] {W}x{H}")

    # 2 vision (Cache pro Bild-Hash)
    png = vision.png_bytes_of(im)
    scene, src = vision.load_scene(png, W, H, vision_file, refresh_vision)
    (work / "scene.json").write_text(json.dumps(scene, indent=1, ensure_ascii=False), encoding="utf8")
    stages["vision"] = {"source": src, "nodes": len(scene["nodes"]), "hash": vision.image_hash(png)}
    log(f"[vision] {len(scene['nodes'])} Bausteine aus {src}")

    # 3 measure (Hintergrund-Platte nur intern)
    ui = box_mask(ref.shape, [n["box"] for n in scene["nodes"] if n["kind"] != "group"], pad=2)
    ignore = box_mask(ref.shape, [i["box"] for i in scene["ignore"]])
    plate = background_plate(ref, ui, ignore)
    plate_p = work / "plate.png"
    Image.fromarray((plate * 255).astype(np.uint8)).save(plate_p)
    meas = measure.measure_all(ref, plate, scene)
    (work / "measure.json").write_text(json.dumps(meas, indent=1), encoding="utf8")
    log(f"[measure] {len(meas)} Bausteine gemessen")

    # 4 build (Startwerte)
    params = build.initial_params(scene, meas)
    fit_slots = slotmod.fit_assets(ref, scene, work / "slots")

    renderer = Renderer("")
    try:
        fitter = fit.Fitter(renderer, work, ref, scene, meas, fit_slots, slotmod.file_url(plate_p), ignore,
                            {"family": scene.get("font_family", "FredokaOne"), "weight": "Regular"})
        # 5 fit: Schrift wählen, dann Schleife. Ergebnis ist deterministisch und wird je
        # (Szene, Messung, Runden, Version) im Arbeitsordner gecacht.
        import hashlib
        key = hashlib.sha256(json.dumps([scene, meas, rounds, config.VERSION, config.FIT_SEED], sort_keys=True).encode()).hexdigest()
        cache_p = work / "fit-cache.json"
        cached = json.loads(cache_p.read_text(encoding="utf8")) if cache_p.exists() else None
        if cached and cached.get("key") == key:
            params, fit_info = cached["params"], cached["fit_info"]
            font, font_table = fit_info["font"], fit_info["font_candidates"]
            fitter.font = font
            meas.update(cached.get("meas_overlay", {}))
            if any(v.get("applied") for v in fit_info.get("overlays", {}).values()):
                fitter.slots = slotmod.fit_assets(ref, scene, work / "slots", overlays=fit_info["overlays"])
            log(f"[fit] aus Cache, Schrift: {font['family']} {font['weight']}")
        else:
            font, font_table = fitter.match_font(params)
            log(f"[fit] Schrift: {font['family']} {font['weight']}")
            # durchscheinende Overlays gegen die UI darunter messen, Slot-Ausschnitte darunter entmischen
            ov = overlay.measure(fitter, scene, meas, params, work, log=log)
            under = []
            if any(v.get("applied") for v in ov.values()):
                fitter.slots = slotmod.fit_assets(ref, scene, work / "slots", overlays=ov)
                under = overlay.remeasure_under(ref, plate, scene, meas, params, ov)
                log(f"[overlay] {len(under)} Bausteine darunter entmischt neu gemessen")
            params, fit_info = fitter.run(params, rounds=rounds, log=log)
            fit_info["overlays"] = ov
            fit_info["font"] = font
            fit_info["font_candidates"] = font_table
            cache_p.write_text(json.dumps({"key": key, "params": params, "fit_info": fit_info,
                                           "meas_overlay": {k: meas[k] for k in [k for k, v in fit_info["overlays"].items() if v.get("applied")] + under}}), encoding="utf8")
        stages["fit"] = fit_info
        (work / "params.json").write_text(json.dumps(params, indent=1), encoding="utf8")

        # Messmodus-Rendering + Score
        fit_img = fitter.render(params, "fit-final")
        shutil.copy(fitter.last_png, out / "fit.png")

        # 6 effects: Glows/Schatten messen, als UIShadow oder gebackenes Sprite
        eff = effects.detect_and_bake(ref, plate, scene, params, out / "assets")
        stages["effects"] = {"count": len(eff), "items": [e["summary"] for e in eff]}
        log(f"[effects] {len(eff)} Effekte")

        # 7 slots: Ersatzbilder / Ausschnitte, Hintergrund, Manifest
        exp_slots, manifest = slotmod.export_assets(ref, plate, scene, meas, params, out / "assets", own_assets)
        exp_slots["__effects__"] = eff
        stages["slots"] = {"count": len(manifest), "own_assets": own_assets,
                           "methods": sorted({m["method"] for m in manifest})}
        doc = build.build_doc(scene, meas, params, exp_slots, font, mode="export", name=_gui_name(Path(image)))
        (out / "ui.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf8")
        prev_doc = work / "preview-doc.json"
        prev_doc.write_text(json.dumps(doc), encoding="utf8")
        renderer.render(prev_doc, out / "preview.png", W, H)
        with Image.open(out / "preview.png") as _im:
            prev = to_float(_im)

        # 8 hybrid: nur eigene Grafik, Bausteine unter HYBRID_MIN als Bild-Stück
        raster, hy = hybrid.apply(ref, prev, scene, params, out / "assets", own_assets)
        stages["hybrid"] = hy
        if raster:
            exp_slots["__raster__"] = raster
            doc = build.build_doc(scene, meas, params, exp_slots, font, mode="export", name=_gui_name(Path(image)))
            (out / "ui.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf8")
            prev_doc.write_text(json.dumps(doc), encoding="utf8")
            renderer.render(prev_doc, out / "preview.png", W, H)
            with Image.open(out / "preview.png") as _im:
                prev = to_float(_im)
            log(f"[hybrid] {len(raster)} von {hy['total']} Bausteinen als Bild-Stück")

        # 9 score
        sc = score.evaluate(ref, fit_img, prev, scene, params, ignore, out, final_is_export=bool(raster))
        stages["score"] = sc
        log(f"[score] UI-Treue {sc['ui']['fidelity']:.3f}, Gesamtbild (Export) {sc['export_full']['fidelity']:.3f}")

        # 10 critic: feste Prüfliste auf den Messwerten (kein freies Urteil)
        stages["critic"] = critic.review(scene, meas, params, sc, eff, manifest)
        log(f"[critic] {len(stages['critic'])} Befunde")
    finally:
        renderer.close()

    # 11 report + Gate
    gate = {
        "ui_fidelity": stages["score"]["ui"]["fidelity"] >= config.GATE["ui_fidelity"],
        "geometry_px": stages["score"]["geometry_px"] <= config.GATE["geometry_px"],
    }
    result = {"version": config.VERSION, "image": str(image), "out": str(out), "seconds": round(time.time() - t0, 1),
              "renders": fitter.renders, "gate": {"passed": all(gate.values()), **gate, "thresholds": config.GATE},
              "stages": stages}
    (out / "report.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf8")
    report.write_markdown(result, out / "report.md")
    log(f"[report] Gate {'bestanden' if result['gate']['passed'] else 'NICHT bestanden'} -> {out / 'report.md'}")
    return result


def _gui_name(p: Path) -> str:
    base = "".join(ch for ch in p.stem.title() if ch.isalnum()) or "Ref"
    return (base if base[0].isalpha() else "Ref" + base)[:40] + "UI"
