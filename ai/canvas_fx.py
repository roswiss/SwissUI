"""Shared, bounded Studio effect settings for canvas transactions and MCP."""
import json
import re
from pathlib import Path

from rui_canvas import KINDS, canvas_meta, locate, num, require, set_canvas_meta

CATALOG = json.loads((Path(__file__).resolve().parents[1] / "app/src/canvas/studioFx.json").read_bytes())
FRAME = {"ms": (0, 120000), "x": (-16384, 16384), "y": (-16384, 16384),
         "scale": (0, 20), "rotation": (-3600, 3600), "opacity": (0, 1)}


def catalog():
    return {"ok": True, "effects": CATALOG, "frameRanges": FRAME,
            "usage": "rui_canvas op fx, id, kind, value. Felder ergänzen einander, null löscht diesen Effekt. "
                     "2–100 Keyframes ab ms 0, steigende Zeit, fehlende Werte neutral. "
                     "curve = [x1,y1,x2,y2]. Diagrammwerte 0 bis max, labels optional. "
                     "Vorschau im Canvas und in rui_measure (fxTimeMs). Roblox-Laufzeit im Export. Eigene Modelle über rui_model_import."}


def validate(kind, value):
    fields = CATALOG[kind]["fields"]
    mesh = None
    if kind == "model" and isinstance(value, dict):
        value = value.copy()
        mesh = value.pop("mesh", None)
    require(isinstance(value, dict) and value.keys() <= fields.keys(), f"Ungültige Felder für {kind}")
    result = {key: value.get(key, spec["default"]) for key, spec in fields.items()}
    for key, current in result.items():
        spec = fields[key]
        if key=="animationId":
            require(isinstance(current,str) and (not current or re.fullmatch(r"rbxassetid://[1-9][0-9]{0,18}",current)),
                    "AnimationId als rbxassetid:// mit Ziffern angeben")
        elif "choices" in spec:
            require(current in spec["choices"], f"{key}: {spec['choices']}")
        elif "min" in spec:
            require(spec["min"] <= num(current) <= spec["max"], f"{key}: {spec['min']} bis {spec['max']}")
            if spec["step"] == 1:
                require(int(current) == current, f"{key}: Ganzzahl erwartet")
        elif isinstance(spec["default"], bool):
            require(type(current) is bool, f"{key}: true oder false erwartet")
        elif isinstance(spec["default"], str):
            require(isinstance(current, str) and re.fullmatch(r"#[a-fA-F0-9]{6}", current), f"{key}: #RRGGBB erwartet")
        else:
            require(isinstance(current, list), f"{key}: Liste erwartet")
    if kind == "model" and result["model"] == "custom":
        import canvas_model
        result["mesh"] = canvas_model.validate(mesh)
        clips=mesh.get("rig",{}).get("clips",[])
        require(result["clip"] < max(1,len(clips)), "Clipindex ausserhalb des Modells")
        if result["animationId"]:
            require(clips and mesh["rig"].get("bind"),"Für AnimationId wird ein Clip mit Bindepose benötigt")
        if clips:
            require(result["startMs"]<=clips[result["clip"]]["duration"], "Startzeit nach dem Clipende")
    elif kind=="model":
        result.update(clip=0,startMs=0,animationId="")
    if kind == "timeline":
        frames, curve = result["frames"], result["curve"]
        require(2 <= len(frames) <= 100, "2–100 Keyframes erwartet")
        last = -1
        for frame in frames:
            require(isinstance(frame, dict) and "ms" in frame and frame.keys() <= FRAME.keys(), "Ungültiger Keyframe")
            for k, v in frame.items():
                require(FRAME[k][0] <= num(v) <= FRAME[k][1], f"Keyframe: {k} ausserhalb des Bereichs")
            require(int(frame["ms"]) == frame["ms"] and frame["ms"] > last and (last >= 0 or frame["ms"] == 0),
                    "Zeit in ganzen ms ab 0 aufsteigend angeben")
            last = frame["ms"]
        require(len(curve) == 4 and all((0 <= num(v) <= 1 if i % 2 == 0 else -4 <= num(v) <= 4)
                                        for i, v in enumerate(curve)), "Bézierkurve [x1,y1,x2,y2], x 0–1, y ±4")
    elif kind == "chart":
        vals, labels = result["values"], result["labels"]
        require((2 if result["type"] == "line" else 1) <= len(vals) <= 96
                and all(0 <= num(v) <= result["max"] for v in vals), "Diagrammwerte ausserhalb des Bereichs")
        require((not labels or len(labels) == len(vals)) and all(isinstance(s, str) and len(s) <= 48 for s in labels),
                "Pro Wert eine Beschriftung mit maximal 48 Zeichen angeben oder Liste leeren")
    return result


def apply(doc, op):
    key, kind = op.get("id"), op.get("kind")
    n, _ = locate(doc, key)
    require(kind in CATALOG and "value" in op, "Effekt mit kind und value angeben, siehe rui_fx")
    require(n.get("className") in KINDS.values() and (n["className"] != "ScreenGui" or kind == "sound"),
            "Eine sichtbare Ebene auswählen. ScreenGui unterstützt nur Klang.")
    effects = dict(canvas_meta(doc, "fx").get(key, {}))
    if op["value"] is None:
        effects.pop(kind, None)
    else:
        require(isinstance(op["value"], dict), "Effekt als Objekt oder null angeben")
        previous=effects.get(kind,{})
        value={**previous,**op["value"]}
        if kind=="model" and "animationId" not in op["value"] and (
                "mesh" in op["value"] or value.get("clip")!=previous.get("clip")):
            value.pop("animationId",None)
        if kind=="model" and "materialMaps" in value:
            import canvas_model
            patch=value.pop("materialMaps")
            require(previous.get("model")=="custom" and "mesh" not in op["value"]
                    and isinstance(patch,dict) and patch.keys()<=canvas_model.PBR_KEYS-{"orm"},
                    "Karten nur für ein vorhandenes importiertes Modell ändern")
            mesh=dict(previous["mesh"])
            maps={**mesh.pop("pbr",{}),**patch}
            maps={k:v for k,v in maps.items() if v is not None}
            if maps:
                mesh["pbr"]=maps
            value["mesh"]=mesh
        effects[kind]=validate(kind,value)
    set_canvas_meta(doc, "fx", key, effects or None)
