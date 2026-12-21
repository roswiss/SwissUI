"""Flatten static decoration into local PNG assets on a disposable export copy."""
import base64
import copy
import hashlib
import json
import math
import struct
from pathlib import Path

import canvas_paints as paints
import rui_canvas as canvas
import rui_core as core

MAX_LAYERS = 64
MAX_SIDE = 4096
MAX_PIXELS = 16_777_216
MAX_SOURCE_BYTES = 8 * 1024 * 1024
MAX_INPUT_BYTES = 32 * 1024 * 1024
SOURCE = "swissui.canvas.bake"
IMAGE_PROPS = {"Image", "ImageColor3", "ImageTransparency", "ImageRectOffset", "ImageRectSize",
               "ScaleType", "SliceScale", "SliceCenter", "TileSize", "ResampleMode"}
PAINT_PROPS = {"BackgroundColor3", "BackgroundTransparency"} | IMAGE_PROPS


def _local(value):
    root = Path(core.ROOT).resolve()
    canvas.require(isinstance(value, (str, Path)) and str(value).strip() and
                   not str(value).startswith(("//", "\\\\")), "Lokalen Pfad im Repository angeben")
    target = (root / value).resolve()
    canvas.require(root in target.parents, "Pfad ausserhalb des Repositorys")
    return target


def _const(prop):
    if isinstance(prop, list):
        return all(_const(v) for v in prop)
    if isinstance(prop, dict):
        return all((not k.startswith("$") or k == "$type") and _const(v) for k, v in prop.items())
    return True


def _value(v):
    return v.get("value") if isinstance(v, dict) else v


def _dimensions(node, parents, viewport):
    """Resolve fixed offsets and ordinary parent scales without guessing an automatic layout."""
    if node["className"] == "ScreenGui":
        canvas.require(isinstance(viewport, list) and len(viewport) == 2, "Designgrösse für relative Masse fehlt")
        return viewport, False
    parent = parents.get(node["id"])
    canvas.require(parent and not any(v["className"] in ("UIGridLayout", "UITableLayout")
                                      for v in parent.get("children", [])), "Grösse durch Layout bestimmt")
    props = node.get("properties", {})
    size = _value(props.get("Size"))
    canvas.require(isinstance(size, list) and len(size) == 4 and all(type(v) in (int, float) for v in size),
                   "Keine statische Grösse")
    canvas.require(_value(props.get("AutomaticSize", "None")) == "None" and not any(
        n["className"] in ("UIAspectRatioConstraint", "UISizeConstraint") for n in node.get("children", [])),
        "Grösse durch automatische Regel bestimmt")
    sx, x, sy, y = size
    if not sx and not sy:
        return (x, y), False
    canvas.require(not any(c["className"] in ("UIPadding", "UIScale") for c in parent.get("children", [])),
                   "Relative Grösse mit Innenabstand oder Skalierung")
    (pw, ph), _ = _dimensions(parent, parents, viewport)
    return (round(sx*pw+x), round(sy*ph+y)), True


def _asset(source, remaining):
    from PIL import Image
    path = _local(source["source"].get("file"))
    canvas.require(path.is_file() and 0 < path.stat().st_size <= min(MAX_SOURCE_BYTES, remaining),
                   "Bildquelle fehlt oder ist zu gross")
    try:
        with Image.open(path, formats=("PNG", "JPEG", "WEBP")) as image:
            canvas.require(not getattr(image, "is_animated", False) and image.width*image.height <= MAX_PIXELS,
                           "Nur statische PNG-, JPEG- oder WebP-Dateien bis 16 Megapixel")
            mime, size = image.format.lower(), list(image.size)
    except Image.DecompressionBombError as exc:
        raise core.RuiError("Bildquelle zu gross") from exc
    preview = "data:image/" + mime + ";base64," + base64.b64encode(path.read_bytes()).decode("ascii")
    return {"id": source["id"], "kind": "image", "source": {"preview": preview},
            "size": canvas.typed("Vector2", size)}


def _stack(stack, has_descendants, key, warnings):
    """Keep unsupported effects as preview metadata and explicitly report any export loss."""
    render, residual = {}, {}
    for field, value in stack.items():
        if field == "effects":
            for effect in value:
                if not effect.get("visible", True):
                    continue
                kind = effect.get("type")
                if kind in ("shadow", "blur", "backdropBlur") or has_descendants and kind != "innerShadow":
                    residual.setdefault(field, []).append(effect)
                else:
                    render.setdefault(field, []).append(effect)
        elif field == "fills":
            fills = [f for f in value if f.get("visible", True)]
            if fills:
                render[field] = fills
        elif field == "blend" and value != "normal":
            residual[field] = value
        elif field in ("adjustments", "mask", "opacity"):
            if field == "mask" and not value.get("visible", True) or field == "opacity" and value == 1:
                continue
            if has_descendants or field == "adjustments" and any(v.get("type") == "blur" for v in value):
                residual[field] = value
            else:
                render[field] = value
        elif field != "blend":
            residual[field] = value
    if residual:
        names = [k for k in residual if k != "effects"] + [e["type"] for e in residual.get("effects", [])]
        warnings.append(f"{key}: Nur in der Vorschau erhalten, abhängig von Umgebung oder Kindern: " + ", ".join(names))
    return render, residual


def _job(doc, node, paint, stack, parents, sources, scale, warnings):
    key, cls = node["id"], node["className"]
    canvas.require(cls in ("Frame", "ImageLabel", "ImageButton") and "component" not in node,
                   f"{cls} bleibt für Text, Interaktion oder Layout nativ")
    props, children = node.get("properties", {}), node.get("children", [])
    canvas.require(not node.get("repeat") and not any(k in props for k in ("HoverImage", "PressedImage")),
                   "Dynamische Bildzustände oder Wiederholung")
    canvas.require(_value(props.get("Style", "Custom")) == "Custom", "Nativer Steuerelementstil")
    canvas.require(_value(props.get("BorderSizePixel", 0)) == 0, "Nativer Bildrand benötigt eine eigene Ebene")
    canvas.require(not PAINT_PROPS.intersection(canvas.canvas_meta(doc, "bindings").get(key, {})),
                   "Farbe oder Bild an Variable gebunden")
    base = {k: v for k, v in props.items() if k in PAINT_PROPS}
    canvas.require(_const(base), "Dynamische Farbe oder Bildquelle")
    (width, height), relative = _dimensions(node, parents, _value(doc.get("meta", {}).get("designViewport")))
    canvas.require(all(0 < n <= MAX_SIDE / scale and n == int(n) for n in (width, height)),
                   f"Abmessungen ausserhalb 1 bis {MAX_SIDE} Pixel")
    width, height = int(width), int(height)
    if relative:
        warnings.append(f"{key}: Relative Grösse bei {width} × {height} gerastert. Andere Seitenverhältnisse strecken die Textur.")
    gradients = [c for c in children if c["className"] == "UIGradient"]
    canvas.require(len(gradients) <= 1 and all(_const(c.get("properties")) and not c.get("children")
                   and not canvas.canvas_meta(doc, "bindings").get(c["id"]) for c in gradients),
                   "Gebundener oder mehrteiliger nativer Verlauf")
    if gradients:
        canvas.require(gradients[0].get("properties", {}).get("Enabled", True) is True,
                       "Deaktivierter Verlauf bleibt nativ")
    others = [n for n in children if not n["className"].startswith("UI") and n["className"] != "StyleQuery"]
    content, residual = _stack(stack, bool(others), key, warnings)
    canvas.require(content or _needs_paint(paint), "Kein isoliert darstellbarer Effekt")
    # Leave strokes, native shadows, corner clipping, layout and visible children editable.
    # An inner shadow must follow the original curvature inside the texture as well.
    modifiers = copy.deepcopy(gradients) if not paint else []
    if any(e.get("type") == "innerShadow" for e in content.get("effects", [])):
        modifiers += [copy.deepcopy(c) for c in children if c["className"] == "UICorner" and _const(c.get("properties"))]
    assets = {f["asset"] for f in content.get("fills", []) if f["type"] == "image"}
    if content.get("mask", {}).get("type") == "image":
        assets.add(content["mask"]["asset"])
    if base.get("Image"):
        ref = base["Image"]
        canvas.require(isinstance(ref, dict) and ref.get("asset"), "Bild ist keine lokale Asset-Referenz")
        assets.add(ref["asset"])
    canvas.require(all(a in sources for a in assets), "Lokales Bild fehlt")
    layer = {"className": "ImageLabel" if cls == "ImageButton" else cls, "id": "surface", "name": "Surface",
             "properties": {**base, "Size": canvas.dim([width, height]), "BorderSizePixel": 0}, "children": modifiers}
    scene = {"root": {"id": "screen", "className": "ScreenGui", "children": [layer]}, "assets": []}
    remaining = MAX_INPUT_BYTES
    source_pixels = 0
    for aid in sorted(assets):
        image = _asset(sources[aid], remaining)
        remaining -= len(image["source"]["preview"])
        source_pixels += math.prod(image["size"]["value"])
        canvas.require(remaining > 0 and source_pixels <= MAX_PIXELS, "Bildbudget der Ebene überschritten")
        scene["assets"].append(image)
    if paint:
        gradient = paints.gradient({k: v for k, v in paint.items() if k not in ("nativeReasons", "nativeApproximation")})
        canvas.set_canvas_meta(scene, "paints", "surface", gradient)
    if content:
        paints.apply(scene, {"op": "paintStack", "id": "surface", **content})
    return {"doc": scene, "width": width, "height": height}, residual


def _needs_paint(paint):
    return bool(paint and (paint.get("type", "linear") != "linear" or paint.get("nativeApproximation")
                           or paint.get("nativeReasons") or paint.get("center", [.5,.5]) != [.5,.5]
                           or paint.get("scale", [1,1])[0] != 1))


def _save(folder, data, job, scale):
    raw = base64.b64decode(data, validate=True)
    canvas.require(raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) > 24, "Ungültiges Renderergebnis")
    w, h = struct.unpack(">II", raw[16:24])
    canvas.require((w, h) == (job["width"]*scale, job["height"]*scale), "Abweichende Rastergrösse")
    digest = hashlib.sha256(raw).hexdigest()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ("baked-" + digest[:32] + ".png")
    canvas.require(not path.is_symlink() and _local(path).parent == folder, "Ungültiger Ausgabepfad")
    try:
        with path.open("xb") as fp:
            fp.write(raw)
    except FileExistsError:
        canvas.require(path.is_file() and path.stat().st_size == len(raw) and path.read_bytes() == raw,
                       "Bestehende Datei weicht vom erwarteten Bild ab")
    return {"file": core.rel(str(path)), "sha256": digest, "generatedBy": SOURCE}, w, h


def _replace(doc, node, residual, source, w, h, sources):
    aid = prefix = "baked-" + source["sha256"][:32]
    suffix = 0
    while aid in sources and sources[aid].get("source") != source:
        suffix += 1
        aid = prefix + "-" + str(suffix)
    if aid not in sources:
        sources[aid] = {"id": aid, "kind": "image", "size": canvas.typed("Vector2", [w, h]), "source": source}
        doc.setdefault("assets", []).append(sources[aid])
    if node["className"] == "Frame":
        node["className"] = "ImageLabel"
    props = node.setdefault("properties", {})
    for k in IMAGE_PROPS | {"Style"}:
        props.pop(k, None)
    props.update(BackgroundTransparency=1, Image={"$type": "Content", "asset": aid},
                 ImageTransparency=0, ImageColor3=canvas.colour("#FFFFFF"), ScaleType=canvas.enum("ScaleType", "Stretch"))
    if "children" in node:
        node["children"] = [n for n in node["children"] if n["className"] != "UIGradient"]
    canvas.set_canvas_meta(doc, "paints", node["id"], None)
    canvas.set_canvas_meta(doc, "stacks", node["id"], residual or None)
    return aid


def bake(doc, folder, *, scale=1):
    """Return an independent document and report. No upload, live signals, or writes to the source."""
    canvas.require(type(scale) is int and 1 <= scale <= 4, "scale als ganze Zahl von 1 bis 4")
    folder = _local(folder)
    canvas.require(not folder.exists() or folder.is_dir(), "Ausgabeordner erwartet")
    result = copy.deepcopy(doc)
    report = {"scale": scale, "baked": [], "skipped": [], "files": [], "warnings": []}

    def skip(key, reason):
        report["skipped"].append({"id": key, "reason": str(reason)})
        report["warnings"].append(f"{key}: {reason}")

    gradients, stacks = canvas.canvas_meta(result, "paints"), paints.stacks(result)
    canvas.require(isinstance(gradients, dict), "Ungültige Verläufe")
    nodes = list(canvas.tree(canvas.base(result)))
    parents = {node["id"]: parent for node, parent in nodes}
    sources = {a["id"]: a for a in result.get("assets", [])}
    jobs, tasks = {}, []
    pixels = input_bytes = 0
    for node, _ in nodes:
        key = node["id"]
        paint, stack = gradients.get(key), stacks.get(key, {})
        if paint is None and not stack:
            continue
        try:
            if not _needs_paint(paint) and not stack:
                continue
            canvas.require(len(tasks) < MAX_LAYERS, "Ebenenlimit erreicht")
            job, residual = _job(result, node, paint, stack, parents, sources, scale, report["warnings"])
            payload = json.dumps(job, sort_keys=True, allow_nan=False).encode()
            sig = hashlib.sha256(payload).digest()
            if sig not in jobs:
                count = job["width"] * job["height"] * scale**2
                canvas.require(pixels+count <= MAX_PIXELS and input_bytes+len(payload) <= MAX_INPUT_BYTES,
                               "Renderbudget erreicht")
                pixels += count
                input_bytes += len(payload)
                jobs[sig] = job
            tasks.append((node, sig, residual))
        except (core.RuiError, KeyError, TypeError, ValueError, OSError, AttributeError, IndexError, ImportError) as e:
            skip(key, e)
    if not tasks:
        return result, report
    try:
        items = json.loads(canvas.node_task("canvas_bake.js", {"jobs": list(jobs.values()), "scale": scale}))
        canvas.require(isinstance(items, list) and len(items) == len(jobs), "Unvollständiges Renderergebnis")
    except (core.RuiError, OSError, ValueError) as e:
        for node, _, _ in tasks:
            skip(node["id"], f"Lokaler Renderer nicht verfügbar: {e}")
        return result, report
    rendered = dict(zip(jobs, items))
    cached = {}
    for node, sig, residual in tasks:
        key = node["id"]
        try:
            item = rendered[sig]
            canvas.require(not item.get("error"), item.get("error"))
            if sig not in cached:
                cached[sig] = _save(folder, item["png"], jobs[sig], scale)
            source, width, height = cached[sig]
            old = node["className"]
            aid = _replace(result, node, residual, source, width, height, sources)
            report["baked"].append({"id": key, "asset": aid, "file": source["file"], "width": width,
                                    "height": height, "from": old, "to": node["className"]})
            if source["file"] not in report["files"]:
                report["files"].append(source["file"])
        except (core.RuiError, ValueError, OSError, TypeError, KeyError, AttributeError) as e:
            skip(key, e)
    return result, report
