"""Vorschau-Matrix und visueller Diff (Ausbaustufe 14).

  matrix(dok)          Geraete x Themes x Sprachen x Datenlagen, alle Bilder beschriftet auf einer Seite
  diff(alt, neu)       beide Fassungen rendern, Unterschiede markieren, geaenderte Knoten/Properties listen
  scenario_doc(...)    Dokument mit einer Datenlage (leer, normal, extrem oder eigene aus `scenarios`)
  pseudo_doc(...)      Dokument mit Pseudo-Sprache (+40 % Textlaenge, Akzente), zeigt Platzprobleme vor jeder Uebersetzung

Gerendert wird mit demselben Renderer wie rui_render. Bilder und Seiten liegen unter out/matrix/ bzw. out/diff/.
"""
import copy
import json
import os
import subprocess
import tempfile

import rui_core as core

DEFAULT_SCENARIOS = ["leer", "normal", "extrem"]
DEFAULT_LOCALES = ["normal", "pseudo"]
DEFAULT_MATRIX_DEVICES = ["desktop", "tablet", "phone"]
TEXT_PROPS = {"Text", "PlaceholderText"}
ACCENTS = str.maketrans("aeiouAEIOUcnsyCNSY", "áéíóúÁÉÍÓÚçñšýÇÑŠÝ")


# ---------------------------------------------------------------- Datenlagen

def _extreme(value, shape=None, key=None):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return 9999999 if value >= 0 else -9999999
    if isinstance(value, str):
        if value.startswith(("rbxassetid://", "rbxasset://", "http")):
            return value
        return (value + " ") * 3 if value else "Sehr langer Beispieltext ohne Ende"
    if isinstance(value, dict):
        return {k: (v if k == key else _extreme(v)) for k, v in value.items()}
    if isinstance(value, list):
        if not value:
            return value
        out = []
        n = max(30, len(value) * 10)
        for i in range(n):
            item = copy.deepcopy(value[i % len(value)])
            if isinstance(item, dict):
                item = _extreme(item, key=key)
                if key and key in item:
                    item[key] = f"{item[key]}-{i}"
            else:
                item = _extreme(item)
            out.append(item)
        return out
    return value


def _empty(var):
    t = var["type"]
    return {"list": [], "record": {}, "number": 0, "string": "", "boolean": False}[t]


def _repeat_keys(doc):
    keys = {}

    def walk(n):
        r = n.get("repeat")
        if r and r.get("key"):
            keys[r["$state"]] = r["key"]
        for c in n.get("children", []):
            walk(c)
    for s in doc.get("screens") or [doc["root"]]:
        walk(s)
    return keys


def scenario_doc(doc, scenario):
    """Kopie des Dokuments, in der jede externe/mock-Variable den Wert der Datenlage als mock traegt."""
    d = copy.deepcopy(doc)
    if scenario in (None, "normal"):
        return d
    keys = _repeat_keys(d)
    for name, var in d.get("state", {}).get("variables", {}).items():
        own = (var.get("scenarios") or {})
        if scenario in own:
            var["mock"] = own[scenario]
            continue
        if var.get("source", "local") == "local":
            continue
        base = var.get("mock", var.get("default"))
        if scenario == "leer":
            var["mock"] = _empty(var)
        elif scenario == "extrem" and base is not None:
            var["mock"] = _extreme(base, key=keys.get(name))
    return d


# ---------------------------------------------------------------- Pseudo-Sprache

def pseudo(text):
    """[Ťéxt~~~]: Akzente plus 40 % Laenge, damit Abschneiden und Ueberlaeufe sichtbar werden.
    Platzhalter wie {value} bleiben erhalten."""
    if not text:
        return text
    out, i = [], 0
    while i < len(text):
        if text[i] == "{":
            j = text.find("}", i)
            if j > 0:
                out.append(text[i:j + 1])
                i = j + 1
                continue
        out.append(text[i].translate(ACCENTS))
        i += 1
    s = "".join(out)
    pad = max(1, round(len(text) * 0.4) - 2)
    return "[" + s + "~" * pad + "]"


def pseudo_doc(doc):
    d = copy.deepcopy(doc)

    def walk(n):
        props = n.get("properties") or {}
        for k, v in props.items():
            if k not in TEXT_PROPS:
                continue
            if isinstance(v, str):
                props[k] = pseudo(v)
            elif isinstance(v, dict) and v.get("$type") == "LocalizedString":
                v["source"] = pseudo(v["source"])
                v.pop("translations", None)
            elif isinstance(v, dict) and "$state" in v and "format" in v:
                v["format"] = pseudo(v["format"])
        for c in n.get("children", []):
            walk(c)
    for s in d.get("screens") or [d["root"]]:
        walk(s)
    return d


# ---------------------------------------------------------------- Rendern von Varianten

def _resolved(doc, path):
    """Design-Datei einbinden, bevor das Dokument als Temp-Datei (anderer Ordner) gerendert wird."""
    if not doc or not doc.get("imports"):
        return doc
    merged, errs = core._design().resolve(doc, path)
    if errs:
        raise core.RuiError("Design-Datei laesst sich nicht einbinden:\n  " + "\n  ".join(errs))
    return merged


def _render_doc(doc, name, devices, theme, out_dir):
    """Rendert ein Dokument-Objekt (nicht Datei) ueber eine Temp-Datei im Repo (resolve verlangt das)."""
    tmp_dir = os.path.join(core.OUT_DIR, "tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=name + "-", suffix=".json", dir=tmp_dir)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    try:
        return core.render(tmp, devices, theme, out_dir=out_dir)["images"]
    finally:
        os.unlink(tmp)


def _themes(doc):
    th = doc.get("themes")
    return list(th["available"]) if th else [None]


def _font(size):
    from PIL import ImageFont
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf",
              "/System/Library/Fonts/Supplemental/Arial.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def _sheet(cells, cols, out_path, title, thumb_w=480):
    """cells: [(label, png_path)] -> beschriftete Uebersichtsseite."""
    from PIL import Image, ImageDraw
    thumbs = []
    for label, p in cells:
        im = Image.open(p).convert("RGB")
        h = round(im.height * thumb_w / im.width)
        thumbs.append((label, im.resize((thumb_w, h))))
    cell_h = max(t.height for _, t in thumbs) + 34
    rows = (len(thumbs) + cols - 1) // cols
    W, H = cols * (thumb_w + 16) + 16, rows * (cell_h + 12) + 64
    page = Image.new("RGB", (W, H), (24, 26, 34))
    dr = ImageDraw.Draw(page)
    dr.text((16, 16), title, fill=(240, 240, 240), font=_font(24))
    f = _font(15)
    for i, (label, t) in enumerate(thumbs):
        x = 16 + (i % cols) * (thumb_w + 16)
        y = 64 + (i // cols) * (cell_h + 12)
        dr.text((x, y), label, fill=(200, 205, 220), font=f)
        page.paste(t, (x, y + 26))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    page.save(out_path)
    return out_path


def matrix(path, devices=None, themes=None, locales=None, scenarios=None):
    p = core.resolve(path)
    doc = _resolved(core._load_json(p), p)
    name = core.slug(doc.get("meta", {}).get("name") or os.path.basename(p)[:-5])
    devices = _split(devices) or DEFAULT_MATRIX_DEVICES
    themes = _split(themes) or _themes(doc)
    locales = _split(locales) or DEFAULT_LOCALES
    scenarios = _split(scenarios) or DEFAULT_SCENARIOS
    out = os.path.join(core.OUT_DIR, "matrix", name)
    cells, entries, problems = [], [], []
    for sc in scenarios:
        for loc in locales:
            d = scenario_doc(doc, sc)
            if loc == "pseudo":
                d = pseudo_doc(d)
            for th in themes:
                sub = os.path.join(out, "img", f"{sc}-{loc}" + (f"-{th}" if th else ""))
                for img in _render_doc(d, name, devices, th, sub):
                    label = f"{img['device']} · {th or 'Standard'} · {loc} · {sc}"
                    cells.append((label, os.path.join(core.ROOT, img["out"]) if not os.path.isabs(img["out"]) else img["out"]))
                    entries.append({"device": img["device"], "theme": th, "locale": loc, "scenario": sc, "out": img["out"],
                                    "errors": img.get("errors", [])})
                    if img.get("errors"):
                        problems.append(f"{label}: {'; '.join(img['errors'])}")
    sheet = _sheet(cells, len(devices), os.path.join(out, "matrix.png"),
                   f"{doc.get('meta', {}).get('name', name)}: {len(cells)} Bilder (Geraet x Theme x Sprache x Datenlage)")
    with open(os.path.join(out, "matrix.json"), "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=1)
    return {"sheet": core.rel(sheet), "count": len(cells), "devices": devices, "themes": themes, "locales": locales,
            "scenarios": scenarios, "problems": problems}


def _split(v):
    if v is None:
        return None
    if isinstance(v, str):
        v = [x.strip() for x in v.split(",") if x.strip()]
    return [None if x in ("", "none", "standard") else x for x in v] or None


# ---------------------------------------------------------------- Diff

def _index(doc):
    nodes = {}

    def walk(n, parent, i):
        nodes[n["id"]] = {"node": n, "parent": parent, "index": i}
        for j, c in enumerate(n.get("children", [])):
            walk(c, n["id"], j)
    for i, s in enumerate(doc.get("screens") or [doc["root"]]):
        walk(s, None, i)
    return nodes


def _short(v):
    t = json.dumps(v, ensure_ascii=False, sort_keys=True)
    return t if len(t) <= 80 else t[:77] + "..."


def doc_changes(old, new):
    """Liste geaenderter Knoten, Properties, Tokens und Regeln (nach id)."""
    out = []
    a, b = _index(old), _index(new)
    for i in sorted(set(a) - set(b)):
        out.append(f"Knoten entfernt: {i}")
    for i in sorted(set(b) - set(a)):
        out.append(f"Knoten neu: {i} ({b[i]['node']['className']})")
    for i in sorted(set(a) & set(b)):
        na, nb = a[i]["node"], b[i]["node"]
        if a[i]["parent"] != b[i]["parent"]:
            out.append(f"{i}: verschoben von {a[i]['parent']} nach {b[i]['parent']}")
        elif a[i]["index"] != b[i]["index"]:
            out.append(f"{i}: Reihenfolge {a[i]['index']} -> {b[i]['index']}")
        for field in ("className", "name", "tags", "styleLink", "repeat", "events"):
            if na.get(field) != nb.get(field):
                out.append(f"{i}.{field}: {_short(na.get(field))} -> {_short(nb.get(field))}")
        pa, pb = na.get("properties") or {}, nb.get("properties") or {}
        for k in sorted(set(pa) | set(pb)):
            if pa.get(k) != pb.get(k):
                out.append(f"{i}.{k}: {_short(pa.get(k))} -> {_short(pb.get(k))}")
    sa = {s["id"]: s for s in old.get("stylesheets", [])}
    sb = {s["id"]: s for s in new.get("stylesheets", [])}
    for sid in sorted(set(sa) | set(sb)):
        x, y = sa.get(sid, {}), sb.get(sid, {})
        ta, tb = x.get("tokens", {}), y.get("tokens", {})
        for k in sorted(set(ta) | set(tb)):
            if ta.get(k) != tb.get(k):
                out.append(f"Token {sid}.{k}: {_short(ta.get(k))} -> {_short(tb.get(k))}")
        ra, rb = {r["id"]: r for r in _rules(x.get("rules", []))}, {r["id"]: r for r in _rules(y.get("rules", []))}
        for rid in sorted(set(ra) | set(rb)):
            if rid not in ra:
                out.append(f"Regel neu: {rid} '{rb[rid]['selector']}'")
            elif rid not in rb:
                out.append(f"Regel entfernt: {rid}")
            else:
                for k in ("selector", "priority", "properties"):
                    if ra[rid].get(k) != rb[rid].get(k):
                        out.append(f"Regel {rid}.{k}: {_short(ra[rid].get(k))} -> {_short(rb[rid].get(k))}")
    for part in ("state", "actions", "animations", "assets", "signals", "themes"):
        if old.get(part) != new.get(part):
            out.append(f"Abschnitt {part} geaendert")
    return out


def _rules(rules):
    for r in rules:
        yield r
        yield from _rules(r.get("rules", []))


def _git_head(path):
    relp = os.path.relpath(path, core.ROOT).replace(os.sep, "/")
    r = subprocess.run(["git", "show", f"HEAD:{relp}"], capture_output=True, text=True, encoding="utf-8", cwd=core.ROOT)
    if r.returncode != 0:
        raise core.RuiError(f"Kein Git-Stand fuer {relp} (HEAD): {r.stderr.strip()[:200]}")
    return json.loads(r.stdout)


def pixel_diff(a_path, b_path, out_path, threshold=24, cell=16):
    """Nebeneinander: alt | neu | neu mit rot markierten Zellen. Gibt Anteil geaenderter Pixel und Kaesten zurueck."""
    from PIL import Image, ImageChops, ImageDraw
    a = Image.open(a_path).convert("RGB")
    b = Image.open(b_path).convert("RGB")
    if a.size != b.size:
        b = b.resize(a.size)
    diff = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > threshold else 0)
    changed = diff.histogram()[255]
    W, H = a.size
    boxes = []
    for y in range(0, H, cell):
        for x in range(0, W, cell):
            if diff.crop((x, y, min(x + cell, W), min(y + cell, H))).getbbox():
                boxes.append((x, y, min(x + cell, W), min(y + cell, H)))
    marked = b.copy()
    dr = ImageDraw.Draw(marked, "RGBA")
    for bx in boxes:
        dr.rectangle(bx, fill=(255, 40, 40, 70), outline=(255, 40, 40, 255))
    page = Image.new("RGB", (W * 3 + 32, H + 40), (24, 26, 34))
    pd = ImageDraw.Draw(page)
    f = _font(20)
    for i, (label, im) in enumerate((("alt", a), ("neu", b), ("Unterschiede", marked))):
        x = i * (W + 16)
        pd.text((x + 4, 8), label, fill=(230, 230, 230), font=f)
        page.paste(im, (x, 40))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    page.save(out_path)
    bbox = diff.getbbox()
    return {"changedPixels": changed, "ratio": round(changed / (W * H), 6), "bbox": list(bbox) if bbox else None,
            "cells": len(boxes), "image": out_path}


def diff(old_path, new_path=None, devices=None, theme=None, out_dir=None):
    """Vergleicht zwei Fassungen eines Dokuments. Ohne new_path: old_path gegen den letzten Git-Stand (HEAD)."""
    if new_path is None:
        new_p = core.resolve(old_path)
        new = _resolved(core._load_json(new_p), new_p)
        old = _resolved(_git_head(new_p), new_p)
        label = "HEAD"
    else:
        old = _resolved(core._load_json(core.resolve(old_path)), core.resolve(old_path))
        new_p = core.resolve(new_path)
        new = _resolved(core._load_json(new_p), new_p)
        label = core.rel(core.resolve(old_path))
    name = core.slug(new.get("meta", {}).get("name") or os.path.basename(new_p)[:-5])
    devices = _split(devices) or ["desktop", "phone"]
    themes = [theme] if theme else _themes(new)
    out = core.resolve(out_dir, must_exist=False) if out_dir else os.path.join(core.OUT_DIR, "diff", name)
    images = []
    for th in themes:
        ia = _render_doc(old, name + "-alt", devices, th, os.path.join(out, "alt"))
        ib = _render_doc(new, name + "-neu", devices, th, os.path.join(out, "neu"))
        for x, y in zip(ia, ib):
            pa = x["out"] if os.path.isabs(x["out"]) else os.path.join(core.ROOT, x["out"])
            pb = y["out"] if os.path.isabs(y["out"]) else os.path.join(core.ROOT, y["out"])
            r = pixel_diff(pa, pb, os.path.join(out, f"diff-{x['device']}{'-' + th if th else ''}.png"))
            r["image"] = core.rel(r["image"])
            images.append({"device": x["device"], "theme": th, **r})
    changes = doc_changes(old, new)
    res = {"against": label, "changed": any(i["changedPixels"] for i in images) or bool(changes),
           "changes": changes, "images": images}
    with open(os.path.join(out, "diff.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    return res
