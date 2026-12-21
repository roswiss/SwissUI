"""Compare a resolved SwissUI snapshot to measurements returned by the Studio plugin.

This module never contacts Studio. The importing endpoint must independently
establish the expected target and version before handing both snapshots to us.
"""
from __future__ import annotations

from collections import Counter
import json
import math
from pathlib import Path, PureWindowsPath
import re
import subprocess
import tempfile

import rui_core as core


TEXT = {"TextLabel", "TextButton", "TextBox"}
GUI = TEXT | {"Frame", "ImageLabel", "ImageButton", "ScrollingFrame", "CanvasGroup", "ViewportFrame"}
DETAIL_LIMIT = 200


def _number(x):
    return type(x) in (float, int) and -1e100 < x < 1e100 and math.isfinite(x)


def _identifier(x):
    return isinstance(x, str) and bool(x.strip())


def _same_target(a, b):
    if a == b:
        return True
    # The web-app bridge may return the registered spelling of an absolute
    # Windows path. Opaque IDs and POSIX paths remain case-sensitive.
    left, right = PureWindowsPath(a), PureWindowsPath(b)
    return left.is_absolute() and right.is_absolute() and left == right


def _hex(value):
    if isinstance(value, str) and re.fullmatch("#?[a-fA-F0-9]{6}", value):
        return "#" + value.lstrip("#").upper()


def _corner(value):
    # Studio serialises a UDim via tostring, the browser joins two numbers.
    if isinstance(value, str):
        parts = value.strip().strip("{}").split(",")
        if len(parts) == 2:
            try:
                pair = [float(v.strip()) for v in parts]
            except ValueError:
                return None
            if all(_number(v) for v in pair):
                return pair


def _index(records):
    rows = {}
    duplicates = set()
    invalid = 0
    for record in records:
        if not isinstance(record, dict) or not _identifier(record.get("id")):
            invalid += 1
            continue
        key = record["id"]
        if key in rows:
            duplicates.add(key)
        else:
            rows[key] = record
    return rows, duplicates, invalid


def _manifest(screens):
    """Static IDs disclose omissions shared by both renderers.

    Repeats acquire generated suffixes in both systems. Never require a phantom
    unsuffixed occurrence of a template, or count modifiers as GuiObjects.
    """
    result = {}
    for screen in screens:
        todo = [screen]
        while todo:
            node = todo.pop()
            if not isinstance(node, dict) or "component" in node or not _identifier(node.get("className")):
                return None
            if "repeat" in node:
                continue
            if node["className"] in GUI:
                key = node.get("id")
                if not _identifier(key) or key in result:
                    return None
                result[key] = (screen["id"], node["className"])
            children = node.get("children", [])
            if not isinstance(children, list):
                return None
            todo.extend(children)
    return result


def _render(doc, w, h):
    # A private input directory avoids publishing the resolved document. Keep
    # only the local browser PNG, in a distinct output folder for each check.
    folder = Path(core.resolve(str(Path(core.OUT_DIR) / "studio-comparison"), False))
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        source = Path(tmp) / "snapshot.json"
        resolved = {k: v for k, v in doc.items() if k != "imports"}
        source.write_text(json.dumps(resolved, allow_nan=False, ensure_ascii=False), encoding="utf8")
        out = tempfile.mkdtemp(prefix="run-", dir=folder)
        return core.render(str(source), devices=[f"{w}x{h}"], measure=True, out_dir=out)


def pixel_report(browser_path, studio_path):
    """An independent visual check. A resized or lossy capture cannot prove pixel identity."""
    from PIL import Image, ImageChops, ImageStat
    ref = Path(core.resolve(browser_path))
    capture = Path(core.resolve(studio_path))
    try:
        with Image.open(ref) as src, Image.open(capture) as shot:
            for im in (src, shot):
                if (im.format not in ("PNG", "JPEG") or im.width * im.height > 16_777_216
                        or max(im.size) > 8192 or getattr(im, "is_animated", False)):
                    raise core.RuiError("Ein einzelnes PNG oder JPEG mit maximal 16 Megapixeln verwenden.")
                if "A" in im.getbands() and im.getchannel("A").getextrema()[0] != 255:
                    raise core.RuiError("Ein vollständiges Bildschirmfoto mit Hintergrund verwenden.")
            if abs(shot.width * src.height - shot.height * src.width) > max(src.size):
                raise core.RuiError("Seitenverhältnis stimmt nicht. Nur den Studio-Viewport ohne Fensterrahmen aufnehmen.")
            resized = src.size != shot.size
            lossy = shot.format == "JPEG" or src.format == "JPEG"
            ref_rgb = src.convert("RGB")
            if resized:
                ref_rgb = ref_rgb.resize(shot.size, Image.Resampling.LANCZOS)
            diff = ImageChops.difference(ref_rgb, shot.convert("RGB"))
            sizes = {"browserSize": list(src.size), "captureSize": list(shot.size)}
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise core.RuiError("Bilddatei für den Studio-Vergleich nicht lesbar.") from exc
    r, g, b = diff.split()
    maximum = ImageChops.lighter(r, ImageChops.lighter(g, b))
    hist = maximum.histogram()
    total = sum(hist)
    changed = sum(hist[17:])
    out = Path(core.resolve(str(Path(core.OUT_DIR) / "studio-comparison"), False))
    out.mkdir(parents=True, exist_ok=True)
    heatmap = Path(tempfile.mkdtemp(prefix="pixels-", dir=out)) / "differenz.png"
    maximum.point(lambda v: min(255, v * 4)).save(heatmap)
    return {**sizes, "capture": core.rel(str(capture)), "image": core.rel(str(heatmap)),
            "resized": resized, "lossy": lossy, "threshold": 16, "pixels": total,
            "overThreshold": changed, "ratio": round(changed / total, 6),
            "meanAbsoluteError": round(sum(ImageStat.Stat(diff).mean) / 3, 4),
            "identical": not (lossy or resized) and hist[0] == total,
            "note": "Grösste RGB-Abweichung je Pixel, vierfach aufgehellt. "
                    "JPEG und skalierte Aufnahmen erlauben nur eine Annäherung."}


def compare(doc, measurement, *, tolerance=1):
    """Read-only comparison of visible GUI fields in Studio edit mode.

    measurement = {**core.studio("measure"), "expectedTargetId": imported_id}.
    Only an independently known, non-empty target ID and matching screens allow
    comparison. Numeric tolerance is in pixels, not colour or opacity units.
    """
    result = {
        "ok": False, "status": "unavailable", "complete": False, "scope": "visible-layout",
        "targetId": None, "viewport": None, "image": None,
        "compared": 0, "visibleCompared": 0, "checkedFields": 0,
        "missingInStudio": [], "missingInBrowser": [], "missingInBoth": [],
        "duplicateIds": [], "hidden": [], "differences": [], "differenceCount": 0,
        "skipped": [], "skippedCount": 0, "textBoundsSources": {}, "studioTextOverflow": [],
        "note": "Verglichen werden Messwerte sichtbarer GUI-Ebenen. Das Bild ist die lokale Browser-Vorschau.",
    }

    def stop(reason):
        result["reason"] = reason
        return result

    if not _number(tolerance) or tolerance < 0:
        return stop("Pixeltoleranz muss eine endliche Zahl ab null sein.")
    result["tolerance"] = tolerance
    if not isinstance(doc, dict) or doc.get("imports") or not isinstance(measurement, dict):
        return stop("Aufgelöstes Dokument und Messdaten erwartet.")
    m = measurement
    if m.get("ok") is not True or m.get("action", "measure") != "measure" or m.get("error"):
        return stop("Studio hat keine erfolgreiche Messung geliefert.")
    target = m.get("targetId")
    if not _identifier(target) or not _identifier(m.get("expectedTargetId")):
        return stop("Studio-Ziel nicht eindeutig. Import-ID und aktuelle Plugin-Messung erforderlich.")
    result["targetId"] = target
    if not _same_target(target, m["expectedTargetId"]):
        return stop("Die Messung gehört zu einem anderen Studio-Import.")
    if m.get("playing") is not False:
        return stop("Ein Vergleich ist nur mit einer Messung im bestätigten Edit-Modus möglich.")
    viewport = m.get("viewport")
    if (not isinstance(viewport, (list, tuple)) or len(viewport) != 2 or
            not all(type(v) is int and 1 <= v <= 8192 for v in viewport) or
            viewport[0]*viewport[1] > 16*1024*1024):
        return stop("Ungültiger Studio-Viewport. Bis zu 8192 Pixel pro Seite und 16 Megapixel möglich.")
    w, h = viewport
    result["viewport"] = [w, h]

    roots = doc.get("screens", [doc.get("root")])
    if not isinstance(roots, list) or not roots or not all(
            isinstance(s, dict) and s.get("className") == "ScreenGui" and _identifier(s.get("id")) for s in roots):
        return stop("Dokument enthält keine eindeutigen ScreenGui-Wurzeln.")
    roots_by_id = {s["id"] for s in roots}
    ids = m.get("screenIds")
    if (len(roots_by_id) != len(roots) or not isinstance(ids, list) or not all(map(_identifier, ids))
            or len(ids) != len(roots) or set(ids) != roots_by_id):
        return stop("Die ScreenGui-IDs fehlen oder stimmen nicht mit dem importierten Dokument überein.")
    expected = _manifest(roots)
    if expected is None:
        return stop("Ungültige oder doppelte Ebenen-IDs im Dokument.")
    if not isinstance(m.get("elements"), list) or not m["elements"]:
        result["missingInStudio"] = sorted(expected)
        return stop("Die Studio-Messung enthält keine GUI-Ebenen.")

    try:
        rendered = _render(doc, w, h)
    except (core.RuiError, OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        return stop("Lokale Vorschau nicht verfügbar. " + str(exc)[:500])
    images = rendered.get("images") if isinstance(rendered, dict) else None
    if not isinstance(images, list) or len(images) != 1 or not isinstance(images[0], dict):
        return stop("Keine eindeutige lokale Vorschau erhalten.")
    shot = images[0]
    if not all(type(shot.get(k)) is int for k in ("w", "h")) or shot["w"] != w or shot["h"] != h:
        return stop("Browser und Studio haben unterschiedliche Viewportgrössen.")
    result["image"] = shot.get("out")
    result["rendererNotes"] = [str(n)[:350] for n in (shot.get("log") or [])[:30]]
    if shot.get("errors"):
        return stop("Fehler im Browser-Renderer. " + str(shot["errors"])[:500])
    layout = shot.get("layout")
    visible = shot.get("visible")
    if (not isinstance(layout, list) or not isinstance(visible, list)
            or not all(map(_identifier, visible))):
        return stop("Browser-Messung ohne Ebenen oder Sichtbarkeitsdaten.")
    visible = set(visible)
    browser, dup_browser, bad_browser = _index(layout)
    studio, dup_studio, bad_studio = _index(m["elements"])
    ambiguous = dup_browser | dup_studio
    result["duplicateIds"] = sorted(ambiguous)
    result["invalidRecords"] = {"browser": bad_browser, "studio": bad_studio}
    result["missingInStudio"] = sorted((browser.keys() | expected.keys()) - studio.keys())
    result["missingInBrowser"] = sorted((studio.keys() | expected.keys()) - browser.keys())
    result["missingInBoth"] = sorted(expected.keys() - studio.keys() - browser.keys())
    sources = Counter()

    def skip(key, fields, reason):
        result["skippedCount"] += 1
        if len(result["skipped"]) < DETAIL_LIMIT:
            result["skipped"].append({"id": key, "fields": fields, "reason": reason})

    def verify(key, field, left, right, eps=None):
        if left is None or right is None or (eps is not None and not (_number(left) and _number(right))):
            skip(key, [field], "Messwert fehlt oder ist ungültig.")
            return
        result["checkedFields"] += 1
        delta = right-left if eps is not None else None
        if (abs(delta) <= eps if eps is not None else left == right):
            return
        result["differenceCount"] += 1
        if len(result["differences"]) < DETAIL_LIMIT:
            row = {"id":key, "field":field, "browser":left, "studio":right}
            if delta is not None:
                row["delta"] = round(delta, 6)
            result["differences"].append(row)

    for key in sorted((browser.keys() & studio.keys()) - ambiguous):
        b, s = browser[key], studio[key]
        screen = b.get("screen")
        if (not _identifier(screen) or screen not in roots_by_id or not _identifier(s.get("screen"))
                or s["screen"] not in roots_by_id or key in expected and expected[key][0] != screen):
            skip(key, ["screen"], "Bildschirmzuordnung fehlt oder passt nicht zum Dokument.")
            continue
        verify(key, "screen", screen, s["screen"])
        if screen != s["screen"]:
            continue
        if not _identifier(b.get("class")) or not _identifier(s.get("class")):
            skip(key, ["class"], "Roblox-Klasse fehlt.")
            continue
        verify(key, "class", b["class"], s["class"])
        if b["class"] != s["class"]:
            continue
        if b["class"] not in GUI or key in expected and expected[key][1] != b["class"]:
            skip(key, ["class"], "GUI-Klasse unbekannt oder abweichend vom Dokument.")
            continue
        if type(s.get("effectiveVisible")) is not bool:
            skip(key, ["effectiveVisible"], "Lokales Visible allein berücksichtigt keine Vorfahren.")
            continue
        shown = key in visible and b.get("screenEnabled", True)
        verify(key, "effectiveVisible", shown, s["effectiveVisible"])
        result["compared"] += 1
        if not shown or not s["effectiveVisible"]:
            if not shown and not s["effectiveVisible"]:
                result["hidden"].append(key)
            continue
        result["visibleCompared"] += 1
        if "zIndex" in b or "zIndex" in s:
            verify(key, "zIndex", b.get("zIndex"), s.get("zIndex"), 0)
        if b["class"] in ("ImageLabel", "ImageButton"):
            verify(key, "imageT", b.get("imageT"), s.get("imageT"), 1e-5)
            verify(key, "imageColor", _hex(b.get("imageColor")), _hex(s.get("imageColor")))

        for field in ("x", "y", "w", "h"):
            verify(key, field, b.get(field), s.get(field), tolerance)
        bg_ok = all(_number(row.get("bgT")) and 0 <= row["bgT"] <= 1 for row in (b,s))
        if bg_ok:
            verify(key, "bgT", b["bgT"], s["bgT"], 1e-5)
            if b["bgT"] < 1 and s["bgT"] < 1:
                verify(key, "bg", _hex(b.get("bg")), _hex(s.get("bg")))
        else:
            skip(key, ["bgT", "bg"], "Transparenz nicht angegeben oder ausserhalb von 0–1.")
        if b["class"] == "ScrollingFrame":
            verify(key, "canvasH", b.get("canvasH"), s.get("canvasH"), tolerance)
        if "corner" in b or "corner" in s:
            left, right = _corner(b.get("corner")), _corner(s.get("corner"))
            if left and right:
                verify(key, "corner.scale", left[0], right[0], 1e-5)
                verify(key, "corner.offset", left[1], right[1], tolerance)
            else:
                skip(key, ["corner"], "Eckradius nur einseitig oder unlesbar gemessen.")
        if b["class"] not in TEXT:
            continue
        for field in ("text", "font", "weight"):
            a, z = b.get(field), s.get(field)
            verify(key, field, a if isinstance(a, str) else None, z if isinstance(z, str) else None)
        verify(key, "textSize", b.get("textSize"), s.get("textSize"), 0)
        verify(key, "textColor", _hex(b.get("textColor")), _hex(s.get("textColor")))
        if s.get("fits") is False:
            result["studioTextOverflow"].append(key)
        source = b.get("tbSource")
        if not b.get("text") and not s.get("text"):
            continue
        if source not in ("browser", "studio-metrics"):
            skip(key, ["tbW","tbH"], "Textgrenzen nicht am sichtbaren Text gemessen.")
            continue
        sources[source] += 1
        for field in ("tbW", "tbH"):
            verify(key, field, b.get(field), s.get(field), tolerance)

    result["textBoundsSources"] = dict(sources)
    result["complete"] = not any((result["missingInStudio"], result["missingInBrowser"], ambiguous,
                                  bad_browser, bad_studio, result["skippedCount"])) and result["visibleCompared"] > 0
    if result["differenceCount"]:
        result["status"] = "different"
        return stop("Messbare Abweichungen zwischen Browser und Studio.")
    if not result["complete"]:
        result["status"] = "incomplete"
        return stop("Messdaten unvollständig oder keine sichtbare Ebene vergleichbar.")
    result.update(ok=True, status="passed")
    return stop("Alle vergleichbaren Messwerte sichtbarer Ebenen liegen innerhalb der Toleranz.")
