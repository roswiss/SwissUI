"""Local .fig / Figma REST importer. Only native canvas operations cross the editor boundary."""
import base64
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path

import fig_kiwi
import canvas_paints
from fig_kiwi import check
import rui_core as core

FRAME_TYPES = {"FRAME", "GROUP", "COMPONENT", "COMPONENT_SET", "INSTANCE", "SECTION"}


def guid(obj):
    return f"{obj['sessionID']}:{obj['localID']}"


def paints(items):
    out = []
    for item in items[:32]:
        kind = item.get("type", "SOLID")
        paint = {"type":kind, "opacity":item.get("opacity", 1), "visible":item.get("visible", True),
                 "blendMode":item.get("blendMode","NORMAL")}
        if kind == "SOLID":
            color = item.get("color", {})
            paint["color"] = {key:color.get(key, 0) for key in "rgb"}
            paint["opacity"] *= color.get("a", 1)
        elif kind.startswith("GRADIENT_"):
            paint["gradientStops"] = item.get("stops", [])
            m = item.get("transform", {})
            a, b, c, d = m.get("m00",1), m.get("m01",0), m.get("m10",0), m.get("m11",1)
            delta = a*d - b*c
            if m and abs(delta) > 1e-7:
                def inverse(u, v):
                    u -= m.get("m02",0)
                    v -= m.get("m12",0)
                    return {"x":(d*u-b*v)/delta, "y":(a*v-c*u)/delta}
                start = 0 if kind == "GRADIENT_LINEAR" else .5
                paint["gradientHandlePositions"] = [inverse(start,.5), inverse(1,.5), inverse(start,1)]
        out.append(paint)
    return out


def binary_tree(data):
    changes, version = fig_kiwi.decode(data)
    by_id, children, notes = {}, defaultdict(list), {}
    for row in changes:
        if row.get("phase") == "REMOVED" or row.get("internalOnly"):
            continue
        key = guid(row["guid"])
        check(key not in by_id, "Doppelte Figma-ID im Archiv.")
        by_id[key] = row
        pi = row.get("parentIndex", {})
        parent = guid(pi["guid"]) if "guid" in pi else None
        children[parent].append((pi.get("position", ""), key))

    def convert(key, x, y, depth):
        check(depth < 80, "Zu tief verschachtelte Figma-Datei.")
        row = by_id[key]
        kind = {"ROUNDED_RECTANGLE":"RECTANGLE", "SYMBOL":"COMPONENT"}.get(row["type"], row["type"])
        node = {"id":key, "type":kind, "name":row.get("name") or kind}
        if kind not in ("DOCUMENT", "CANVAS"):
            size = row.get("size", {})
            w, h = size.get("x",0), size.get("y",0)
            m = row.get("transform", {})
            a, b, c, d = m.get("m00",1), m.get("m01",0), m.get("m10",0), m.get("m11",1)
            x += m.get("m02",0) + ((a-1)*w+b*h)/2
            y += m.get("m12",0) + (c*w+(d-1)*h)/2
            if not size or not math.isclose(a*d-b*c, 1, abs_tol=1e-4) or abs(a*b+c*d) > 1e-4:
                notes[key] = "Grösse, Spiegelung oder Scherung separat prüfen."
            if row.get("rectangleCornerRadiiIndependent"):
                notes[key] = "Unterschiedliche Eckradien sind angenähert."
            node.update(absoluteBoundingBox={"x":x,"y":y,"width":w,"height":h},
                        fills=paints(row.get("fillPaints") or row.get("backgroundPaints") or []),
                        strokes=paints(row.get("strokePaints") or []), rotation=-math.atan2(c,a),
                        isMask=row.get("mask",False), effects=row.get("effects",[]),
                        blendMode=row.get("blendMode","NORMAL"),
                        clipsContent=kind in ("FRAME","COMPONENT") and not row.get("frameMaskDisabled",False))
            if not node["fills"] and row.get("backgroundEnabled") and "backgroundColor" in row:
                node["fills"] = paints([{"color":row["backgroundColor"]}])
            for k in ("opacity","visible","locked","strokeWeight","cornerRadius"):
                if k in row:
                    node[k] = row[k]
            if kind == "TEXT":
                style = row.get("fontName", {}).get("style","").lower().replace(" ","")
                weight = 600 if "semibold" in style else 700 if "bold" in style else 500 if "medium" in style else 400
                node["characters"] = row.get("textData", {}).get("characters","")
                node["style"] = {"fontSize":row.get("fontSize",16), "fontWeight":weight,
                                 "textAlignHorizontal":row.get("textAlignHorizontal","LEFT")}
            if row.get("stackMode") in ("HORIZONTAL","VERTICAL"):
                px = row.get("stackHorizontalPadding", row.get("stackPadding",0))
                py = row.get("stackVerticalPadding", row.get("stackPadding",0))
                node.update(layoutMode=row["stackMode"], itemSpacing=row.get("stackSpacing",0),
                            paddingLeft=px, paddingTop=py, paddingRight=row.get("stackPaddingRight",px),
                            paddingBottom=row.get("stackPaddingBottom",py), layoutWrap=row.get("stackWrap"))
        node["children"] = [convert(child, x, y, depth+1)
                            for _, child in sorted(children[key], key=lambda entry: entry[0])]
        return node

    roots = [convert(key, 0, 0, 0) for _, key in children[None]]
    return roots, notes, f"fig-kiwi · v{version}"


def _rgb(color):
    return "#" + "".join(f"{round(canvas_paints.number(color[c], 0, 1, 'Farbkanal') * 255):02X}" for c in "rgb")


def _alpha(value):
    return canvas_paints.number(value, 0, 1, "Deckkraft")


def _gradient(paint, box, note):
    kind = paint["type"][9:].lower()
    stops = paint["gradientStops"]
    check(2 <= len(stops) <= 20, "Verlauf benötigt 2 bis 20 Farbstopps.")
    gradient = {"type":kind, "stops":[{"at":s["position"], "color":_rgb(s["color"]),
                                      "opacity":s["color"].get("a",1)} for s in stops]}
    handles = paint.get("gradientHandlePositions", [])
    w, h = box["width"], box["height"]
    if len(handles) < 2 or w <= 0 or h <= 0:
        note("Verlauf ohne verwertbare Achsen. Standardwerte verwendet.")
        return gradient
    start, end = handles[:2]
    dx, dy = (end["x"]-start["x"])*w, (end["y"]-start["y"])*h
    angle = math.atan2(dy,dx)
    length = math.hypot(dx,dy)
    gradient["angle"] = math.degrees(angle)
    if kind == "linear":
        gradient["center"] = [(start[k]+end[k])/2 for k in ("x","y")]
        gradient["scale"] = [length / (abs(w*math.cos(angle)) + abs(h*math.sin(angle))), 1]
    else:
        gradient["center"] = [start["x"],start["y"]]
        gradient["scale"] = [2*length/w,1]
        if len(handles) >= 3:
            tx, ty = (handles[2]["x"]-start["x"])*w, (handles[2]["y"]-start["y"])*h
            gradient["scale"][1] = 2*math.hypot(tx,ty)/h
            if abs(dx*tx+dy*ty) > 1e-4*length*math.hypot(tx,ty):
                note("Gescherten Verlauf auf rechtwinklige Achsen angenähert.")
    return gradient


def _effect(effect, note):
    kind = effect["type"]
    common = {"visible":effect.get("visible",True)}
    if kind in ("DROP_SHADOW","INNER_SHADOW"):
        color = effect["color"]
        offset = effect.get("offset", {})
        if effect.get("blendMode","NORMAL") not in ("NORMAL","PASS_THROUGH"):
            note("Schatten mit eigenem Mischmodus als normalen Schatten übernommen.")
        return canvas_paints.effect({**common, "type":"shadow" if kind == "DROP_SHADOW" else "innerShadow",
            "color":_rgb(color), "opacity":_alpha(color.get("a",1))*_alpha(effect.get("opacity",1)),
            "blur":effect.get("radius",0), "spread":effect.get("spread",0),
            "x":offset.get("x",0), "y":offset.get("y",0)})
    if kind in ("LAYER_BLUR","FOREGROUND_BLUR","BACKGROUND_BLUR"):
        if effect.get("blurType") == "PROGRESSIVE":
            note("Verlaufende Unschärfe mit konstantem Radius angenähert.")
        return canvas_paints.effect({**common, "type":"backdropBlur" if kind=="BACKGROUND_BLUR" else "blur",
                                     "radius":effect["radius"]})
    raise core.RuiError("Unbekannter Effekt")


def extra_paints(node, key, notes, *, base=None, images=None):
    """Add preview layers above the first visible native fill. Called before locks."""
    images = images or {}
    asset_ids = {v for v in images.values() if isinstance(v,str)}
    source = node["id"]
    stack = {"op":"paintStack", "id":key}
    warnings = set()

    def note(message):
        if message not in warnings:
            notes.append([source,message])
            warnings.add(message)

    def blend(item):
        value = item.get("blendMode","NORMAL")
        mode = value.lower().replace("_","-") if isinstance(value,str) else ""
        if mode == "pass-through":
            return "normal"
        if mode not in canvas_paints.BLENDS:
            note("Nicht unterstützter Mischmodus auf Normal gesetzt.")
            return "normal"
        return mode

    if node.get("isMask"):
        note("Figma-Maske separat einrichten.")
    mode = blend(node)
    paints = node.get("fills", [])
    first = next((i for i,p in enumerate(paints) if p.get("visible",True)), None)
    primary = paints[first] if first is not None else {}
    if primary and blend(primary) != "normal":
        if mode == "normal" and len(paints)==1 and not node.get("children"):
            mode = blend(primary)
        else:
            note("Mischmodus der Grundfüllung bei kombinierten Ebenen separat prüfen.")
    if mode != "normal":
        stack["blend"] = mode
    layers = []
    additional = paints[first+1:] if first is not None else paints
    if first:
        note("Ausgeblendete Füllungen unter der Grundfarbe ausgelassen.")
    if additional and (node.get("type") == "TEXT" or source in images):
        note("Zusätzliche Füllungen auf Text oder fertigen Bildern separat prüfen.")
        additional = []
    if len(additional) > canvas_paints.LIMITS["fills"]:
        note("Maximal 16 zusätzliche Füllungen pro Ebene übernommen.")
    for paint in additional[:canvas_paints.LIMITS["fills"]]:
        try:
            kind = paint["type"]
            fill = {"visible":paint.get("visible",True), "blend":blend(paint),
                    "opacity":_alpha(paint.get("opacity",1))}
            if kind == "SOLID":
                fill.update(type="solid", color=_rgb(paint["color"]))
                fill["opacity"] *= _alpha(paint["color"].get("a",1))
            elif kind in ("GRADIENT_LINEAR","GRADIENT_RADIAL","GRADIENT_ANGULAR","GRADIENT_DIAMOND"):
                fill.update(type="gradient", gradient=_gradient(paint,node["absoluteBoundingBox"],note))
            elif kind == "IMAGE" and paint.get("imageRef") in images:
                fit = {"FIT":"contain", "STRETCH":"stretch", "TILE":"tile"}.get(paint.get("scaleMode"),"cover")
                fill.update(type="image", asset=images[paint["imageRef"]], fit=fit)
            else:
                note("Zusätzliche Füllung ohne unterstützten Typ oder lokales Bild ausgelassen.")
                continue
            layers.append(canvas_paints.fill(fill, asset_ids))
        except (core.RuiError, KeyError, TypeError, ValueError, AttributeError, ArithmeticError):
            note("Zusätzliche Füllung ausserhalb der unterstützten Werte ausgelassen.")
    if layers:
        stack["fills"] = layers

    effects = node.get("effects") or []
    if not isinstance(effects,list) or len(effects) > canvas_paints.LIMITS["effects"]:
        note("Effektliste prüfen. Maximal 12 Effekte pro Ebene.")
    if isinstance(effects,list):
        for effect in effects[:canvas_paints.LIMITS["effects"]]:
            try:
                data = _effect(effect,note)
                stack.setdefault("effects",[]).append(data)
            except (core.RuiError, KeyError, TypeError, ValueError, AttributeError, ArithmeticError):
                note("Nicht unterstützten Effekt oder Radius ausserhalb der Grenzen ausgelassen.")

    # The native fill and the preview group must not both apply layer opacity.
    opacity = _alpha(node.get("opacity",1))
    grouped = opacity != 1 and bool(layers or stack.get("effects") or node.get("children"))
    if grouped:
        stack["opacity"] = opacity
    if base is not None and (base.get("fill") or base.get("gradient") or base.get("type") in ("text","image")):
        alpha = _alpha(primary.get("opacity",1))
        if primary.get("type") == "SOLID":
            alpha *= _alpha(primary["color"].get("a",1))
        value = alpha if grouped else alpha * opacity
        if value == 1:
            base.pop("opacity",None)
        else:
            base["opacity"] = value
    if len(stack) == 2:
        return []
    note("Füllstapel, Effekte und Mischmodi wirken in der Vorschau und im PNG. Roblox nutzt die native Basis.")
    return [stack]


def load(data):
    check(0 < len(data) <= fig_kiwi.MAX_FILE, "Maximal 8 MiB pro Datei.")
    if data.lstrip().startswith((b"{", b"\xef\xbb\xbf")):
        source = json.loads(data)
        if "nodes" in source and isinstance(source["nodes"], dict):
            roots = [v["document"] for v in source["nodes"].values() if v and v.get("document")]
        else:
            roots = [source.get("document",source)]
        return roots, {}, "Figma REST JSON"
    return binary_tree(data)


def catalogue(roots):
    entries, indexed = [], {}

    def visit(node, page="", depth=0, top=True):
        check(depth < 80 and len(indexed) < fig_kiwi.MAX_NODES, "Zu viele Ebenen oder Verschachtelungen.")
        key, kind = node["id"], node["type"]
        check(isinstance(key,str) and 0 < len(key) <= 180 and key not in indexed,
              "Fehlende oder doppelte Figma-ID.")
        indexed[key] = node
        if kind == "CANVAS":
            page = node.get("name", "")[:100]
        wrapper = kind in ("DOCUMENT","CANVAS")
        box = node.get("absoluteBoundingBox")
        entry = None
        if not wrapper and box and (top or kind in FRAME_TYPES):
            entry = {"id":key, "name":(node.get("name") or kind)[:100], "page":page, "type":kind,
                     "width":round(box["width"]), "height":round(box["height"]), "nested":not top}
            entries.append(entry)
        count = 1 + sum(visit(child, page, depth+1, wrapper) for child in node.get("children", []))
        if entry:
            entry["count"] = count
        return count

    for root in roots:
        visit(root)
    check(entries, "Keine importierbare Ebene mit Rahmen gefunden.")
    return entries, indexed


def prepare(data, args):
    import rui_canvas as canvas
    try:
        roots, notes, fmt = load(data)
        entries, indexed = catalogue(roots)
        overview = {"ok":True, "format":fmt, "total":len(indexed), "choices":entries[:1000],
                    "omitted":max(0,len(entries)-1000)}
        if not args.get("parent"):
            return overview
        key = args.get("nodeId") or entries[0]["id"]
        check(key in indexed and indexed[key].get("absoluteBoundingBox"), "Rahmen oder Ebene nicht gefunden.")
        selected = indexed[key]
        # Input is freshly parsed. Trim only the subtree sent to the native importer.
        review = []

        def normalize(node):
            if node["id"] in notes:
                review.append([node["id"],notes[node["id"]]])
            node["name"] = (node.get("name") or node["type"])[:100]
            children = []
            for child in node.get("children", []):
                if not child.get("absoluteBoundingBox"):
                    review.append([child["id"],"Keine Abmessungen. Teilbaum ausgelassen."])
                    continue
                normalize(child)
                children.append(child)
            node["children"] = children

        normalize(selected)
        prefix = args.get("prefix") or "fig-" + hashlib.sha256(data + key.encode()).hexdigest()[:10]
        plan = canvas.figma_import({"node":selected, "parent":args["parent"], "prefix":prefix,
            "position":args.get("position",[0,0]), "autoLayout":args.get("autoLayout", True)}, plan_only=True)
        check(len(plan["ops"]) <= 500, "Mehr als 500 Operationen. Einen kleineren Teilbaum wählen.")
        plan["review"].extend(review)
        return {"ok":True, "format":fmt, "selected":key, **plan}
    except (KeyError, ValueError, TypeError, IndexError, AttributeError, OverflowError, RecursionError) as exc:
        raise core.RuiError("Ungültige oder nicht unterstützte Figma-Struktur.") from exc


def web(request):
    # Never accept client-supplied filesystem paths through the HTTP bridge.
    payload = request.get("data")
    check(isinstance(payload,str) and len(payload) <= 11_184_812, "Figma-Datei fehlt oder ist grösser als 8 MiB.")
    try:
        data = base64.b64decode(payload, validate=True)
    except ValueError as exc:
        raise core.RuiError("Ungültige Figma-Dateidaten.") from exc
    return prepare(data, request)


def mcp(args):
    import rui_canvas as canvas
    path = Path(core.resolve(args["file"]))
    check(path.suffix.lower() in (".fig",".json") and path.is_file(), "Lokale .fig- oder .json-Datei erforderlich.")
    with path.open("rb") as stream:
        plan = prepare(stream.read(fig_kiwi.MAX_FILE + 1), args)
    if "ops" not in plan:
        return plan
    check(args.get("path"), "Zieldokument path fehlt.")
    import canvas_sync
    return canvas_sync.perform(args, plan)
