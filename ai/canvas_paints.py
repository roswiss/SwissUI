"""Declarative, validated preview paints above a native Roblox base layer."""
import math
import re

import rui_core as core


BLENDS = frozenset(("normal", "multiply", "screen", "overlay", "darken", "lighten", "color-dodge",
                    "color-burn", "hard-light", "soft-light", "difference", "exclusion", "hue",
                    "saturation", "color", "luminosity"))
CLASSES = frozenset(("Frame", "CanvasGroup", "ScrollingFrame", "TextBox", "TextLabel", "TextButton",
                     "ImageLabel", "ImageButton", "ViewportFrame"))
NAMESPACE = "swissui.canvas"
LIMITS = {"fills": 16, "effects": 12}


def require(condition, message):
    if not condition:
        raise core.RuiError(message)


def fields(data, allowed, where):
    require(isinstance(data, dict), f"{where} als Objekt erwartet")
    unknown = set(data) - set(allowed)
    require(not unknown, f"{where}: Unbekannte Felder {', '.join(sorted(unknown))}")


def number(value, low, high, label):
    require(type(value) in (int, float) and low <= value <= high and math.isfinite(value),
            f"{label} muss zwischen {low} und {high} liegen")
    return value


def pair(value, low, high, label):
    require(isinstance(value, list) and len(value) == 2, f"{label} benötigt zwei Zahlen")
    return [number(v, low, high, label) for v in value]


def boolean(value, label):
    require(type(value) is bool, f"{label} muss true oder false sein")
    return value


def color(value):
    require(isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value), "Farbe als #RRGGBB erwartet")
    return value.upper()


def blend(value):
    require(isinstance(value, str) and value in BLENDS, "Unbekannter Mischmodus")
    return value


def gradient(value):
    # Only data accepted by the base editor. No CSS, SVG or file paths.
    from rui_canvas import gradient_data
    fields(value, ("type", "center", "scale", "angle", "colors", "stops"), "Verlauf")
    require(not ("colors" in value and "stops" in value), "Farben mit colors oder stops angeben")
    pair(value.get("center", [.5, .5]), -10, 10, "center")
    pair(value.get("scale", [1, 1]), .001, 100, "scale")
    number(value.get("angle", 0), -1_000_000, 1_000_000, "angle")
    stops = value.get("stops")
    if isinstance(stops, list):
        require(2 <= len(stops) <= 20, "2 bis 20 Farbstopps erwartet")
        for stop in stops:
            fields(stop, ("at", "color", "opacity"), "Farbstopp")
            number(stop.get("at", 0), 0, 1, "at")
            number(stop.get("opacity", 1), 0, 1, "opacity")
    return gradient_data(value)


def image(value, assets):
    key = value.get("asset")
    require(isinstance(key, str) and key in assets, "Eine vorhandene Bild-Asset-ID angeben")
    fit = value.get("fit", "cover")
    require(fit in ("cover", "contain", "stretch", "tile"), "Bildmodus cover, contain, stretch oder tile")
    return {"asset": key, "fit": fit, "position": pair(value.get("position", [.5, .5]), 0, 1, "position"),
            "tileSize": pair(value.get("tileSize", [64, 64]), 1, 8192, "tileSize")}


def fill(value, assets):
    require(isinstance(value, dict), "Füllung als Objekt erwartet")
    kind = value.get("type")
    options = {"solid": ("color",), "gradient": ("gradient",), "image": ("asset", "fit", "position", "tileSize")}
    require(isinstance(kind, str) and kind in options, "Füllung als solid, gradient oder image angeben")
    fields(value, ("type", "visible", "opacity", "blend", *options[kind]), "Füllung")
    out = {"type": kind, "visible": boolean(value.get("visible", True), "visible"),
           "opacity": number(value.get("opacity", 1), 0, 1, "opacity"), "blend": blend(value.get("blend", "normal"))}
    if kind == "solid":
        out["color"] = color(value.get("color"))
    elif kind == "gradient":
        out["gradient"] = gradient(value.get("gradient"))
    else:
        out.update(image(value, assets))
    return out


def effect(value):
    require(isinstance(value, dict), "Effekt als Objekt erwartet")
    kind = value.get("type")
    common = ("type", "visible")
    out = {"type": kind, "visible": boolean(value.get("visible", True), "visible")}
    if kind in ("shadow", "innerShadow"):
        fields(value, (*common, "color", "opacity", "blur", "x", "y", "spread"), "Schatten")
        out.update(color=color(value.get("color", "#000000")),
                   opacity=number(value.get("opacity", .25), 0, 1, "opacity"),
                   blur=number(value.get("blur", 12), 0, 256, "blur"),
                   x=number(value.get("x", 0), -2048, 2048, "x"), y=number(value.get("y", 4), -2048, 2048, "y"),
                   spread=number(value.get("spread", 0), -512, 512, "spread"))
    elif kind in ("blur", "backdropBlur"):
        fields(value, (*common, "radius"), "Unschärfe")
        out["radius"] = number(value.get("radius", 8), 0, 128, "radius")
    elif kind in ("brightness", "contrast", "saturate"):
        fields(value, (*common, "amount"), "Farbkorrektur")
        out["amount"] = number(value.get("amount", 1), 0, 5, "amount")
    else:
        raise core.RuiError("Unbekannter Effekt")
    return out


def mask(value, assets):
    require(isinstance(value, dict), "Maske als Objekt oder null erwartet")
    kind = value.get("type")
    options = {"ellipse": ("center", "scale"), "rectangle": ("center", "scale", "radius"),
               "polygon": ("points",), "image": ("asset", "fit", "position", "tileSize", "mode"),
               "gradient": ("gradient", "mode")}
    require(isinstance(kind, str) and kind in options, "Unbekannte Maskenform")
    fields(value, ("type", "visible", "invert", *options[kind]), "Maske")
    out = {"type": kind, "visible": boolean(value.get("visible", True), "visible"),
           "invert": boolean(value.get("invert", False), "invert")}
    if kind in ("ellipse", "rectangle"):
        out["center"] = pair(value.get("center", [.5, .5]), -1, 2, "center")
        out["scale"] = pair(value.get("scale", [1, 1]), .001, 5, "scale")
        if kind == "rectangle":
            out["radius"] = number(value.get("radius", 0), 0, 8192, "radius")
    elif kind == "polygon":
        points = value.get("points")
        require(isinstance(points, list) and 3 <= len(points) <= 64, "Polygon mit 3 bis 64 Punkten erwartet")
        out["points"] = [pair(p, -1, 2, "Punkt") for p in points]
    else:
        out["mode"] = value.get("mode", "alpha")
        require(out["mode"] in ("alpha", "luminance"), "Maskenmodus alpha oder luminance")
        if kind == "image":
            out.update(image(value, assets))
        else:
            out["gradient"] = gradient(value.get("gradient"))
    return out


def stacks(doc):
    canvas = doc.get("extensions", {}).get(NAMESPACE, {})
    data = canvas.get("stacks", {}) if isinstance(canvas, dict) else None
    require(isinstance(data, dict), "Ungültige SwissUI-Füllstapel")
    return data


def apply(doc, op):
    """Replace only the supplied sections. Validate before mutating the document."""
    from rui_canvas import locate, set_canvas_meta
    fields(op, ("op", "id", "fills", "effects", "mask", "opacity", "blend", "adjustments"), "paintStack")
    require(set(op) - {"op", "id"}, "Mindestens ein Stapelfeld angeben")
    node, _ = locate(doc, op["id"])
    require(node["className"] in CLASSES, "Füllstapel benötigen eine sichtbare GUI-Ebene")
    require("component" not in node, "Füllstapel an der Komponentendefinition bearbeiten")
    assets = {a["id"] for a in doc.get("assets", []) if a.get("kind") in ("image", "spritesheet", "animatedImage")}
    current = stacks(doc).get(op["id"], {})
    require(isinstance(current, dict), "Ungültiger Füllstapel")
    merged = {**current, **{k: v for k, v in op.items() if k not in ("op", "id")}}
    result = {}
    if merged.get("adjustments") is not None:
        import canvas_adjustments
        adjustments = canvas_adjustments.layers(merged["adjustments"])
        if adjustments:
            result["adjustments"] = adjustments
    for field, maximum in LIMITS.items():
        entries = merged.get(field)
        if entries is None:
            continue
        require(isinstance(entries, list) and len(entries) <= maximum, f"{field}: Liste mit maximal {maximum} Einträgen")
        if entries:
            result[field] = [fill(v, assets) if field == "fills" else effect(v) for v in entries]
    if merged.get("mask") is not None:
        result["mask"] = mask(merged["mask"], assets)
    if merged.get("opacity") is not None and number(merged["opacity"], 0, 1, "opacity") != 1:
        result["opacity"] = merged["opacity"]
    if merged.get("blend") is not None and blend(merged["blend"]) != "normal":
        result["blend"] = merged["blend"]
    set_canvas_meta(doc, "stacks", op["id"], result or None)


def inspect(doc, key):
    stack = stacks(doc).get(key)
    return {"paintStack": stack} if stack else {}


def approximations(doc, existing=None):
    reason = "Füllstapel, Masken und Effekte nur in Vorschau und PNG. Roblox übernimmt die native Basis."
    return {key: [*(existing or {}).get(key, []), reason] for key in stacks(doc)}
