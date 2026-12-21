"""Local, page-scoped design variables. Persist only concrete Roblox values on nodes."""
from copy import deepcopy
from functools import lru_cache
import math
import re

import rui_core as core


def check(condition, message):
    if not condition:
        raise core.RuiError(message)


def key(value):
    check(isinstance(value, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,79}", value)
          and value not in ("constructor", "prototype", "toString", "valueOf", "hasOwnProperty"),
          "Eindeutige ID mit Buchstaben, Zahlen, - oder _ angeben")
    return value


def title(value):
    check(isinstance(value, str) and 0 < len(value) <= 160 and value.strip()
          and not re.search(r"[\x00-\x1f]", value), "Name mit 1 bis 160 Zeichen angeben")
    return value


def writable(locks, node):
    check(node not in locks, f"Ebene {node} ist durch {locks.get(node)} gesperrt. Zuerst entsperren.")


KINDS = ("color", "text", "number", "boolean")
TYPES = {"Color3": "color", "string": "text", "bool": "boolean", "int": "number", "float": "number"}
FIELDS = {
    "BackgroundColor3", "BorderColor3", "TextColor3", "TextStrokeColor3", "ImageColor3",
    "PlaceholderColor3", "ScrollBarImageColor3", "GroupColor3", "Color",
    "Text", "PlaceholderText", "Active", "ClipsDescendants", "Interactable", "Selectable",
    "TextScaled", "TextWrapped", "Visible", "Enabled", "ScrollingEnabled", "TextEditable",
    "MultiLine", "BackgroundTransparency", "TextTransparency", "ImageTransparency",
    "TextStrokeTransparency", "ScrollBarImageTransparency", "Transparency", "GroupTransparency",
    "ScrollBarThickness", "Thickness", "TextSize", "Rotation", "LayoutOrder", "ZIndex",
    "DisplayOrder", "LineHeight", "BorderSizePixel", "Scale",
}


@lru_cache(maxsize=128)
def supported(cls):
    classes = core._registry()["classes"]
    result = {}
    for name in [cls, *classes.get(cls, {}).get("inherits", [])]:
        for p in classes.get(name, {}).get("properties", []):
            if p["editable"] and p["name"] in FIELDS and p["type"] in TYPES:
                result[p["name"]] = p["type"]
    return result


def native_type(node, prop):
    check("component" not in node, "Bibliotheksinstanzen über ihre Eingaben bearbeiten")
    typ = supported(node.get("className")).get(prop)
    check(typ, f"{node.get('className')} unterstützt die Bindung an {prop} nicht")
    return typ


def scalar(kind, value):
    if kind == "color":
        check(isinstance(value, str) and re.fullmatch("#[A-Fa-f0-9]{6}", value), "Farbe als #RRGGBB angeben")
    elif kind == "boolean":
        check(type(value) is bool, "Boolean erwartet true oder false")
    elif kind == "text":
        check(isinstance(value, str) and len(value) <= 65535, "Text mit höchstens 65535 Zeichen erwartet")
    elif kind == "number":
        check(type(value) in (int, float) and -3.4e38 <= value <= 3.4e38 and math.isfinite(value),
              "Endliche Zahl erwartet")
    else:
        raise core.RuiError("Typ color, text, boolean oder number erwartet")


def check_range(prop, typ, lo, hi, integral):
    if typ == "int":
        check(integral and -(2**31) <= lo <= hi < 2**31, f"{prop} braucht eine Ganzzahl")
    if prop.endswith("Transparency"):
        check(0 <= lo <= hi <= 1, f"{prop} liegt zwischen 0 und 1")
    if prop in ("Thickness", "BorderSizePixel", "ScrollBarThickness", "Scale"):
        check(lo >= 0, f"{prop} darf nicht negativ sein")
    if prop in ("LineHeight", "TextSize"):
        check(lo > 0, f"{prop} muss positiv sein")


def target(cid, value):
    check(isinstance(value, dict) and set(value) <= {"collection", "alias"}, "Ungültiger Alias")
    return key(value.get("collection", cid)), key(value.get("alias"))


def validate(collections):
    """Validate even dormant modes. Aggregate numeric ranges across all reachable modes."""
    check(isinstance(collections, dict) and len(collections) <= 128, "Maximal 128 Sammlungen pro Seite")
    for cid, group in collections.items():
        key(cid)
        check(isinstance(group, dict), "Ungültige Sammlung")
        title(group.get("name"))
        modes = group.get("modes")
        check(isinstance(modes, list) and 1 <= len(modes) <= 64, "1 bis 64 Modi pro Sammlung")
        check(len({title(m) for m in modes}) == len(modes), "Doppelter Modus")
        check(group.get("active") in modes, "Aktiver Modus fehlt")
        variables = group.get("variables")
        check(isinstance(variables, dict) and len(variables) <= 2048, "Maximal 2048 Variablen je Sammlung")
        for vid, var in variables.items():
            key(vid)
            check(isinstance(var, dict) and var.get("kind") in KINDS, "Variablentyp fehlt")
            title(var.get("name"))
            check(isinstance(var.get("values"), dict) and set(var["values"]) == set(modes),
                  "Genau einen Wert pro Modus angeben")
    visiting, memo = set(), {}

    def visit(cid, vid, mode=None):
        ref = cid, vid, mode
        check(ref not in visiting, f"Zyklischer Alias in {cid}.{vid}")
        if ref in memo:
            return memo[ref]
        check(len(visiting) < 64, "Zu lange Alias-Kette")
        visiting.add(ref)
        var = collections[cid]["variables"][vid]
        if mode is None:
            spans = [visit(cid, vid, m) for m in collections[cid]["modes"]]
            result = (min(s[0] for s in spans), max(s[1] for s in spans), all(s[2] for s in spans))
        else:
            value = var["values"][mode]
            if isinstance(value, dict):
                dest, name = target(cid, value)
                other = collections.get(dest, {}).get("variables", {}).get(name)
                check(other, f"Alias verweist auf fehlende Variable {dest}.{name}")
                check(other["kind"] == var["kind"], "Alias muss denselben Typ haben")
                result = visit(dest, name, mode if dest == cid else None)
            else:
                scalar(var["kind"], value)
                result = (value, value, int(value) == value) if var["kind"] == "number" else (0, 0, True)
        visiting.remove(ref)
        memo[ref] = result
        return result

    for cid, group in collections.items():
        for vid in group["variables"]:
            visit(cid, vid)
    return memo


def resolve(collections, modes, ref):
    cid, vid = ref["collection"], ref["variable"]
    while True:
        group = collections[cid]
        value = group["variables"][vid]["values"][modes.get(cid, group["active"])]
        if not isinstance(value, dict):
            return value
        cid, vid = target(cid, value)


def affected(attrs, cls):
    props = set(attrs.get("properties", {}))
    for field, prop in (("text", "Text"), ("fontSize", "TextSize"), ("ink", "TextColor3"),
                        ("wrap", "TextWrapped"), ("visible", "Visible"), ("clip", "ClipsDescendants"),
                        ("rotation", "Rotation"), ("z", "ZIndex"), ("layoutOrder", "LayoutOrder")):
        if field in attrs:
            props.add(prop)
    if "fill" in attrs or attrs.get("gradient") is not None:
        props.update(("BackgroundColor3", "BackgroundTransparency"))
    if "opacity" in attrs:
        props.add({"CanvasGroup": "GroupTransparency", "TextLabel": "TextTransparency",
                   "ImageLabel": "ImageTransparency", "ImageButton": "ImageTransparency"}.get(
                       cls, "BackgroundTransparency"))
    if attrs.get("op") == "richText":
        props.add("Text")
    return props


def check_edit(doc, a):
    """Direct bindings own their properties. Ordinary edits may override inherited bindings."""
    import rui_canvas as c
    if a["op"] not in ("edit", "richText"):
        return
    bound = c.canvas_meta(doc, "bindings").get(a.get("id"))
    if bound:
        node, _ = c.locate(doc, a["id"])
        conflict = affected(a, node.get("className")) & bound.keys()
        check(not conflict, "Zuerst Bindung lösen: " + ", ".join(sorted(conflict)))


def inheritance(doc, nodes):
    import rui_canvas as c
    source = {}
    for instance in c.canvas_meta(doc, "instances").values():
        for name, concrete in instance["map"].items():
            if concrete not in nodes:
                continue
            origin = instance.get("sources", {}).get(concrete, name)
            attrs = instance.get("overrides", {}).get(name, {})
            source[concrete] = origin, affected(attrs, nodes[concrete].get("className"))
    return source


def palette_tags(doc):
    """Recognise only the single-field token rules created by Variables.bindColor."""
    tags = {}
    for sheet in doc.get("stylesheets", []):
        for rule in sheet.get("rules", []):
            properties = rule.get("properties", {})
            if len(properties) != 1:
                continue
            prop, value = next(iter(properties.items()))
            selector = rule.get("selector", "")
            if (isinstance(value, dict) and "$token" in value
                    and selector.startswith(".SwissUI_" + prop + "_")):
                tags.setdefault(prop, set()).add(selector[1:])
    return tags


def synchronise(doc):
    """Run after instance reconstruction. Resolve in each concrete node's own mode context."""
    import rui_canvas as c
    collections = c.canvas_meta(doc, "collections")
    bindings = c.canvas_meta(doc, "bindings")
    overrides = c.canvas_meta(doc, "modeOverrides")
    if not (collections or bindings or overrides):
        return
    ranges = validate(collections)
    ordered = list(c.tree(c.base(doc)))
    nodes = {n["id"]: n for n, _ in ordered}
    for field, table in (("bindings", bindings), ("modeOverrides", overrides)):
        check(isinstance(table, dict), "Ungültige Variablen-Verknüpfungen")
        for k in set(table) - nodes.keys():
            c.set_canvas_meta(doc, field, k, None)
    for group in overrides.values():
        check(isinstance(group, dict), "Ungültige Moduswahl")
        for cid, mode in group.items():
            check(cid in collections and mode in collections[cid]["modes"], "Unbekannter Ebenenmodus")

    locks = c.layer_locks(doc)
    source = inheritance(doc, nodes)
    legacy = palette_tags(doc)
    contexts = {}
    for node, parent in ordered:
        k = node["id"]
        modes = contexts[parent["id"]] if parent else {}
        direct = bindings.get(k, {})
        check(isinstance(direct, dict), "Ungültige Bindung")
        if k in source:
            direct = direct.copy()
            blocked = set()
            chain = set()
            origin = k
            local = {}
            while origin in source:
                check(origin not in chain, "Zyklische Instanz")
                chain.add(origin)
                origin, skip = source[origin]
                blocked.update(skip)
                for prop, ref in bindings.get(origin, {}).items():
                    if prop not in blocked:
                        direct.setdefault(prop, ref)
                for cid, mode in overrides.get(origin, {}).items():
                    local.setdefault(cid, mode)
            if local:
                modes = {**local, **modes}
        if k in overrides:
            modes = {**modes, **overrides[k]}
        contexts[k] = modes
        for prop, ref in direct.items():
            check(isinstance(ref, dict), "Ungültige Bindung")
            cid, vid = key(ref.get("collection")), key(ref.get("variable"))
            var = collections.get(cid, {}).get("variables", {}).get(vid)
            check(var, f"{k}.{prop}: Die Variable wird verwendet. Zuerst Bindung lösen.")
            typ = native_type(node, prop)
            check(TYPES[typ] == var["kind"], f"{prop} braucht Typ {TYPES[typ]}")
            if var["kind"] == "number":
                check_range(prop, typ, *ranges[cid, vid, None])
            value = resolve(collections, modes, ref)
            if typ == "Color3":
                value = c.colour(value)
                # A native property may not mask a stylesheet rule (V8). Keep the
                # token and rule intact for all other layers sharing this tag.
                if prop in legacy and any(t in legacy[prop] for t in node.get("tags", [])):
                    writable(locks, k)
                    node["tags"] = [t for t in node["tags"] if t not in legacy[prop]]
            elif typ == "int":
                value = int(value)
            props = node.setdefault("properties", {})
            if props.get(prop) != value or type(props.get(prop)) is not type(value):
                writable(locks, k)
                props[prop] = value


def apply(doc, a):
    import rui_canvas as c
    action = a.get("action")
    groups = c.canvas_meta(doc, "collections")
    if action in ("bind", "unbind", "override"):
        k = a.get("id")
        check(isinstance(k, str), "Ebenen-ID fehlt")
        node, _ = c.locate(doc, k)
        writable(c.layer_locks(doc), k)
        if action != "override":
            prop = a.get("property")
            check(isinstance(prop, str), "Eigenschaft fehlt")
            typ = native_type(node, prop)
            bound = c.canvas_meta(doc, "bindings").get(k, {})
            if action == "unbind":
                check(prop in bound, "Keine direkte Bindung")
                synchronise(doc)
                del bound[prop]
                c.set_canvas_meta(doc, "bindings", k, bound or None)
                return
    cid = key(a.get("collection"))
    if action == "create":
        check(cid not in groups, "Sammlung existiert bereits")
        modes = a.get("modes", ["Standard"])
        check(isinstance(modes, list) and modes, "Mindestens ein Modus erforderlich")
        group = dict(name=title(a.get("name", cid)), modes=list(modes),
                     active=a.get("active", modes[0]), variables={})
        validate({cid: group})
        c.set_canvas_meta(doc, "collections", cid, group)
        return
    check(cid in groups, "Sammlung fehlt")
    group = groups[cid]
    modes = group["modes"]
    variables = group["variables"]
    mode = a.get("mode")
    overrides = c.canvas_meta(doc, "modeOverrides")
    if action == "override":
        check("mode" in a and (mode is None or mode in modes), "Modus oder null angeben")
        choices = overrides.get(k, {})
        if mode is None:
            choices.pop(cid, None)
        else:
            choices[cid] = mode
        c.set_canvas_meta(doc, "modeOverrides", k, choices or None)
    elif action == "switch":
        check(mode in modes, "Modus fehlt")
        group["active"] = mode
    elif action == "addMode":
        source = a.get("from", group["active"])
        check(source in modes and title(mode) not in modes and len(modes) < 64, "Ungültiger oder doppelter Modus")
        modes.append(mode)
        for var in variables.values():
            var["values"][mode] = deepcopy(var["values"][source])
    elif action in ("renameMode", "removeMode", "remove"):
        if action != "remove":
            check(mode in modes, "Modus fehlt")
            if action == "renameMode":
                name = title(a.get("name"))
                check(name not in modes, "Modus existiert bereits")
                modes[modes.index(mode)] = name
            else:
                check(len(modes) > 1, "Der letzte Modus muss bestehen bleiben")
                modes.remove(mode)
            if group["active"] == mode:
                group["active"] = name if action == "renameMode" else modes[0]
            for var in variables.values():
                prev = var["values"].pop(mode)
                if action == "renameMode":
                    var["values"][name] = prev
        locks = c.layer_locks(doc)
        for k, choices in list(overrides.items()):
            if cid in choices and (action == "remove" or choices[cid] == mode):
                writable(locks, k)
                if action == "renameMode":
                    choices[cid] = name
                else:
                    del choices[cid]
                c.set_canvas_meta(doc, "modeOverrides", k, choices or None)
        if action == "remove":
            c.set_canvas_meta(doc, "collections", cid, None)
    elif action == "rename" and "variable" not in a:
        group["name"] = title(a.get("name"))
    elif action in ("variable", "set", "rename", "removeVariable", "bind"):
        vid = key(a.get("variable"))
        if action == "variable":
            check(vid not in variables, "Variable existiert bereits")
            check(a.get("kind") in KINDS, "Typ color, text, number oder boolean erwartet")
            check(isinstance(a.get("values"), dict) and set(a["values"]) == set(modes),
                  "Genau einen Wert pro Modus angeben")
            variables[vid] = dict(name=title(a.get("name", vid)), kind=a["kind"], values=deepcopy(a["values"]))
            return
        check(vid in variables, "Variable fehlt")
        var = variables[vid]
        if action == "bind":
            check(TYPES[typ] == var["kind"], f"{prop} braucht Typ {TYPES[typ]}")
            prior = node.get("properties", {}).get(prop)
            check(not isinstance(prior, dict) or "$state" not in prior, "Zuerst Zustandsbindung lösen")
            bound[prop] = {"collection": cid, "variable": vid}
            c.set_canvas_meta(doc, "bindings", k, bound)
        elif action == "rename":
            var["name"] = title(a.get("name"))
        elif action == "set":
            check(mode in modes and "value" in a, "Modus und Wert angeben")
            var["values"][mode] = deepcopy(a["value"])
        else:
            del variables[vid]
    else:
        raise core.RuiError("Unbekannte Aktion für collection")
