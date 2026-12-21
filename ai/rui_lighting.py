"""Plan native lighting and material edits with an exact, revision-bound Canvas dry run."""
import copy
import json
import math

import canvas_paints as paints
import canvas_workbook as workbook
import rui_canvas as canvas
import rui_core as core

SHADOWS = ("soft", "hard", "studio", "floating", "glow", "neon", "inset")
MATERIALS = ("matte", "satin", "metal", "gold", "glass", "holographic", "porcelain")
MODES = ("auto", "native", "stack")
MAX_LAYERS = 64
COMMON = {
    "path": {"type": "string", "description": "Vorhandenes SwissUI-Dokument"},
    "ids": {"type": "array", "items": {"type": "string", "minLength": 1}, "uniqueItems": True,
            "minItems": 1, "maxItems": MAX_LAYERS, "description": "Ziel-Ebenen auf derselben Seite"},
    "pageId": {"type": "string", "default": workbook.MAIN},
    "revision": {"type": "string", "pattern": "^[0-9a-f]{64}$", "description": "Aus rui_inspect"},
    "angle": {"type": "number", "minimum": -3600, "maximum": 3600, "default": 225,
              "description": "Richtung zur Lichtquelle in Grad. 0 rechts, 90 unten, 225 links oben."},
    "color": {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$",
              "description": "Schattenfarbe, Leuchtfarbe oder Grundton des Materials"},
    "intensity": {"type": "number", "minimum": 0, "maximum": 2, "default": 1},
    "mode": {"type": "string", "enum": list(MODES), "default": "auto",
             "description": "auto kombiniert native Basis und Vorschau, native begrenzt den Plan auf Roblox, stack erhält die Basis."},
    "replaceNative": {"type": "boolean", "default": False,
                      "description": "Bestehenden nativen Schatten bzw. Verlauf ausdrücklich ersetzen. Bindungen bleiben geschützt."}
}
LIGHT = {
    "distance": {"type": "number", "minimum": 0, "maximum": 128, "default": 10,
                 "description": "Schattenversatz bei Höhe 1 bzw. Radiusbasis für Glow"},
    "heights": {"type": "object", "maxProperties": MAX_LAYERS,
                "additionalProperties": {"type": "number", "minimum": 0, "maximum": 8},
                "description": "Relative Höhe je ID. 0 liegt auf, 1 entspricht distance."},
}
MATERIAL = {
    "roughness": {"type": "number", "minimum": 0, "maximum": 1,
                  "description": "0 für scharfe, 1 für weichere und schwächere Reflexe"},
}


def _tool(name, description, presets, options):
    props = {**COMMON, "preset": {"type": "string", "enum": list(presets), "default": presets[0]}, **options}
    return {"name": name, "description": description + " Prüft ohne Speichern. Zum Anwenden canvas an rui_canvas übergeben.",
            "inputSchema": {"type": "object", "properties": props, "required": ["path", "ids"],
                            "additionalProperties": False}}


TOOLS = [
    _tool("rui_lighting", "Gemeinsames Licht mit relativen Höhen, Schatten, Innenkanten und Leuchten.", SHADOWS, LIGHT),
    _tool("rui_material", "Material aus gerichteten Verläufen und optionalen Glanz- und Glaseffekten.", MATERIALS, MATERIAL),
]


def _check_args(name, args):
    light = name == "rui_lighting"
    canvas.require(name in ("rui_lighting", "rui_material"), "Unbekanntes Lichtwerkzeug")
    paints.fields(args, (*COMMON, "preset", *(LIGHT if light else MATERIAL)), name)
    ids = args.get("ids")
    canvas.require(isinstance(ids, list) and 1 <= len(ids) <= MAX_LAYERS and
                   all(isinstance(i, str) and i.strip() for i in ids) and len(set(ids)) == len(ids),
                   f"1 bis {MAX_LAYERS} verschiedene Ebenen-IDs angeben")
    presets = SHADOWS if light else MATERIALS
    canvas.require(args.get("preset", presets[0]) in presets, "preset muss eines von " + ", ".join(presets) + " sein")
    canvas.require(args.get("mode", "auto") in MODES, "mode als auto, native oder stack")
    paints.boolean(args.get("replaceNative", False), "replaceNative")
    canvas.require(not (args.get("replaceNative") and args.get("mode") == "stack"),
                   "replaceNative ist im Modus stack nicht möglich")
    canvas.require(isinstance(args.get("path"), str) and args["path"], "Dokumentpfad angeben")
    canvas.require(isinstance(args.get("pageId", workbook.MAIN), str), "Seiten-ID angeben")
    if "color" in args:
        paints.color(args["color"])
    paints.number(args.get("angle", 225), -3600, 3600, "angle")
    paints.number(args.get("intensity", 1), 0, 2, "intensity")
    if light:
        paints.number(args.get("distance", 10), 0, 128, "distance")
        heights = args.get("heights", {})
        canvas.require(isinstance(heights, dict) and set(heights) <= set(ids),
                       "heights nur für ausgewählte Ebenen angeben")
        for value in heights.values():
            paints.number(value, 0, 8, "Höhe")
    elif "roughness" in args:
        paints.number(args["roughness"], 0, 1, "roughness")


def _limit(value, high=1):
    return round(max(0, min(high, value)), 4)


def _shade(color, amount):
    """Tint or shade in sRGB for editable colour stops."""
    factor = min(1, abs(amount))
    target = 255 if amount > 0 else 0
    channels = (int(color[i:i+2], 16) for i in (1, 3, 5))
    return "#" + "".join(f"{round(c * (1 - factor) + target * factor):02X}" for c in channels)


def _rotation(node):
    value = node.get("properties", {}).get("Rotation", 0)
    return value if type(value) in (float, int) else None


def _base(doc, node, preset):
    fixed = {"gold": "#EFB635", "glass": "#B5E3FF", "holographic": "#A893FF",
             "porcelain": "#E7EEFA", "metal": "#91A2BD"}
    if preset in fixed:
        return fixed[preset]
    # Native gradients set BackgroundColor3 to white. Keep the unshaded stop
    # as a stable source colour when the same matte or satin recipe is repeated.
    source = canvas.canvas_meta(doc, "paints").get(node["id"], {}).get("stops", [])
    if len(source) > 1:
        return paints.color(source[1]["color"])
    color = node.get("properties", {}).get("BackgroundColor3", {})
    if isinstance(color, dict) and color.get("$type") == "Color3":
        return paints.color(color.get("value"))
    return "#7E76E8"


def _shadow(kind, x, y, blur, spread, color, alpha):
    return paints.effect({"type": kind, "color": color, "opacity": _limit(alpha), "x": round(x, 3),
                          "y": round(y, 3), "blur": _limit(blur, 256), "spread": round(spread, 3)})


def _lighting(args, key, preset, angle, report):
    height = args.get("heights", {}).get(key, 1)
    power = args.get("intensity", 1)
    dist = args.get("distance", 10) * height
    glow = preset in ("glow", "neon")
    color = paints.color(args.get("color", "#8D75FF" if glow else "#0B1026"))
    x, y = (-math.cos(math.radians(angle)) * dist, -math.sin(math.radians(angle)) * dist)
    if glow:
        x = y = 0
    report.update(height=height, offset=[round(x, 3), round(y, 3)], color=color)
    # A near contact shadow grounds the body. Ambient light softens the far edge.
    def shadow(blur, alpha, offset=1, spread=0, tint=color, kind="shadow"):
        return _shadow(kind, x*offset, y*offset, blur, spread, tint, power*alpha)
    if preset == "hard":
        return [shadow(0, .56)]
    if preset == "glow":
        return [shadow(4+dist*1.7, .55, spread=dist*.08)]
    if preset == "neon":
        return [shadow(3+dist*1.8, .58, spread=dist*.15),
                shadow(1+dist*.35, .86, tint=_shade(color, .36)),
                shadow(9+dist*3.1, .28, spread=dist*.25)]
    if preset == "inset":
        return [shadow(2+dist*.95, .45, kind="innerShadow"),
                shadow(1+dist*.65, .28, -.46, tint="#FFFFFF", kind="innerShadow")]
    if preset == "floating":
        return [shadow(5+dist*2.2, .32), shadow(2+dist*.72, .18, .42)]
    if preset == "studio":
        return [shadow(3+dist*1.4, .29), shadow(1+dist*.38, .19, .26),
                shadow(1.8, .26, min(.2, 1/max(dist, 1)), tint="#FFFFFF", kind="innerShadow")]
    return [shadow(2+dist*1.5, .27)]


def _material(doc, args, node, preset, angle, report):
    base = paints.color(args.get("color") or _base(doc, node, preset))
    rough = args.get("roughness", {"gold": .2, "metal": .26, "matte": .86, "glass": .32}.get(preset, .45))
    power = args.get("intensity", 1)
    report.update(color=base, roughness=rough)
    width = .035 + rough*.22
    contrast = power*(1-.66*rough)
    effects = []
    if preset == "matte":
        profile = [(0, .31), (.55, 0), (1, -.26)]
    elif preset == "satin":
        profile = [(0, .12), (.37-width, 0), (.37, .5), (.37+width, .06), (1, -.33)]
    elif preset in ("metal", "gold"):
        profile = [(0, -.16), (.14, .39), (.45-width, .04), (.45, .92), (.45+width, -.53),
                   (.79, .19), (.92, -.05), (1, .36)]
    elif preset == "glass":
        profile = [(0, .78, .54), (.43, .32, .24), (.45+rough*.1, -.06, .13), (1, .26, .3)]
        # A separate saturation filter would isolate the backdrop from the parent group.
        effects = [{"type": "backdropBlur", "radius": _limit((6+rough*24)*power, 128)}]
    elif preset == "holographic":
        profile = [(0, "#78EBD0"), (.27, "#EAF9FF"), (.48, base), (.62, "#FF9BD6"),
                   (.8, "#FFE693"), (1, "#94ECFF")]
    else:
        profile = [(0, .6), (.33-width, .03), (.33, .95), (.33+width, .08), (1, -.24)]
    if preset in ("glass", "porcelain", "holographic"):
        x, y = -math.cos(math.radians(angle)), -math.sin(math.radians(angle))
        effects.append(_shadow("innerShadow", x, y, 1+rough*4, 0, "#FFFFFF", .64*contrast))
        effects.append(_shadow("innerShadow", -x*2, -y*2, 2+rough*6, 0, "#162542", .22*contrast))
    stops = []
    for at, tone, *alpha in profile:
        if isinstance(tone, str):
            # Preserve hue changes while allowing a softer iridescent surface.
            blend = _limit(contrast)
            tone = "#" + "".join(f"{round(int(base[i:i+2],16)*(1-blend)+int(tone[i:i+2],16)*blend):02X}"
                                 for i in (1, 3, 5))
        else:
            tone = _shade(base, tone*contrast)
        stops.append({"at": round(at, 4), "color": tone, "opacity": alpha[0] if alpha else 1})
    ramp = paints.gradient({"type": "linear", "angle": round((angle+180) % 360, 3), "stops": stops})
    return ramp, [paints.effect(e) for e in effects]


def _dynamic(value):
    if isinstance(value, list):
        return any(_dynamic(v) for v in value)
    return isinstance(value, dict) and any(
        (k.startswith("$") and k != "$type") or _dynamic(v) for k, v in value.items())


def _native_reason(doc, node, attrs, stack, args):
    """Only update native content with an explicit intent or a matching previous plan."""
    material = "gradient" in attrs
    cls = "UIGradient" if material else "UIShadow"
    modifiers = [c for c in node.get("children", []) if c["className"] == cls]
    if len(modifiers) > 1:
        return f"Mehrere {cls} vorhanden"
    existing = modifiers[0] if modifiers else None
    bindings = canvas.canvas_meta(doc, "bindings")
    if existing and (bindings.get(existing["id"]) or _dynamic(existing.get("properties", {}))):
        return f"{cls} ist gebunden"
    if material:
        fields = {"BackgroundColor3", "BackgroundTransparency"}
        props = node.get("properties", {})
        if fields & bindings.get(node["id"], {}).keys() or any(_dynamic(props.get(k)) for k in fields):
            return "Grundfarbe oder Transparenz ist gebunden"
        if args.get("mode", "auto") == "auto" and stack.get("fills"):
            return "Ein bestehender Füllstapel könnte die native Basis überdecken"
        if args.get("mode", "auto") == "auto" and node["className"].startswith(("Image", "Text")):
            return "Nativer Verlauf könnte Bild oder Text einfärben"
    if existing and not args.get("replaceNative"):
        # Compare against the exact native properties generated by the editor itself.
        sample = {"id": node["id"], "className": node["className"]}
        canvas.style(sample, attrs, {})
        if existing.get("properties") != sample["children"][0]["properties"]:
            return f"Bestehendes {cls} bleibt erhalten"
    return None


def _merge(current, additions, field, key):
    merged = list(current.get(field, []))
    for item in additions:
        if item not in merged:
            merged.append(item)
    canvas.require(len(merged) <= paints.LIMITS[field],
                   f"{key}: {field} würde das Limit von {paints.LIMITS[field]} überschreiten. "
                   "Vorhandene Einträge zuerst prüfen.")
    return merged


def _plan_layer(doc, node, args, light, preset, warnings):
    key, mode = node["id"], args.get("mode", "auto")
    canvas.require(node["className"] in paints.CLASSES and "component" not in node,
                   f"{key}: Eine bearbeitbare GUI-Ebene wählen")
    stack = paints.stacks(doc).get(key, {})
    canvas.require(isinstance(stack, dict), f"{key}: Ungültiger Füllstapel")
    rotation = _rotation(node)
    if rotation is None:
        warnings.append(f"{key}: Gebundene Drehung mit 0° angenommen.")
    angle = (args.get("angle", 225) - (rotation or 0)) % 360
    report = {"id": key, "localAngle": angle}
    ops, fills = [], []
    if light:
        effects = _lighting(args, key, preset, angle, report)
        # Native UDim / UDim2 offsets are integral. Preview layers retain subpixel values.
        attrs = {"shadow": {k: round(v) if k in ("x", "y", "blur", "spread") else v
                            for k, v in effects[0].items() if k not in ("type", "visible")}}
        reason = "Innenschatten benötigen einen Füllstapel" if preset == "inset" else None
    else:
        gradient, effects = _material(doc, args, node, preset, angle, report)
        attrs = {"gradient": gradient}
        opacity = node.get("properties", {}).get("BackgroundTransparency")
        if type(opacity) in (float, int) and 0 < opacity < 1:
            attrs["properties"] = {"BackgroundTransparency": opacity}
        reason = None
    if mode != "stack":
        reason = reason or _native_reason(doc, node, attrs, stack, args)
        if reason:
            canvas.require(mode != "native", f"{key}: {reason}. Modus stack verwenden oder die Ebene prüfen.")
            warnings.append(f"{key}: {reason}. Ergänzung im Füllstapel.")
    if mode != "stack" and not reason:
        ops.append({"op": "edit", "id": key, **attrs})
        report["native"] = "UIShadow" if light else "UIGradient"
        if light:
            report["offset"] = [attrs["shadow"]["x"], attrs["shadow"]["y"]]
            effects = effects[1:]
        elif node["className"].startswith(("Image", "Text")):
            warnings.append(f"{key}: UIGradient kann in Roblox auch Text oder Bild einfärben.")
        if not light and stack.get("fills"):
            warnings.append(f"{key}: Vorhandene Füllungen können den nativen Verlauf verdecken.")
    elif not light:
        fills.append(paints.fill({"type": "gradient", "gradient": gradient}, set()))
        if preset == "glass":
            warnings.append(f"{key}: Eine deckende Basis kann den Blick durch das Glas verhindern.")
    if mode == "native" and effects:
        warnings.append(f"{key}: Zusätzliche Vorschau-Effekte entfallen im nativen Modus.")
        effects = []
    if fills or effects:
        if preset == "glass" and (stack.get("adjustments") or stack.get("mask") or
                                   any(v.get("type") in ("contrast", "blur", "saturate", "brightness")
                                       and v.get("visible", True) for v in stack.get("effects", []))):
            warnings.append(f"{key}: Vorhandene Filter oder Masken können die Hintergrundunschärfe einschränken.")
        patch = {"op": "paintStack", "id": key}
        if fills:
            patch["fills"] = _merge(stack, fills, "fills", key)
        if effects:
            patch["effects"] = _merge(stack, effects, "effects", key)
        ops.append(patch)
        report["stack"] = [item["type"] for item in fills + effects]
    report["output"] = "hybrid" if len(ops) == 2 else "native" if "native" in report else "stack"
    return ops, report


def dispatch(name, args):
    """Never write. Return exactly the operations validated for this page and revision."""
    _check_args(name, args)
    path = canvas.docpath(args["path"])
    raw = path.read_bytes()
    revision = canvas.digest(raw)
    canvas.require(args.get("revision", revision) == revision, "Neuere Version vorhanden. Zuerst erneut lesen.")
    page_id = args.get("pageId", workbook.MAIN)
    doc = workbook.page(json.loads(raw), page_id)
    light = name == "rui_lighting"
    preset = args.get("preset", SHADOWS[0] if light else MATERIALS[0])
    ops, layers, warnings = [], [], []
    try:
        for key in args["ids"]:
            node, parent = canvas.locate(doc, key)
            batch, report = _plan_layer(doc, node, args, light, preset, warnings)
            if light and preset != "inset" and parent and parent.get("properties", {}).get("ClipsDescendants") is True:
                warnings.append(f"{key}: {parent['id']} kann den Schatten am Rand abschneiden.")
            ops.extend(batch)
            layers.append(report)
    except (TypeError, ValueError, KeyError, AttributeError, IndexError) as exc:
        raise core.RuiError(f"Ungültige Ebenendaten für Licht oder Material: {exc}") from exc
    payload = {"path": core.rel(str(path)), "pageId": page_id, "revision": revision, "ops": ops}
    validation = canvas.transaction({**copy.deepcopy(payload), "dryRun": True})
    canvas.require(validation["ok"], "Vorprüfung fehlgeschlagen: " + " · ".join(validation.get("errors", [])[:4]))
    if any("stack" in layer for layer in layers):
        warnings.append("Füllstapel gelten in Vorschau und PNG. Roblox übernimmt nur die native Basis.")
    return {"ok": True, "written": False, "revision": revision, "pageId": page_id, "preset": preset,
            "angle": args.get("angle", 225) % 360, "layers": layers, "warnings": warnings,
            "validation": validation, "ops": ops, "canvas": payload}
