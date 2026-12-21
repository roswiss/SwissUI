"""Non-destructive colour corrections stored in the canvas paint stack."""
from canvas_paints import boolean, fields, number, pair, require

RANGES = {
    "exposure": (-4, 4), "brightness": (-100, 100), "contrast": (-100, 100),
    "saturation": (-100, 100), "hue": (-180, 180), "temperature": (-100, 100),
    "sharpen": (0, 100), "blur": (0, 64), "threshold": (0, 255),
}
CHANNELS = ("rgb", "red", "green", "blue")


def selection(data):
    require(isinstance(data, dict), "Auswahl als Objekt erwartet")
    kind = data.get("type")
    require(kind in ("rectangle", "ellipse", "lasso", "brush"), "Unbekanntes Auswahlwerkzeug")
    extra = ("bounds",) if kind in ("rectangle", "ellipse") else ("points", "size") if kind == "brush" else ("points",)
    fields(data, ("type", "invert", "feather", *extra), "Auswahl")
    result = {"type": kind, "invert": boolean(data.get("invert", False), "invert"),
              "feather": number(data.get("feather", 0), 0, 128, "feather")}
    if "bounds" in extra:
        box = data.get("bounds")
        require(isinstance(box, list) and len(box) == 4, "Auswahl als [x,y,breite,höhe]")
        x, y, w, h = [number(v, 0, 1, "bounds") for v in box]
        require(w > 0 and h > 0 and x+w <= 1.000001 and y+h <= 1.000001, "Auswahl ausserhalb der Ebene")
        result["bounds"] = box
    else:
        points = data.get("points")
        minimum = 3 if kind == "lasso" else 1
        require(isinstance(points, list) and minimum <= len(points) <= 512,
                f"Auswahl benötigt {minimum} bis 512 Punkte")
        result["points"] = [pair(p, 0, 1, "Punkt") for p in points]
        if kind == "brush":
            result["size"] = number(data.get("size", .15), .001, 2, "size")
    return result


def layer(item):
    require(isinstance(item, dict), "Korrekturebene als Objekt erwartet")
    kind = item.get("type")
    require(isinstance(kind, str) and (kind in RANGES or kind in ("invert", "grayscale", "levels", "curves")),
            "Unbekannte Bildkorrektur")
    extra = {"curves": ("channel", "points"), "levels": ("channel", "black", "white", "gamma")}
    fields(item, ("type", "visible", "opacity", "selection", *extra.get(kind, ("amount",) if kind in RANGES else ())),
           "Bildkorrektur")
    result = {"type": kind, "visible": boolean(item.get("visible", True), "visible"),
              "opacity": number(item.get("opacity", 1), 0, 1, "opacity")}
    if kind in RANGES:
        result["amount"] = number(item.get("amount"), *RANGES[kind], kind)
    if kind in extra:
        result["channel"] = item.get("channel", "rgb")
        require(result["channel"] in CHANNELS, "Unbekannter Farbkanal")
    if kind == "curves":
        points = item.get("points")
        require(isinstance(points, list) and 2 <= len(points) <= 32, "Kurve benötigt 2 bis 32 Punkte")
        pts = result["points"] = [pair(p, 0, 1, "Kurvenpunkt") for p in points]
        require(pts[0][0] == 0 and pts[-1][0] == 1 and all(a[0] < b[0] for a, b in zip(pts, pts[1:])),
                "Kurvenpunkte aufsteigend von x=0 bis x=1 angeben")
    elif kind == "levels":
        result["black"] = number(item.get("black", 0), 0, 254, "black")
        result["white"] = number(item.get("white", 255), 1, 255, "white")
        require(result["white"] > result["black"], "Weisspunkt muss über dem Schwarzpunkt liegen")
        result["gamma"] = number(item.get("gamma", 1), .1, 4, "gamma")
    if item.get("selection") is not None:
        result["selection"] = selection(item["selection"])
    return result


def layers(items):
    require(isinstance(items, list) and len(items) <= 12, "Maximal zwölf Korrekturebenen pro Objekt")
    return [layer(item) for item in items]
