"""Design-Dateien (Issue #13, Stufe 1): gemeinsame Tokens, Themes und Library-StyleSheets eines Spiels.

Ein Dokument nennt die Design-Datei unter `imports` (Pfad relativ zum Dokument). `resolve()` liefert
eine zusammengefuehrte Kopie, mit der Validator, Renderer und Exporter wie mit einem normalen
Dokument arbeiten. Was importiert wurde, steht danach in `extensions["rui.design"]`, damit der
Exporter die importierten StyleSheets nicht in jede UI kopiert, sondern aus dem Modul `_Design` holt.

Ein Dokument ohne `imports` bleibt unveraendert (resolve gibt es unveraendert zurueck).
"""
import copy
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
DOC_SCHEMA = os.path.join(HERE, "roblox-ui-document.schema.json")
DESIGN_SCHEMA = os.path.join(HERE, "rui.design.schema.json")
EXT_KEY = "rui.design"
# Rollen, die in eine Design-Datei gehoeren (design-Sheets mit den Regeln einer UI bleiben im Dokument)
DESIGN_ROLES = ("tokens", "theme", "library")


class DesignError(Exception):
    pass


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def schema_errors(design):
    """Prueft eine Design-Datei gegen rui.design.schema.json (die $defs kommen aus dem Dokument-Schema)."""
    import jsonschema
    from referencing import Registry, Resource
    doc_schema = _load(DOC_SCHEMA)
    reg = Registry().with_resource(doc_schema["$id"], Resource.from_contents(doc_schema))
    ds = _load(DESIGN_SCHEMA)
    # relativer $ref in rui.design.schema.json wird gegen dessen $id aufgeloest
    reg = reg.with_resource(ds["$id"].rsplit("/", 1)[0] + "/roblox-ui-document.schema.json", Resource.from_contents(doc_schema))
    v = jsonschema.Draft202012Validator(ds, registry=reg)
    return [f"{'/'.join(str(x) for x in e.absolute_path) or '(root)'}: {e.message[:300]}" for e in v.iter_errors(design)]


def import_path(doc_path, imp):
    base = os.path.dirname(os.path.abspath(doc_path)) if doc_path else os.getcwd()
    return os.path.realpath(imp if os.path.isabs(imp) else os.path.join(base, imp))


def load_design(path):
    if not os.path.exists(path):
        raise DesignError(f"Design-Datei nicht gefunden: {path}")
    try:
        design = _load(path)
    except json.JSONDecodeError as e:
        raise DesignError(f"Design-Datei {path}: kein gueltiges JSON ({e})")
    errs = schema_errors(design)
    if errs:
        raise DesignError(f"Design-Datei {path} ungueltig:\n  " + "\n  ".join(errs))
    return design


def resolve(doc, doc_path=None, expand_components=True):
    """(zusammengefuehrtes Dokument, Fehlerliste). Fehler beginnen mit 'V12' (Import) bzw. 'V13' (Komponenten).
    expand_components=False laesst Komponenten-Knoten stehen (React-Export ruft dann die Komponente auf)."""
    imports = doc.get("imports") or []
    if not imports:
        if uses_components(doc):
            errs = []
            expand(copy.deepcopy(doc), {}, errs)
            return doc, errs
        return doc, []
    errs = []
    merged = copy.deepcopy(doc)
    merged.pop("imports")  # aufgeloest; was importiert wurde, steht in extensions["rui.design"]
    own_ids = {s["id"] for s in doc.get("stylesheets", [])}
    sheets, info, components = [], None, {}
    for imp in imports:
        path = import_path(doc_path, imp)
        try:
            design = load_design(path)
        except DesignError as e:
            errs.append(f"V12 imports '{imp}': {e}")
            continue
        for s in design.get("stylesheets", []):
            if s["id"] in own_ids:
                errs.append(f"V12 StyleSheet-id '{s['id']}' gibt es im Dokument und in der Design-Datei '{imp}'")
        sheets += design.get("stylesheets", [])
        components.update(design.get("components", {}))
        if design.get("themes"):
            if doc.get("themes"):
                errs.append(f"V12 themes stehen im Dokument und in der Design-Datei '{imp}': nur an einer Stelle")
            else:
                merged["themes"] = copy.deepcopy(design["themes"])
        info = {"import": imp, "path": path, "name": design["name"],
                "sheets": [s["id"] for s in design.get("stylesheets", [])],
                "themes": bool(design.get("themes")),
                "imageStyle": design.get("imageStyle")}
    merged["stylesheets"] = copy.deepcopy(sheets) + merged.get("stylesheets", [])
    if info:
        info["components"] = sorted(components)
        merged.setdefault("extensions", {})[EXT_KEY] = info
    if not errs:
        errs += definition_errors(components)
    if not errs and expand_components:
        expand(merged, components, errs)
    elif not errs:
        errs += [e for n in _all_nodes(merged) if "component" in n for e in usage_errors(n, components)]
    return merged, errs


def resolve_file(doc_path):
    return resolve(_load(doc_path), doc_path)


def info_of(doc):
    return (doc.get("extensions") or {}).get(EXT_KEY)


# ---------------------------------------------------------------- Umzugshilfe

def _merge_sheet(existing, new, errs):
    """Gleiche id in Design-Datei und Dokument: Tokens vereinigen, Widersprueche melden."""
    if existing.get("role") != new.get("role"):
        errs.append(f"StyleSheet '{new['id']}': Rolle {new.get('role')} statt {existing.get('role')}")
        return
    for k, v in new.get("tokens", {}).items():
        old = existing.setdefault("tokens", {}).get(k)
        if old is None:
            existing["tokens"][k] = copy.deepcopy(v)
        elif old != v:
            errs.append(f"StyleSheet '{new['id']}', Token {k}: {json.dumps(old)} in der Design-Datei, {json.dumps(v)} im Dokument")
    if new.get("rules") and new.get("rules") != existing.get("rules"):
        errs.append(f"StyleSheet '{new['id']}': Regeln weichen von der Design-Datei ab")
    if new.get("derives", []) != existing.get("derives", []):
        errs.append(f"StyleSheet '{new['id']}': derives weichen von der Design-Datei ab")
    if existing.get("tokens"):
        existing["tokens"] = dict(sorted(existing["tokens"].items()))


def extract(doc, doc_path, design_path, existing=None, name=None):
    """Zieht tokens-, theme- und library-StyleSheets, themes und meta.imageStyle in eine Design-Datei.
    existing = schon vorhandene Design-Datei (wird ergaenzt). Gibt (neues Dokument, Design) zurueck."""
    if doc.get("imports"):
        raise DesignError("Dokument hat schon imports")
    errs = []
    design = copy.deepcopy(existing) if existing else {
        "$schema": os.path.relpath(DESIGN_SCHEMA, os.path.dirname(os.path.abspath(design_path))).replace(os.sep, "/"),
        "designVersion": 1, "name": name or doc["meta"]["name"], "stylesheets": []}
    by_id = {s["id"]: s for s in design["stylesheets"]}
    keep = []
    for s in doc.get("stylesheets", []):
        if s["role"] not in DESIGN_ROLES:
            keep.append(s)
        elif s["id"] in by_id:
            _merge_sheet(by_id[s["id"]], s, errs)
        else:
            design["stylesheets"].append(copy.deepcopy(s))
            by_id[s["id"]] = design["stylesheets"][-1]
    if doc.get("themes"):
        if design.get("themes") and design["themes"] != doc["themes"]:
            errs.append(f"themes: {json.dumps(design['themes'])} in der Design-Datei, {json.dumps(doc['themes'])} im Dokument")
        design.setdefault("themes", copy.deepcopy(doc["themes"]))
    style = doc.get("meta", {}).get("imageStyle")
    if style:
        if design.get("imageStyle") and design["imageStyle"] != style:
            errs.append("meta.imageStyle weicht von imageStyle der Design-Datei ab")
        design.setdefault("imageStyle", style)
    if errs:
        raise DesignError("Design-Datei und Dokument passen nicht zusammen:\n  " + "\n  ".join(errs))
    new = {}
    rel = os.path.relpath(os.path.abspath(design_path), os.path.dirname(os.path.abspath(doc_path))).replace(os.sep, "/")
    for k, v in doc.items():
        if k == "stylesheets":
            continue
        if k == "themes":
            continue
        new[k] = copy.deepcopy(v)
        if k == "meta":
            new["imports"] = [rel]
            new["meta"].pop("imageStyle", None)
    if keep:
        new["stylesheets"] = copy.deepcopy(keep)
    return new, design


# ---------------------------------------------------------------- Komponenten (Stufe 2)
INPUT_TYPES = ("string", "number", "boolean", "Content", "Color3", "event")


def _is_input(v):
    return isinstance(v, dict) and set(v) == {"$input"}


def _inputs_used(obj, out):
    if _is_input(obj):
        out.add(obj["$input"])
    elif isinstance(obj, dict):
        for v in obj.values():
            _inputs_used(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _inputs_used(v, out)
    return out


def _walk_nodes(node):
    yield node
    for ch in node.get("children", []):
        yield from _walk_nodes(ch)


def definition_errors(components):
    """Pruefungen an den Definitionen selbst (Stufe 2, Punkt 9)."""
    errs = []
    for name, comp in (components or {}).items():
        inputs = comp.get("inputs", {})
        root = comp["root"]
        used = _inputs_used(root, set())
        for u in sorted(used - set(inputs)):
            errs.append(f"V13 Komponente {name}: Eingabe '{u}' benutzt, aber nicht unter inputs deklariert")
        ids = set()
        for n in _walk_nodes(root):
            if n.get("id") in ids:
                errs.append(f"V13 Komponente {name}: id '{n.get('id')}' doppelt")
            ids.add(n.get("id"))
            if "repeat" in n or "component" in n:
                errs.append(f"V13 Komponente {name}, {n.get('id')}: repeat und verschachtelte Komponenten sind (noch) nicht erlaubt")
            if '"$state"' in json.dumps(n.get("properties", {})) or '"$state"' in json.dumps(n.get("tags", [])):
                errs.append(f"V13 Komponente {name}, {n.get('id')}: $state in einer Komponente; Werte kommen ueber inputs")
            for ev, lst in (n.get("events") or {}).items():
                for a in lst:
                    if not _is_input(a):
                        errs.append(f"V13 Komponente {name}, {n.get('id')}.{ev}: Events nur ueber eine Eingabe vom Typ event ({{\"$input\": ...}})")
                    elif inputs.get(a["$input"], {}).get("type") != "event":
                        errs.append(f"V13 Komponente {name}, {n.get('id')}.{ev}: Eingabe '{a['$input']}' ist nicht vom Typ event")
        for iname, spec in inputs.items():
            if spec.get("type") == "event" and "default" in spec:
                errs.append(f"V13 Komponente {name}: Eingabe '{iname}' (event) hat keinen default")
    return errs


def _type_ok(t, v):
    if isinstance(v, dict) and "$state" in v:
        return t != "event"
    if t == "string":
        return isinstance(v, str) or (isinstance(v, dict) and v.get("$type") == "LocalizedString")
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if t == "boolean":
        return isinstance(v, bool)
    if t == "Content":
        return isinstance(v, str) or (isinstance(v, dict) and ("$asset" in v or v.get("$type") == "Content"))
    if t == "Color3":
        return isinstance(v, dict) and v.get("$type") == "Color3"
    if t == "event":
        return isinstance(v, list) and all(isinstance(x, str) for x in v)
    return False


def usage_errors(node, components):
    """Fehler an einem Knoten mit component (unbekannt, Variante, Eingaben, Klasse)."""
    use = node["component"]
    name = use["name"]
    where = f"{node['id']} (Komponente {name})"
    comp = (components or {}).get(name)
    if comp is None:
        return [f"V13 {where}: Komponente unbekannt" + (f" (bekannt: {', '.join(sorted(components))})" if components else " (keine Design-Datei mit components eingebunden)")]
    errs = []
    if use.get("variant") and use["variant"] not in comp.get("variants", {}):
        errs.append(f"V13 {where}: Variante '{use['variant']}' unbekannt (bekannt: {', '.join(sorted(comp.get('variants', {}))) or 'keine'})")
    inputs = comp.get("inputs", {})
    for k, v in (use.get("props") or {}).items():
        if k not in inputs:
            errs.append(f"V13 {where}: Eingabe '{k}' gibt es nicht (bekannt: {', '.join(sorted(inputs)) or 'keine'})")
        elif not _type_ok(inputs[k]["type"], v):
            errs.append(f"V13 {where}: Eingabe '{k}' erwartet {inputs[k]['type']}, bekommen {json.dumps(v)[:80]}")
    for k, spec in inputs.items():
        if spec.get("required") and k not in (use.get("props") or {}):
            errs.append(f"V13 {where}: Pflicht-Eingabe '{k}' fehlt")
    if node["className"] != comp["root"]["className"]:
        errs.append(f"V13 {where}: className {node['className']}, die Komponente ist ein {comp['root']['className']}")
    if node.get("children"):
        errs.append(f"V13 {where}: ein Komponenten-Knoten hat keine eigenen Kinder (die kommen aus der Definition)")
    if node.get("events"):
        errs.append(f"V13 {where}: Events ueber Eingaben vom Typ event uebergeben, nicht direkt am Knoten")
    return errs


def _subst(obj, values):
    """$input ersetzen; fehlt der Wert, verschwindet der Eintrag (None)."""
    if _is_input(obj):
        return copy.deepcopy(values.get(obj["$input"]))
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            nv = _subst(v, values)
            if nv is not None:
                out[k] = nv
        return out
    if isinstance(obj, list):
        out = []
        for v in obj:
            if _is_input(v) and isinstance(values.get(v["$input"]), list):
                out.extend(values[v["$input"]])  # event: Liste von Action-ids
                continue
            nv = _subst(v, values)
            if nv is not None:
                out.append(nv)
        return out
    return obj


def instantiate(node, comp):
    """Knoten mit component -> normaler Teilbaum (Vorschau, Validator, Instances-Export)."""
    use = node["component"]
    values = {k: s["default"] for k, s in comp.get("inputs", {}).items() if "default" in s}
    values.update(use.get("props") or {})
    root = _subst(copy.deepcopy(comp["root"]), values)
    prefix = node["id"]
    for n in _walk_nodes(root):
        if n is not root:
            n["id"] = f"{prefix}-{n['id']}"
        n.pop("editor", None)
    root["id"] = prefix
    root["name"] = node.get("name", root.get("name", use["name"]))
    tags = list(root.get("tags", []))
    tags += (comp.get("variants", {}).get(use.get("variant") or "", {}) or {}).get("tags", [])
    tags += node.get("tags", [])
    if tags:
        root["tags"] = list(dict.fromkeys(t for t in tags if isinstance(t, str))) + [t for t in tags if not isinstance(t, str)]
    root.setdefault("properties", {}).update(copy.deepcopy(node.get("properties", {})))
    if not root["properties"]:
        root.pop("properties")
    for k in ("attributes", "conditions", "styleLink", "repeat"):
        if k in node:
            root[k] = copy.deepcopy(node[k])
    return root


def expand(doc, components, errs):
    """Alle Komponenten-Knoten in screens/root einsetzen (in place)."""
    def visit(node):
        kids = node.get("children", [])
        for i, ch in enumerate(kids):
            if "component" in ch:
                e = usage_errors(ch, components)
                errs.extend(e)
                if not e:
                    kids[i] = instantiate(ch, components[ch["component"]["name"]])
                    continue
            visit(ch)
    for s in doc.get("screens") or [doc.get("root")]:
        if s:
            visit(s)
    return doc


def _all_nodes(doc):
    for s in doc.get("screens") or [doc.get("root")]:
        if s:
            yield from _walk_nodes(s)


def components_of(doc_path_or_merged):
    info = info_of(doc_path_or_merged) or {}
    if not info.get("path"):
        return {}
    return load_design(info["path"]).get("components", {})


def uses_components(doc):
    return '"component"' in json.dumps(doc.get("screens") or doc.get("root") or {})
