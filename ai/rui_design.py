"""Design-Datei eines Spiels (Issue #13, Stufe 1).

  show(pfad)                             Tokens, Themes und StyleSheets einer Design-Datei oder eines Dokuments mit imports
  extract(dok, design=, into=, out=)     Tokens, Themes und Library-StyleSheets eines Dokuments in eine Design-Datei
                                         ziehen und im Dokument durch imports ersetzen. Gibt es die Design-Datei schon,
                                         wird sie ergaenzt (gleiche Werte werden zusammengelegt, Widersprueche gemeldet).
"""
import json
import os

import rui_core as core

DESIGN_DIR = "design"
EXAMPLES = os.path.join(core.ROOT, "schema", "examples")


def _dm():
    return core._design()


def default_design_path(doc, into=None):
    if into:
        root, cfg = core.load_project(into)
        if cfg.get("design"):
            return os.path.realpath(os.path.join(root, cfg["design"]))
        return os.path.join(root, DESIGN_DIR, core.slug(doc["meta"]["name"]) + ".design.json")
    return os.path.join(core.ROOT, DESIGN_DIR, core.slug(doc["meta"]["name"]) + ".design.json")


def extract(path, design=None, into=None, out=None, name=None):
    p = core.resolve(path)
    doc = core._load_json(p)
    target = core.resolve(out, must_exist=False) if out else p
    if os.path.realpath(target).startswith(os.path.realpath(EXAMPLES) + os.sep):
        raise core.RuiError("schema/examples/ sind Referenzen und bleiben unveraendert: mit --out ein neues Dokument angeben")
    if not target.endswith(".json"):
        raise core.RuiError("Dokumente enden auf .json")
    dpath = core.resolve(design, must_exist=False) if design else default_design_path(doc, into)
    if not dpath.endswith(".design.json"):
        raise core.RuiError("Design-Dateien enden auf .design.json")
    dm = _dm()
    existing = None
    if os.path.exists(dpath):
        try:
            existing = dm.load_design(dpath)
        except dm.DesignError as e:
            raise core.RuiError(str(e))
    try:
        new_doc, new_design = dm.extract(doc, target, dpath, existing,
                                         name=name or os.path.basename(dpath)[:-len(".design.json")])
    except dm.DesignError as e:
        raise core.RuiError(str(e))
    errs = dm.schema_errors(new_design)
    if errs:
        raise core.RuiError("Design-Datei waere ungueltig:\n  " + "\n  ".join(errs))
    moved = [s["id"] for s in doc.get("stylesheets", []) if s["role"] in dm.DESIGN_ROLES]
    core._write_atomic(dpath, json.dumps(new_design, indent=2, ensure_ascii=False) + "\n")
    core._write_atomic(target, json.dumps(new_doc, indent=2, ensure_ascii=False) + "\n")
    res = core.validate(core.rel(target))
    return {"design": core.rel(dpath), "document": core.rel(target), "moved": moved,
            "merged": existing is not None, "imports": new_doc["imports"], **res}


def show(path):
    p = core.resolve(path)
    data = core._load_json(p)
    dm = _dm()
    if p.endswith(".design.json"):
        design = data
    else:
        if not data.get("imports"):
            raise core.RuiError("Dokument hat keine imports (keine Design-Datei eingebunden)")
        design = dm.load_design(dm.import_path(p, data["imports"][0]))
    sheets = []
    for s in design.get("stylesheets", []):
        sheets.append({"id": s["id"], "role": s["role"], "tokens": sorted(s.get("tokens", {})),
                       "rules": len(s.get("rules", []))})
    return {"name": design["name"], "themes": design.get("themes"), "imageStyle": design.get("imageStyle"),
            "stylesheets": sheets,
            "hint": "Nur diese Tokens benutzen ({\"$token\": \"Name\"}); Theme-Namen (z. B. Primary) vor Grundfarben."}


# ---------------------------------------------------------------- Galerie (Stufe 2, Punkt 10)

def _gallery_doc(design, design_path, doc_dir):
    comps = design.get("components", {})
    sheets = design.get("stylesheets", [])
    derives = [{"stylesheet": s["id"]} for s in sheets if s["role"] in ("tokens", "library")]
    if design.get("themes"):
        derives.append({"activeTheme": True})
    cells = []
    for cname in sorted(comps):
        comp = comps[cname]
        for variant in [None] + sorted(comp.get("variants", {})):
            cid = core.slug(f"{cname}-{variant or 'standard'}")
            use = {"name": cname}
            if variant:
                use["variant"] = variant
            cells.append({"id": f"cell-{cid}", "className": "Frame", "name": f"{cname}_{variant or 'standard'}",
                          "properties": {"BackgroundTransparency": 1},
                          "children": [
                              {"id": f"label-{cid}", "className": "TextLabel", "name": "Label",
                               "properties": {"Text": f"{cname} · {variant or 'standard'}", "Size": {"$type": "UDim2", "value": [1, 0, 0, 20]},
                                              "BackgroundTransparency": 1, "TextSize": 14,
                                              "TextColor3": {"$type": "Color3", "value": "#9AA3B5"}}},
                              {"id": f"use-{cid}", "className": comp["root"]["className"], "name": cname,
                               "properties": {"Size": {"$type": "UDim2", "value": [0.9, 0, 0, 56]},
                                              "Position": {"$type": "UDim2", "value": [0.05, 0, 0, 28]}},
                               "component": use}]})
    rel = os.path.relpath(design_path, doc_dir).replace(os.sep, "/")
    return {"schemaVersion": 2, "target": "roblox", "meta": {"name": f"{design['name']}-galerie"}, "imports": [rel],
            "stylesheets": [{"id": "gallery", "name": "Gallery", "role": "design", "derives": derives}],
            "root": {"id": "gallery-gui", "className": "ScreenGui", "name": "Gallery", "styleLink": "gallery",
                     "children": [{"id": "gallery-bg", "className": "Frame", "name": "Background",
                                   "properties": {"Size": {"$type": "UDim2", "value": [1, 0, 1, 0]},
                                                  "BackgroundColor3": {"$type": "Color3", "value": "#12141C"}},
                                   "children": [{"id": "gallery-grid", "className": "UIGridLayout", "name": "Grid",
                                                 "properties": {"CellSize": {"$type": "UDim2", "value": [0, 300, 0, 100]},
                                                                "CellPadding": {"$type": "UDim2", "value": [0, 16, 0, 16]},
                                                                "SortOrder": {"$type": "Enum", "enum": "SortOrder", "value": "LayoutOrder"}}},
                                                {"id": "gallery-pad", "className": "UIPadding", "name": "Padding",
                                                 "properties": {k: {"$type": "UDim", "value": [0, 24]} for k in
                                                                ("PaddingTop", "PaddingLeft", "PaddingRight", "PaddingBottom")}}]
                                   + [dict(c, properties={**c["properties"], "LayoutOrder": i + 1}) for i, c in enumerate(cells)]}]}}


def gallery(path, device=None):
    """Jede Komponente in jeder Variante und jedem Theme auf einer Seite (out/gallery/<name>/galerie.png)."""
    import rui_visual
    p = core.resolve(path)
    dm = _dm()
    if p.endswith(".design.json"):
        dpath = p
    else:
        data = core._load_json(p)
        if not data.get("imports"):
            raise core.RuiError("Dokument hat keine imports (keine Design-Datei eingebunden)")
        dpath = dm.import_path(p, data["imports"][0])
    design = dm.load_design(dpath)
    if not design.get("components"):
        raise core.RuiError("Die Design-Datei hat keine components")
    out = os.path.join(core.OUT_DIR, "gallery", core.slug(design["name"]))
    os.makedirs(out, exist_ok=True)
    gdoc_path = os.path.join(out, "galerie.json")
    core._write_atomic(gdoc_path, json.dumps(_gallery_doc(design, dpath, out), indent=2, ensure_ascii=False) + "\n")
    v = core.validate(core.rel(gdoc_path))
    errs = [e for e in v["errors"] if not e.startswith("V10")]  # Galerie ist kein Spiel-UI: Sperrzonen egal
    if errs:
        raise core.RuiError("Galerie-Dokument ungueltig:\n  " + "\n  ".join(errs))
    themes = (design.get("themes") or {}).get("available") or [None]
    if not device:
        n = sum(1 + len(c.get("variants", {})) for c in design["components"].values())
        device = f"1280x{max(240, 48 + -(-n // 3) * 116)}"
    cells = []
    for th in themes:
        img = core.render(core.rel(gdoc_path), [device], th, out_dir=out)["images"][0]["out"]
        cells.append((th or "ohne Theme", os.path.join(core.ROOT, img) if not os.path.isabs(img) else img))
    sheet = rui_visual._sheet(cells, min(2, len(cells)), os.path.join(out, "galerie.png"),
                              f"{design['name']}: {len(design['components'])} Komponente(n)", thumb_w=720)
    return {"sheet": core.rel(sheet), "document": core.rel(gdoc_path), "themes": themes,
            "components": sorted(design["components"]), "warnings": [w for w in v["warnings"] if not w.startswith("W12")]}
