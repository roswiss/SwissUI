"""Layout aids are editable document metadata, never exported Roblox instances."""
import math
import re

import rui_core as core


def require(condition, message):
    if not condition:
        raise core.RuiError(message)


def scalar(value, key, low=0, high=16384):
    require(type(value) in (int, float) and low <= value <= high and math.isfinite(value),
            f"{key} muss zwischen {low} und {high} liegen")
    return value


def flag(value, key):
    require(type(value) is bool, f"{key} muss true oder false sein")
    return value


def appearance(data, default_color, default_opacity):
    color = data.get("color", default_color)
    require(isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color), "Farbe als #RRGGBB erwartet")
    return {"visible": flag(data.get("visible", True), "visible"), "color": color.upper(),
            "opacity": scalar(data.get("opacity", default_opacity), "opacity", high=1)}


def grid(data):
    require(isinstance(data, dict), "Raster als Objekt erwartet")
    kind = data.get("type", "grid")
    require(kind in ("grid", "columns", "rows"), "Rastertyp grid, columns oder rows angeben")
    extra = {"size"} if kind == "grid" else {"count", "gutter"}
    require(not set(data) - {"type", "visible", "color", "opacity", "margin"} - extra, "Unbekanntes Rasterfeld")
    result = {"type": kind, "margin": scalar(data.get("margin", 0), "margin")}
    if kind == "grid":
        result.update(appearance(data, "#F87171", .3), size=scalar(data.get("size", 8), "size", 1))
    else:
        count = data.get("count", 12 if kind == "columns" else 6)
        require(type(count) is int and 1 <= count <= 128, "count muss eine ganze Zahl von 1 bis 128 sein")
        result.update(appearance(data, "#9D87FF" if kind == "columns" else "#24C6AC", .15),
                      count=count, gutter=scalar(data.get("gutter", 16), "gutter"))
    return result


def line(data):
    require(isinstance(data, dict) and not set(data) - {"axis", "at", "color", "opacity", "visible"},
            "Hilfslinie benötigt axis und at")
    require(data.get("axis") in ("x", "y"), "x für eine vertikale Linie oder y für eine horizontale Linie")
    return {"axis": data["axis"], "at": scalar(data.get("at"), "at", -1_000_000, 1_000_000),
            **appearance(data, "#00ABEB", 1)}


def apply(doc, a):
    from rui_canvas import locate, canvas_meta, set_canvas_meta
    require(not set(a) - {"op", "id", "grids", "lines", "visible", "rulers"}, "Unbekanntes Feld für guides")
    require(set(a) - {"op", "id"}, "Raster, Linien oder Sichtbarkeit angeben")
    require(isinstance(a.get("id"), str) and a["id"], "Eine Ebenen-ID angeben")
    node, _ = locate(doc, a["id"])
    require(node["className"] in ("Frame", "CanvasGroup", "ScrollingFrame", "ScreenGui") and "component" not in node,
            "Hilfslinien benötigen einen Frame, eine Gruppe oder eine ScreenGui")
    previous = canvas_meta(doc, "guides").get(node["id"], {})
    require(isinstance(previous, dict), "Ungültige Hilfslinien in dieser Ebene")
    settings = {**previous, **a}
    result = {}
    for name, parse, limit in (("grids", grid, 16), ("lines", line, 256)):
        rows = settings.get(name)
        if rows is None:
            continue
        require(isinstance(rows, list) and len(rows) <= limit, f"{name} als Liste mit höchstens {limit} Einträgen")
        if rows:
            result[name] = [parse(item) for item in rows]
    if not flag(settings.get("visible", True), "visible"):
        result["visible"] = False
    if flag(settings.get("rulers", False), "rulers"):
        result["rulers"] = True
    set_canvas_meta(doc, "guides", node["id"], result or None)


def inspect(doc, key):
    from rui_canvas import canvas_meta
    value = canvas_meta(doc, "guides").get(key)
    return {"guides": value} if value else {}
