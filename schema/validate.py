"""Roblox UI Document v2: Schema-Pruefung + semantische Regeln.

Aufruf:
    python3 -I validate.py <dokument.json> [--schema PFAD] [--registry PFAD] [--profile PFAD]

Ohne --registry wird ../api-registry/ui-registry.json neben diesem Skript gesucht.
Ohne Registry entfallen V2, V3 und die Klassenpruefung in V4.

Regeln
  V1  IDs eindeutig
  V2  Klasse existiert/erstellbar, Property existiert, ist schreibbar, Werttyp passt (Registry)
  V3  Enum und Enum-Wert existieren (Registry)
  V4  Selector-Syntax, gueltige GuiStates, bekannte Klassen
  V4b Jeder @Name verweist auf einen StyleQuery-Knoten mit diesem Namen
  V5  Nicht-Release-Features (Registry) sind in features[] deklariert
  V6  Verweise loesbar (Sheets, Assets, Actions, Animationen, State, Themes)
  V7  Keypoints 0..1 aufsteigend
  V8  Kein Konflikt zwischen direkt gesetzten Werten / Tweens und StyleRules
  V9  Tokens in jedem Theme aufloesbar, alle Themes mit gleichem Token-Satz
  W1  Regel matcht kein Element (Warnung)
  W2  Groessen-StyleQuery misst ein Element, dessen Groesse eine andere @Query-Regel aendert (Kopplung)
  W3  Textkontrast im Basiszustand pro Theme unter WCAG (4.5:1, grosse Schrift 3.0:1); Text mit Kontur wird gegen die Konturfarbe gemessen
  W4  UIScale skaliert nicht um die Mitte (AnchorPoint) oder Element haengt direkt in einem Layout
  V11 Vertrag: fireSignal nennt ein nicht deklariertes Signal (signals), Nutzdaten passen nicht zu den Feldern,
      oder required an einer nicht externen Variable
  V10 Interaktives Element in einer gemessenen CoreGui-Sperrzone (Profil safe-areas/*.json, pro Testbildschirm)
  W5  dasselbe fuer Zonen mit vorlaeufigem Mass (status: assumed)
  W6  Overlay-ScreenGui liegt nicht unter interaktiven ScreenGuis oder hat nicht ScreenInsets None
  W7  Layout sortiert nach Name (SortOrder Standard), aber Geschwister heissen gleich oder werden per repeat wiederholt
  W8  StyleSheet mit Regeln ist weder per styleLink noch per Derive erreichbar (Regeln wirken nie)
  W9  Geschwister unter einem Layout (SortOrder LayoutOrder) mit gleicher LayoutOrder: Reihenfolge in Roblox nicht festgelegt
  W11 fireSignal ohne Abschnitt signals: Vertrag zum Spiel ist untypisiert (Uebergangsregel)
  V12 Import: Design-Datei (imports) fehlt/ungueltig, StyleSheet-id doppelt, themes an zwei Stellen
  W12 fester Wert (Color3, Font, UDim) statt eines Tokens mit genau diesem Wert
  P1-P7 Regel-Pruefungen (nur mit rui validate --policy): Zufallskaeufe, Preis, Schliessen, Countdown,
      externe Verweise, Handel, Freitext; siehe POLICY_RULES
  W13 Instanz-Budget: mehr als 1500 Instanzen pro UI (Listen mit Mock-Daten gezaehlt) oder mehr als 25 pro Listeneintrag
  W10 Geschwister ohne Layout ueberlappen sich mit gleichem ZIndex, eines deckt: Stapelung haengt nur an der Reihenfolge im Baum
"""
import json
import math
import os
import re
import sys

import jsonschema

GUI_STATES = {"Idle", "Hover", "Press", "NonInteractable"}
HERE = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------- Hilfen
def walk(node, parent=None):
    yield node, parent
    for c in node.get("children", []):
        yield from walk(c, node)


def walk_rules(rules, parent_rule=None):
    for r in rules:
        yield r, parent_rule
        yield from walk_rules(r.get("rules", []), r)


def find(obj, key):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key:
                yield v
            yield from find(v, key)
    elif isinstance(obj, list):
        for v in obj:
            yield from find(v, key)


# ---------------------------------------------------------------- Selektoren
COMPOUND_RE = re.compile(
    r"(?P<cls>[A-Za-z_][A-Za-z0-9_]*)?"
    r"(?P<mods>(?:\.[A-Za-z_][A-Za-z0-9_-]*|#[A-Za-z_][A-Za-z0-9_]*|:(?!:)[A-Za-z]+|@[A-Za-z_][A-Za-z0-9_]*)*)"
    r"(?:::(?P<pseudo>[A-Za-z_][A-Za-z0-9_]*))?"
)
MOD_RE = re.compile(r"([.#@]|:)([A-Za-z_][A-Za-z0-9_-]*)")


class SelectorError(Exception):
    pass


def parse_compound(text, pos):
    m = COMPOUND_RE.match(text, pos)
    if not m or m.end() == pos:
        raise SelectorError(f"unerwartetes Zeichen bei Position {pos}: '{text[pos:pos + 10]}'")
    c = {"cls": m.group("cls"), "tags": [], "names": [], "states": [], "queries": [], "pseudo": m.group("pseudo")}
    for kind, name in MOD_RE.findall(m.group("mods") or ""):
        {".": c["tags"], "#": c["names"], ":": c["states"], "@": c["queries"]}[kind].append(name)
    return c, m.end()


def parse_complex(text):
    """'.A > Frame >> X::UICorner' -> [(None, cA), ('>', cFrame), ('>>', cX)]"""
    parts, pos, comb = [], 0, None
    text = text.strip()
    if not text:
        raise SelectorError("leerer Selector")
    if text.startswith(">>"):
        comb, pos = ">>", 2
    elif text.startswith(">"):
        comb, pos = ">", 1
    while pos < len(text):
        while pos < len(text) and text[pos] == " ":
            pos += 1
        if parts and parts[-1][1]["pseudo"]:
            raise SelectorError("::Pseudo darf nur im letzten Teil stehen")
        c, pos = parse_compound(text, pos)
        parts.append((comb, c))
        j = pos
        while j < len(text) and text[j] == " ":
            j += 1
        if j >= len(text):
            break
        if text.startswith(">>", j):
            comb, pos = ">>", j + 2
        elif text[j] == ">":
            comb, pos = ">", j + 1
        else:
            raise SelectorError(f"Leerzeichen ohne Kombinator vor '{text[j:j + 12]}' (nutze '>>' fuer Nachfahren)")
    return parts


def parse_selector(text):
    return [parse_complex(t) for t in text.split(",")]


def nest(parent_complexes, child_text):
    """Verschachtelte Regel relativ zur Eltern-Regel aufloesen."""
    out = []
    for child in parse_selector(child_text):
        for par in parent_complexes:
            first_comb, first = child[0]
            if first_comb is None and first["cls"] is None and not first["tags"] and not first["names"]:
                # :State, ::Pseudo oder @Query verfeinern das Eltern-Element
                base = {k: (list(v) if isinstance(v, list) else v) for k, v in par[-1][1].items()}
                for k in ("states", "queries"):
                    base[k] += first[k]
                if first["pseudo"]:
                    base["pseudo"] = first["pseudo"]
                out.append(par[:-1] + [(par[-1][0], base)] + child[1:])
            else:
                # Annahme: fehlender Kombinator am Anfang = Nachfahre (>>)
                out.append(par + [(first_comb or ">>", first)] + child[1:])
    return out


# ---------------------------------------------------------------- Kontext
class Ctx:
    def __init__(self, doc, registry, profile=None):
        self.doc = doc
        self.reg = registry
        self.profile = profile
        self.active_queries = None  # None = statische Pruefung, jede Query kann aktiv sein
        self.errors, self.warnings = [], []
        self.stats = {}
        self.policy = []
        self.rule_list, self.theme0 = [], None
        self.nodes, self.parent = {}, {}
        self.screens = doc.get("screens") or [doc["root"]]
        for screen in self.screens:
            for n, p in walk(screen):
                self.nodes[n["id"]] = n
                self.parent[n["id"]] = p
        self.sheets = {s["id"]: s for s in doc.get("stylesheets", [])}
        design = (doc.get("extensions") or {}).get("rui.design") or {}
        self.imported = set(design.get("sheets", []))
        self.repeat_of = {}  # Name der repeat-Variable -> Liste der Mock-Eintraege
        variables = doc.get("state", {}).get("variables", {})
        for n in self.nodes.values():
            r = n.get("repeat")
            if r:
                v = variables.get(r["$state"].split(".")[0], {})
                self.repeat_of[r["as"]] = v.get("mock", v.get("default")) or []

    def tags_of(self, node):
        """Feste Tags plus alle Werte, die eine Tag-Bindung laut Mock-Daten annehmen kann."""
        out = set()
        for t in node.get("tags", []):
            if isinstance(t, str):
                out.add(t)
                continue
            head, *rest = t["$state"].split(".")
            items = self.repeat_of.get(head)
            if items is None:
                v = self.doc.get("state", {}).get("variables", {}).get(head, {})
                items = [v.get("mock", v.get("default"))]
            for it in items:
                for k in rest:
                    it = it.get(k) if isinstance(it, dict) else None
                for x in it if isinstance(it, list) else [it]:
                    if isinstance(x, str) and x:
                        out.add(x)
        return out

    def err(self, rule, msg):
        self.errors.append(f"{rule} {msg}")

    def warn(self, rule, msg):
        self.warnings.append(f"{rule} {msg}")

    def cls(self, name):
        return (self.reg or {}).get("classes", {}).get(name)

    def is_a(self, class_name, base):
        if class_name == base:
            return True
        c = self.cls(class_name)
        return bool(c and base in c.get("inherits", []))

    def prop(self, class_name, prop):
        c = self.cls(class_name)
        if not c:
            return None
        for cn in [class_name] + c.get("inherits", []):
            for p in (self.cls(cn) or {}).get("properties", []):
                if p["name"] == prop:
                    return p
        return None


def check_value_type(ctx, where, pinfo, value):
    """Grobe Typpruefung Registry-Typ vs. Dokumentwert. State-Bindings werden ausgelassen."""
    if pinfo is None or value is None:
        return
    if isinstance(value, dict) and ("$token" in value or "$state" in value):
        return
    t, cat = pinfo["type"], pinfo.get("typeCategory")
    if cat == "Enum":
        if not (isinstance(value, dict) and value.get("$type") == "Enum"):
            ctx.err("V2", f"{where}: erwartet Enum.{t}")
        elif value["enum"] != t:
            ctx.err("V2", f"{where}: erwartet Enum.{t}, nicht Enum.{value['enum']}")
        return
    if cat == "Class":
        if not (isinstance(value, dict) and value.get("$type") == "Ref"):
            ctx.err("V2", f"{where}: erwartet Ref auf Instance")
        return
    prim = {"bool": bool, "string": str, "float": (int, float), "double": (int, float), "int": int, "int64": int}
    if t in prim:
        if isinstance(value, dict) and value.get("$type") == "LocalizedString" and t == "string":
            return
        if not isinstance(value, prim[t]) or (t != "bool" and isinstance(value, bool)):
            ctx.err("V2", f"{where}: erwartet {t}, gefunden {type(value).__name__}")
        return
    expected = {"ContentId": "Content"}.get(t, t)
    if isinstance(value, dict) and "$type" in value and value["$type"] != expected:
        ctx.err("V2", f"{where}: erwartet {expected}, gefunden {value['$type']}")


def check_enums(ctx, obj, where):
    if not ctx.reg:
        return
    stack = [obj]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            if o.get("$type") == "Enum":
                items = ctx.reg.get("enums", {}).get(o["enum"])
                if items is None:
                    ctx.err("V3", f"{where}: Enum.{o['enum']} unbekannt")
                elif o["value"] not in {i["name"] for i in items}:
                    ctx.err("V3", f"{where}: Enum.{o['enum']}.{o['value']} unbekannt")
            stack.extend(o.values())
        elif isinstance(o, list):
            stack.extend(o)


def compound_matches(ctx, c, node):
    if c["cls"] and not ctx.is_a(node["className"], c["cls"]):
        return False
    tags = ctx.tags_of(node)
    if any(t not in tags for t in c["tags"]):
        return False
    if any(n != node["name"] for n in c["names"]):
        return False
    for q in c["queries"]:
        if not any(ch["className"] == "StyleQuery" and ch["name"] == q for ch in node.get("children", [])):
            return False
        if ctx.active_queries is not None and (node["id"], q) not in ctx.active_queries:
            return False
    return True  # :State gilt als "kann zutreffen"


def complex_matches(ctx, parts, node):
    comb, c = parts[-1]
    if not compound_matches(ctx, c, node):
        return False
    if len(parts) == 1:
        return True
    rest = parts[:-1]
    p = ctx.parent.get(node["id"])
    if comb == ">":
        return p is not None and complex_matches(ctx, rest, p)
    while p is not None:
        if complex_matches(ctx, rest, p):
            return True
        p = ctx.parent.get(p["id"])
    return False


def linked_sheets(ctx):
    """Sheets, deren Regeln auf den Baum wirken (StyleLink + Derive-Kette, alle Themes)."""
    seen = set()
    themes = (ctx.doc.get("themes") or {}).get("available", [])

    def visit(sid):
        if sid in seen or sid not in ctx.sheets:
            return
        seen.add(sid)
        for d in ctx.sheets[sid].get("derives", []):
            for t in ([d["stylesheet"]] if "stylesheet" in d else themes):
                visit(t)

    for n in ctx.nodes.values():
        if "styleLink" in n:
            visit(n["styleLink"])
    return seen


def token_scope(ctx, sid, theme, seen=None):
    seen = seen if seen is not None else set()
    if sid in seen or sid not in ctx.sheets:
        return {}
    seen.add(sid)
    scope = {}
    for d in ctx.sheets[sid].get("derives", []):
        target = d.get("stylesheet") or (theme if d.get("activeTheme") else None)
        if target:
            scope.update(token_scope(ctx, target, theme, seen))
    scope.update(ctx.sheets[sid].get("tokens", {}))
    return scope


def resolve_token(scope, name, depth=0):
    v = scope.get(name)
    if isinstance(v, dict) and "$token" in v and depth < 16:
        return resolve_token(scope, v["$token"], depth + 1)
    return v


# ---------------------------------------------------------------- Regeln
def semantic(ctx):
    doc = ctx.doc
    ids = {}

    def reg(i, where):
        if i in ids:
            ctx.err("V1", f"doppelte id '{i}' ({where} und {ids[i]})")
        ids[i] = where

    for screen in ctx.screens:  # nicht ctx.nodes: das Dict verschluckt doppelte IDs
        for n, _ in walk(screen):
            reg(n["id"], "node")
    all_rules = []
    for s in ctx.sheets.values():
        reg(s["id"], "stylesheet")
        for r, par in walk_rules(s.get("rules", [])):
            reg(r["id"], "rule")
            all_rules.append((s, r, par))
    assets = {a["id"] for a in doc.get("assets", [])}
    actions = {a["id"] for a in doc.get("actions", [])}
    anims = {a["id"] for a in doc.get("animations", [])}
    for group, where in ((assets, "asset"), (actions, "action"), (anims, "animation")):
        for i in group:
            reg(i, where)

    # V2, V3, V5 auf Knoten
    features_by_class = {}
    for fid, f in ((ctx.reg or {}).get("features") or {}).items():
        for c in f.get("classes", []):
            features_by_class[c] = (fid, f.get("status"))
    declared = {f["id"] for f in doc.get("features", [])}
    for n in ctx.nodes.values():
        where = f"{n['id']} ({n['className']})"
        if ctx.reg:
            c = ctx.cls(n["className"])
            if not c:
                ctx.err("V2", f"{where}: Klasse nicht in der Registry")
            elif not c.get("creatable", True):
                ctx.err("V2", f"{where}: Klasse nicht erstellbar")
            for k, v in n.get("properties", {}).items():
                p = ctx.prop(n["className"], k)
                if c and p is None:
                    ctx.err("V2", f"{where}.{k}: Property existiert nicht")
                elif p and p.get("readOnly"):
                    ctx.err("V2", f"{where}.{k}: Property ist schreibgeschuetzt")
                else:
                    check_value_type(ctx, f"{where}.{k}", p, v)
        check_enums(ctx, n.get("properties", {}), where)
        check_enums(ctx, n.get("conditions", {}), where)
        fs = features_by_class.get(n["className"])
        if fs and fs[1] not in ("release", None) and fs[0] not in declared:
            ctx.err("V5", f"{where}: Feature '{fs[0]}' ({fs[1]}) fehlt in features[]")

    for svc, props in doc.get("services", {}).items():
        if ctx.reg and ctx.cls(svc):
            for k, v in props.items():
                pinfo = ctx.prop(svc, k)
                if pinfo is None:
                    ctx.err("V2", f"services.{svc}.{k}: Property existiert nicht")
                else:
                    check_value_type(ctx, f"services.{svc}.{k}", pinfo, v)

    # V6 Verweise
    for n in ctx.nodes.values():
        if "styleLink" in n and n["styleLink"] not in ctx.sheets:
            ctx.err("V6", f"styleLink '{n['styleLink']}' unbekannt")
        for ev, lst in n.get("events", {}).items():
            for a in lst:
                if a not in actions:
                    ctx.err("V6", f"{n['id']}.{ev}: Action '{a}' unbekannt")
    for s in ctx.sheets.values():
        for d in s.get("derives", []):
            if "stylesheet" in d and d["stylesheet"] not in ctx.sheets:
                ctx.err("V6", f"derive '{d['stylesheet']}' unbekannt")
    for v in find(doc, "asset"):
        if isinstance(v, str) and v not in assets:
            ctx.err("V6", f"Asset '{v}' unbekannt")
    for a in doc.get("animations", []):
        if a["target"] not in ctx.nodes:
            ctx.err("V6", f"Animation-Ziel '{a['target']}' unbekannt")
        if a.get("then") and a["then"] not in anims:
            ctx.err("V6", f"Animation '{a['then']}' unbekannt")
    th = doc.get("themes")
    for a in doc.get("actions", []):
        if a.get("kind") == "playAnimation" and a["animation"] not in anims:
            ctx.err("V6", f"Animation '{a['animation']}' unbekannt")
        if a.get("kind") == "setTheme" and a["theme"] not in (th or {}).get("available", []):
            ctx.err("V6", f"Theme '{a['theme']}' nicht in themes.available")
    if th:
        for t in [th["default"], *th["available"]]:
            if ctx.sheets.get(t, {}).get("role") != "theme":
                ctx.err("V6", f"Theme '{t}' ist kein StyleSheet mit role=theme")
        if th["default"] not in th["available"]:
            ctx.err("V6", "themes.default fehlt in themes.available")
    variables = set(doc.get("state", {}).get("variables", {}))
    repeat_names = {n["repeat"]["as"] for n in ctx.nodes.values() if "repeat" in n}
    for path in find(doc, "$state"):
        if path.split(".")[0] not in variables | repeat_names:
            ctx.err("V6", f"State '{path}' unbekannt")

    # V7
    for kp in find(doc, "keypoints"):
        times = [k["time"] for k in kp]
        if times != sorted(times) or times[0] != 0 or times[-1] != 1:
            ctx.err("V7", f"Keypoints nicht 0..1 aufsteigend: {times}")

    # V9 Themes und Tokens
    themes = (th or {}).get("available") or [None]
    if th:
        sets = {t: set(ctx.sheets.get(t, {}).get("tokens", {})) for t in th["available"]}
        union = set().union(*sets.values())
        for t, keys in sets.items():
            if keys != union:
                ctx.err("V9", f"Theme '{t}' fehlen Tokens: {sorted(union - keys)}")
    for s in ctx.sheets.values():
        for theme in themes:
            scope = token_scope(ctx, s["id"], theme)
            refs = list(find(s.get("tokens", {}), "$token")) + list(find(s.get("rules", []), "$token"))
            for t in sorted(set(refs)):
                if resolve_token(scope, t) is None:
                    ctx.err("V9", f"Sheet '{s['id']}': Token '{t}' nicht aufloesbar" + (f" mit Theme '{theme}'" if theme else ""))

    contract_checks(ctx)

    # V4, V8, W1 Regeln
    query_names = {n["name"] for n in ctx.nodes.values() if n["className"] == "StyleQuery"}
    active = linked_sheets(ctx)
    rule_complex = {}
    targets = {}
    for s, r, par in all_rules:
        try:
            cx = nest(rule_complex.get(par["id"], []), r["selector"]) if par else parse_selector(r["selector"])
        except SelectorError as e:
            ctx.err("V4", f"Regel {r['id']} '{r['selector']}': {e}")
            rule_complex[r["id"]] = []
            continue
        rule_complex[r["id"]] = cx
        for parts in cx:
            for _, c in parts:
                for st in c["states"]:
                    if st not in GUI_STATES:
                        ctx.err("V4", f"Regel {r['id']}: ':{st}' ist kein GuiState ({', '.join(sorted(GUI_STATES))})")
                for q in c["queries"]:
                    if q not in query_names:
                        ctx.err("V4b", f"Regel {r['id']}: '@{q}' hat keinen StyleQuery-Knoten namens '{q}' (eingebaute Queries in v2 nicht erlaubt)")
                for cl in (c["cls"], c["pseudo"]):
                    if cl and ctx.reg and not ctx.cls(cl):
                        ctx.err("V4", f"Regel {r['id']}: Klasse '{cl}' unbekannt")
        check_enums(ctx, r.get("properties", {}), f"Regel {r['id']}")
        if s["id"] not in active or not r.get("properties"):
            continue
        hits = [(n, parts) for n in ctx.nodes.values() for parts in cx if complex_matches(ctx, parts, n)]
        if not hits and s["id"] not in ctx.imported:
            ctx.warn("W1", f"Regel {r['id']} '{r['selector']}' matcht kein Element")
        for n, parts in hits:
            pseudo = parts[-1][1]["pseudo"]
            target_cls = pseudo or n["className"]
            for k, v in r["properties"].items():
                p = ctx.prop(target_cls, k) if ctx.reg else None
                if ctx.reg and ctx.cls(target_cls) and p is None:
                    ctx.err("V2", f"Regel {r['id']}: {target_cls}.{k} existiert nicht")
                for theme in themes:
                    vv = resolve_token(token_scope(ctx, s["id"], theme), v["$token"]) if isinstance(v, dict) and "$token" in v else v
                    check_value_type(ctx, f"Regel {r['id']} -> {target_cls}.{k}", p, vv)
                if not pseudo:
                    targets.setdefault((n["id"], k), set()).add(r["id"])
                    if k in n.get("properties", {}):
                        ctx.err("V8", f"{n['id']}.{k} ist direkt gesetzt und blockiert Regel {r['id']} ('{r['selector']}'). Wert in eine Regel verschieben.")
    for a in doc.get("animations", []):
        for k in {**a.get("from", {}), **a["to"]}:
            rs = targets.get((a["target"], k))
            if rs:
                ctx.err("V8", f"Animation {a['id']} tweent {a['target']}.{k}, das Regel(n) {sorted(rs)} steuern. Der Tween setzt den Wert direkt und schaltet die Regel ab; besser UIScale oder CanvasGroup animieren.")
    for n in ctx.nodes.values():
        lay = [c for c in n.get("children", []) if c["className"] in ("UIListLayout", "UIGridLayout")]
        if not lay:
            continue
        so = lay[0].get("properties", {}).get("SortOrder", {})
        default = "LayoutOrder" if lay[0]["className"] == "UIGridLayout" else "Name"
        if (so.get("value") if isinstance(so, dict) else default) != "LayoutOrder":
            continue
        orders = {}
        for c in n.get("children", []):
            if c["className"] in LAYOUTS or c["className"] in ("UIPadding", "UIStroke", "UIGradient", "UICorner", "UIScale", "UISizeConstraint", "StyleQuery", "UIShadow", "UIAspectRatioConstraint"):
                continue
            if "repeat" in c and "LayoutOrder" not in c.get("properties", {}):
                continue  # Export setzt LayoutOrder = Index
            lo = c.get("properties", {}).get("LayoutOrder", 0)
            orders.setdefault(lo if isinstance(lo, (int, float)) else str(lo), []).append(c["id"])
        for lo, ids in orders.items():
            if len(ids) > 1:
                ctx.warn("W9", f"{n['id']}: {', '.join(ids)} haben dieselbe LayoutOrder {lo}; Reihenfolge in Roblox nicht festgelegt")
    for s in ctx.sheets.values():
        if s.get("rules") and s["id"] not in active and s["id"] not in ctx.imported:
            ctx.warn("W8", f"StyleSheet '{s['id']}' hat Regeln, ist aber nicht verlinkt (styleLink fehlt?): keine Regel wirkt")
    rule_list = [(s, r, rule_complex.get(r["id"], [])) for s, r, _ in all_rules if s["id"] in active]
    ctx.rule_list, ctx.theme0 = rule_list, themes[0]
    design_checks(ctx, rule_list, themes)
    token_hints(ctx, themes[0])
    instance_budget(ctx)
    stacking_checks(ctx, rule_list, themes[0])
    if ctx.profile:
        safe_area_checks(ctx, rule_list, themes[0])
    # doppelte Meldungen entfernen, Reihenfolge behalten
    ctx.errors = list(dict.fromkeys(ctx.errors))
    ctx.warnings = list(dict.fromkeys(ctx.warnings))


# ---------------------------------------------------------------- P1-P7 Regel-Pruefungen (Ausbaustufe 15)
# Jede Regel nennt Quelle und Datum des letzten Abgleichs mit dem Wortlaut bei Roblox. Roblox aendert Regeln:
# vor einer Aenderung hier die Quelle neu lesen und das Datum nachfuehren.
POLICY_RULES = {
    "P1": {"title": "Zufallskaeufe: Chancen vor dem Kauf, Sperre ueber PolicyService",
           "source": "https://create.roblox.com/docs/production/monetization/paid-random-items", "checked": "2026-12-09"},
    "P2": {"title": "Preisklarheit: Preis und Waehrung am Kauf-Element", "source": "https://create.roblox.com/docs/production/monetization/virtual-items", "checked": "2026-12-09"},
    "P3": {"title": "Schliessen: mindestens 44 px Touch-Ziel, bedienbar", "source": "Leitfaden des Projekts (Touch-Ziel 44 px)", "checked": "2026-12-09"},
    "P4": {"title": "Countdown nur aus dem Spiel (kein kuenstlicher Zeitdruck)", "source": "Leitfaden des Projekts (Dark Patterns)", "checked": "2026-12-09"},
    "P5": {"title": "Externe Verweise (Web-Adressen, andere Plattformen)",
           "source": "https://create.roblox.com/docs/reference/engine/classes/PolicyService (AllowedExternalLinkReferences ist ein Altfeld und immer leer)", "checked": "2026-12-09"},
    "P6": {"title": "Handel: beide Seiten sichtbar, Sperre nach Aenderung, IsPaidItemTradingAllowed",
           "source": "https://create.roblox.com/docs/production/monetization/paid-random-items (IsPaidItemTradingAllowed)", "checked": "2026-12-09"},
    "P7": {"title": "Freitext: TextBox-Inhalt serverseitig filtern (TextService)", "source": "https://create.roblox.com/docs/ui/text-filtering", "checked": "2026-12-09"},
}
URL_RE = re.compile(r"(https?://|www\.|\b[a-z0-9-]+\.(com|gg|net|org|io|tv|me)\b|discord|youtube|tiktok|twitter|instagram|twitch|snapchat|facebook)", re.I)
CURRENCY_RE = re.compile(r"(R\$|robux|\bcoins?\b|\bgems?\b|muenzen|münzen|\$)", re.I)


def _texts(n):
    """Alle Texte eines Knotens: (literal, gebunden)."""
    t = n.get("properties", {}).get("Text")
    if isinstance(t, str):
        return [t], False
    if isinstance(t, dict) and t.get("$type") == "LocalizedString":
        return [t.get("source", "")] + list((t.get("translations") or {}).values()), False
    if isinstance(t, dict) and "$state" in t:
        return [t.get("format", "")], True
    return [], False


def _subtree(n):
    return [x for x, _ in walk(n)]


def _policy_vars(ctx, key):
    out = []
    for name, v in ctx.doc.get("state", {}).get("variables", {}).items():
        if v.get("policy") == key and v.get("source") == "external":
            out.append(name)
    return out


def _bound_to(n, names, props=("Visible", "Interactable", "Active", "Enabled")):
    for k in props:
        v = n.get("properties", {}).get(k)
        if isinstance(v, dict) and str(v.get("$state", "")).split(".")[0] in names:
            return True
    return False


def policy_checks(ctx, disabled=None):
    """P1-P7. Funde landen in ctx.policy als {rule, element, message, suggestion}."""
    disabled = disabled or {}
    found = []

    def add(rule, node, msg, sug):
        found.append({"rule": rule, "element": node["id"] if node else None, "message": msg, "suggestion": sug})

    nodes = list(ctx.nodes.values())
    by_role = {}
    for n in nodes:
        if n.get("role"):
            by_role.setdefault(n["role"], []).append(n)

    def ancestors(n):
        out = []
        while ctx.parent.get(n["id"]) is not None:
            n = ctx.parent[n["id"]]
            out.append(n)
        return out

    # P1 Zufallskaeufe
    rp = by_role.get("randomPurchase", [])
    if rp:
        restricted = _policy_vars(ctx, "ArePaidRandomItemsRestricted")
        odds = by_role.get("odds", [])
        for n in rp:
            if not odds:
                add("P1", n, "Zufallskauf ohne Chancen-Anzeige (role odds)",
                    "Alle moeglichen Ergebnisse mit Wahrscheinlichkeit in Prozent vor dem Kauf zeigen, z. B. Liste oder Knopf 'Info'/'Details' (ein (i)-Symbol allein reicht nicht)")
            if not restricted:
                add("P1", n, "keine externe Variable mit policy ArePaidRandomItemsRestricted",
                    "Variable mit source external und policy ArePaidRandomItemsRestricted anlegen; das Spiel liest sie aus PolicyService")
            elif not any(_bound_to(x, restricted) for x in [n] + ancestors(n)):
                add("P1", n, f"Zufallskauf wird bei {', '.join(restricted)} nicht ausgeblendet oder gesperrt",
                    f"Visible oder Interactable des Elements (oder eines Elternteils) an {restricted[0]} binden (map: true -> false)")
        for o in odds:
            texts, bound = [], False
            for x in _subtree(o):
                t, b = _texts(x)
                texts += t
                bound = bound or b
            if not bound and not any("%" in t for t in texts) and not any(k in " ".join(texts).lower() for k in ("info", "details", "chance", "odds")):
                add("P1", o, "Chancen-Anzeige ohne Prozentwerte und ohne Beschriftung 'Info'/'Details'",
                    "Chancen als Prozent anzeigen (Summe 100 %) oder einen beschrifteten Knopf zur Liste")

    # P2 Preisklarheit
    for n in by_role.get("purchase", []) + rp:
        texts, bound, icon = [], False, False
        for x in _subtree(n):
            t, b = _texts(x)
            texts += t
            bound = bound or b
            icon = icon or x["className"] in ("ImageLabel", "ImageButton") and x is not n
        joined = " ".join(texts)
        has_price = bound or bool(re.search(r"\d", joined))
        if not has_price:
            add("P2", n, "Kauf-Element zeigt keinen Preis", "Preis als Text im Knopf oder direkt daneben (an die Preis-Variable gebunden)")
        if not icon and not CURRENCY_RE.search(joined):
            add("P2", n, "Waehrung nicht erkennbar", "Waehrungs-Symbol (ImageLabel) oder Kennung wie R$ neben den Preis setzen; Robux und Spielwaehrung muessen unterscheidbar sein")

    # P3 Schliessen
    closes = by_role.get("close", [])
    if closes:
        tv = [vp for vp in (ctx.profile or {}).get("viewports", []) if vp.get("input") == "Touch"]
        sizes = {}
        for vp in tv:
            ctx.active_queries = set()
            lay = Layout(ctx, ctx.rule_list, ctx.theme0, vp)
            for sg in ctx.screens:
                lay.screen(sg)
            for x, r, _ in lay.rects:
                if x.get("role") == "close":
                    sizes.setdefault(x["id"], []).append((min(r[2], r[3]), vp["id"]))
        ctx.active_queries = None
        for n in closes:
            small = [f"{s:.0f} px auf {v}" for s, v in sizes.get(n["id"], []) if s < 44]
            if small:
                add("P3", n, "Schliessen-Knopf kleiner als 44 px: " + ", ".join(small[:3]),
                    "Size mindestens 44x44 px (auch auf dem Telefon) oder eine unsichtbare groessere Trefferflaeche")
            if not is_interactive(ctx, n) or not n.get("events"):
                add("P3", n, "Schliessen-Element ist nicht bedienbar (kein Knopf oder kein Event)", "ImageButton/TextButton mit Activated -> Schliessen-Action")

    # P4 Countdown
    variables = ctx.doc.get("state", {}).get("variables", {})
    for n in by_role.get("timer", []):
        t = n.get("properties", {}).get("Text")
        root = str(t.get("$state", "")).split(".")[0] if isinstance(t, dict) else None
        if not root or variables.get(root, {}).get("source") != "external":
            add("P4", n, "Countdown ist nicht an eine externe Variable gebunden",
                "Text an eine Variable mit source external binden; die Zeit kommt vom Spiel (Server), nicht aus der UI")

    # P5 Externe Verweise
    for n in nodes:
        texts, _ = _texts(n)
        hit = next((m.group(0) for t in texts for m in [URL_RE.search(t or "")] if m), None)
        if hit or n.get("role") == "externalLink":
            add("P5", n, f"Verweis nach aussen ('{hit}')" if hit else "Element mit role externalLink",
                "Verweise auf Webseiten oder andere Plattformen sind nur eingeschraenkt erlaubt; Regeln bei Roblox pruefen oder entfernen")

    # P6 Handel
    tc = by_role.get("tradeConfirm", [])
    if tc:
        allowed = _policy_vars(ctx, "IsPaidItemTradingAllowed")
        for n in tc:
            if not allowed:
                add("P6", n, "keine externe Variable mit policy IsPaidItemTradingAllowed",
                    "Variable (source external, policy IsPaidItemTradingAllowed) anlegen und den Handel damit sperren")
            if not _bound_to(n, [k for k, v in variables.items() if v.get("source") == "external"], ("Interactable", "Active", "Visible")):
                add("P6", n, "Bestaetigung ist nicht an einen Spiel-Zustand gebunden",
                    "Interactable an eine externe Variable binden (z. B. kurz gesperrt, wenn sich das Angebot geaendert hat), damit eine zweite Bestaetigung noetig ist")
            lists = [x for x in nodes if "repeat" in x]
            if len(lists) < 2:
                add("P6", n, "Handel zeigt nicht beide Seiten als Liste", "eigene und fremde Angebote je als vollstaendige Liste anzeigen")

    # P7 Freitext
    for n in nodes:
        if n["className"] == "TextBox" and n.get("role") != "privateInput":
            add("P7", n, "TextBox: andere Spieler koennten den Text sehen", "Text im Spiel serverseitig filtern (TextService:FilterStringAsync); steht im Vertrag unter filterText")

    active, off = [], []
    for f in found:
        (off if f["rule"] in disabled else active).append(f)
    ctx.policy = active
    ctx.policy_disabled = [{"rule": r, "reason": disabled[r], "suppressed": sum(1 for f in off if f["rule"] == r)} for r in sorted(disabled)]
    return active


# ---------------------------------------------------------------- W13 Instanz-Budget
BUDGET_UI = 1500
BUDGET_ENTRY = 25


def _list_len(ctx, node):
    """Laenge der Liste hinter repeat (Mock, sonst default; verschachtelt: Feld eines Eintrags)."""
    path = node["repeat"]["$state"].split(".")
    variables = ctx.doc.get("state", {}).get("variables", {})
    if path[0] in variables:
        v = variables[path[0]]
        data = v.get("mock", v.get("default"))
    else:
        data = (ctx.repeat_of.get(path[0]) or [None])[0]
    for part in path[1:]:
        data = data.get(part) if isinstance(data, dict) else None
    return len(data) if isinstance(data, list) else 0


def _count(ctx, node, entries):
    """(Instanzen des Teilbaums, wobei repeat-Kinder mal Listenlaenge zaehlen)."""
    own = 1
    for ch in node.get("children", []):
        sub = _count(ctx, ch, entries)
        if "repeat" in ch:
            n = _list_len(ctx, ch)
            entries.append((ch["id"], sub, n))
            own += sub * n
        else:
            own += sub
    if node.get("styleLink"):
        own += 1  # StyleLink
    return own


def instance_budget(ctx):
    stats = {"screens": {}, "lists": {}}
    total = 0
    for sg in ctx.screens:
        entries = []
        n = _count(ctx, sg, entries)
        total += n
        stats["screens"][sg["id"]] = n
        for rid, per, length in entries:
            stats["lists"][rid] = {"perEntry": per, "entries": length}
            if per > BUDGET_ENTRY:
                ctx.warn("W13", f"{rid}: {per} Instanzen pro Listeneintrag (Budget {BUDGET_ENTRY}); bei langen Listen teuer. Eintrag vereinfachen")
    stats["total"] = total
    if total > BUDGET_UI:
        ctx.warn("W13", f"UI hat {total} Instanzen (Budget {BUDGET_UI}, Listen mit Mock-Daten gezaehlt). Weniger Dekor-Ebenen oder Listen kuerzen")
    ctx.stats = stats


# ---------------------------------------------------------------- W12 fester Wert statt Token
HINT_TYPES = ("Color3", "Font", "UDim")


def _canon(v):
    return json.dumps(v, sort_keys=True)


def token_hints(ctx, theme):
    """Fester Wert, fuer den es ein Token mit genau diesem Wert gibt: Token vorschlagen (W12)."""
    by_value = {}
    for s in ctx.sheets.values():
        if s.get("role") != "tokens":
            continue
        for k, v in s.get("tokens", {}).items():
            if isinstance(v, dict) and v.get("$type") in HINT_TYPES:
                by_value.setdefault(_canon(v), []).append(k)
    if not by_value:
        return
    semantic_names = {}
    if theme and theme in ctx.sheets:
        scope = token_scope(ctx, theme, theme)
        for k in ctx.sheets[theme].get("tokens", {}):
            v = resolve_token(scope, k)
            if isinstance(v, dict) and v.get("$type") in HINT_TYPES:
                semantic_names.setdefault(_canon(v), []).append(k)

    def hint(where, v, on_node):
        if not (isinstance(v, dict) and v.get("$type") in HINT_TYPES):
            return
        names = by_value.get(_canon(v))
        if not names:
            return
        sem = semantic_names.get(_canon(v))
        extra = f" (im Theme: {', '.join('$' + n for n in sorted(sem))})" if sem else ""
        best = f"{{\"$token\": \"{sorted(sem or names)[0]}\"}}"
        how = (f"Wert in eine StyleRule verschieben und dort {best} setzen (Tokens wirken nur in Regeln)" if on_node
               else f"Besser {best}")
        ctx.warn("W12", f"{where}: fester Wert {v.get('value', v.get('family'))}, dafuer gibt es Token "
                        f"{', '.join('$' + n for n in sorted(names))}{extra}. {how}")

    for n in ctx.nodes.values():
        for k, v in n.get("properties", {}).items():
            hint(f"{n['id']}.{k}", v, True)
    for s in ctx.sheets.values():
        if s["id"] in ctx.imported:
            continue
        for r, _ in walk_rules(s.get("rules", [])):
            for k, v in r.get("properties", {}).items():
                hint(f"Regel {r['id']}.{k}", v, False)


# ---------------------------------------------------------------- Vertrag UI <-> Spiel (V11, W11)
PY_TYPES = {"boolean": bool, "number": (int, float), "string": str, "Content": str}


def contract_checks(ctx):
    doc = ctx.doc
    variables = doc.get("state", {}).get("variables", {})
    for name, v in variables.items():
        if v.get("required") and v.get("source", "local") != "external":
            ctx.err("V11", f"Variable {name}: required gilt nur fuer source external")
    fires = [a for a in doc.get("actions", []) if a.get("kind") == "fireSignal"]
    if "signals" not in doc:
        if fires:
            ctx.warn("W11", f"{len(fires)} fireSignal-Aktion(en), aber kein Abschnitt signals: Nutzdaten sind untypisiert. "
                            f"Signale deklarieren: {', '.join(sorted({a['signal'] for a in fires}))}")
        return
    declared = doc["signals"]
    for a in fires:
        sig = declared.get(a["signal"])
        if sig is None:
            ctx.err("V11", f"Action {a['id']}: Signal {a['signal']} ist nicht in signals deklariert")
            continue
        fields = sig.get("fields", {})
        payload = a.get("payload") or {}
        for k in sorted(set(fields) - set(payload)):
            ctx.err("V11", f"Action {a['id']}: Feld {k} von {a['signal']} fehlt in den Nutzdaten")
        for k in sorted(set(payload) - set(fields)):
            ctx.err("V11", f"Action {a['id']}: Feld {k} ist bei {a['signal']} nicht deklariert")
        for k in sorted(set(payload) & set(fields)):
            pv, t = payload[k], fields[k]
            if isinstance(pv, dict):
                continue  # $state-Bindungen: Typ haengt am State, wird beim Export typisiert
            want = PY_TYPES.get(t)
            if want and (not isinstance(pv, want) or (t == "number" and isinstance(pv, bool))):
                ctx.err("V11", f"Action {a['id']}: Feld {k} von {a['signal']} ist {t}, Wert {json.dumps(pv)[:40]} passt nicht")
    for name in sorted(set(declared) - {a["signal"] for a in fires}):
        ctx.warn("W11", f"Signal {name} ist deklariert, aber keine fireSignal-Aktion loest es aus")


# ---------------------------------------------------------------- Design-Warnungen (W2-W4)
SIZE_PROPS = {"Size", "AutomaticSize"}
TEXT_CLASSES = {"TextLabel", "TextButton", "TextBox"}
BOLD = {"SemiBold", "Bold", "ExtraBold", "Heavy"}
LAYOUTS = {"UIListLayout", "UIGridLayout", "UITableLayout", "UIPageLayout"}


def styled(ctx, node, rule_list, theme, pseudo=None):
    """Basiszustand ohne :State. @Query-Regeln nur, wenn ctx.active_queries gesetzt ist (Layout pro Bildschirm).
    Sortiert nach priority, dann Reihenfolge; direkte Werte gewinnen. pseudo='UIPadding' liefert die Werte
    der Pseudo-Instance statt die des Elements."""
    hits = []
    for order, (s, r, cx) in enumerate(rule_list):
        for parts in cx:
            if parts[-1][1]["pseudo"] != pseudo or any(c["states"] for _, c in parts):
                continue
            if ctx.active_queries is None and any(c["queries"] for _, c in parts):
                continue
            if complex_matches(ctx, parts, node):
                hits.append((r.get("priority", 0), order, s, r))
                break
    out = {}
    for _, _, s, r in sorted(hits, key=lambda h: (h[0], h[1])):
        scope = token_scope(ctx, s["id"], theme)
        for k, v in r.get("properties", {}).items():
            out[k] = resolve_token(scope, v["$token"]) if isinstance(v, dict) and "$token" in v else v
    if pseudo is None:
        out.update(node.get("properties", {}))
    return out


def luminance(hexcol):
    return rgb_luminance([int(hexcol[i:i + 2], 16) for i in (1, 3, 5)])


def rgb_luminance(rgb):
    ch = [c / 255 for c in rgb]
    ch = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in ch]
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def color_of(v):
    return v["value"] if isinstance(v, dict) and v.get("$type") == "Color3" else None


def canvas_number(v):
    if type(v) not in (int, float) or not math.isfinite(v):
        raise ValueError("ungültige Verlaufsgeometrie")
    return v


def gradient_contrast(fg, paint, size, rect):
    """Minimum over the whole text rectangle, using the same axis as paintStopsCss."""
    if not isinstance(paint, dict) or paint.get("type", "linear") != "linear":
        raise ValueError("kein linearer Verlauf")
    w, h = size
    x, y, width, height = rect
    cx, cy = map(canvas_number, paint.get("center", [.5, .5]))
    sx, sy = map(canvas_number, paint.get("scale", [1, 1]))
    if min(sx, sy, w, h, width, height) <= 0 or x < 0 or y < 0 or x+width > w or y+height > h:
        raise ValueError("Textrahmen ausserhalb der messbaren Fläche")
    angle = math.radians(canvas_number(paint.get("angle", 0)) % 360)
    dx, dy = math.cos(angle), math.sin(angle)
    length = (abs(w*dx) + abs(h*dy)) * sx
    projected = [.5 + ((px-cx*w)*dx + (py-cy*h)*dy) / length
                 for px in (x, x+width) for py in (y, y+height)]
    lo, hi = min(projected), max(projected)
    raw = paint.get("stops")
    if not isinstance(raw, list) or not 2 <= len(raw) <= 20:
        raise ValueError("fehlende oder ungültige Farbstopps")
    stops = []
    for i, stop in enumerate(raw):
        if not isinstance(stop, dict) or not re.fullmatch(r"#[0-9a-fA-F]{6}", str(stop.get("color"))):
            raise ValueError("ungültiger Farbstopp")
        t = canvas_number(stop.get("at", i / (len(raw)-1)))
        if not 0 <= t <= 1 or canvas_number(stop.get("opacity", 1)) != 1:
            raise ValueError("transparenter oder ungültiger Farbstopp")
        stops.append((t, [int(stop["color"][j:j+2], 16) for j in (1, 3, 5)]))
    stops.sort(key=lambda stop: stop[0])
    # Outside the first/last stop the colour is constant. Equal positions
    # are discontinuities, never interpolate across the jump.
    if lo < stops[0][0]:
        stops.insert(0, (lo, stops[0][1]))
    if hi > stops[-1][0]:
        stops.append((hi, stops[-1][1]))
    target = luminance(fg)
    minimum = math.inf
    for (a, start), (b, end) in zip(stops, stops[1:]):
        left, right = max(a, lo), min(b, hi)
        if right <= left:
            continue
        def lum(t):
            f = (t-a)/(b-a)
            return rgb_luminance([v + (u-v)*f for v, u in zip(start, end)])
        # WCAG luminance is convex along an opaque sRGB segment. When channels
        # move in opposite directions its minimum can lie between the stops.
        low, high = sorted((lum(left), lum(right)))
        if any(v < u for v, u in zip(start, end)) and any(v > u for v, u in zip(start, end)):
            for _ in range(40):
                l, r = (2*left+right)/3, (left+2*right)/3
                if lum(l) <= lum(r):
                    right = r
                else:
                    left = l
            low = min(low, lum((left+right)/2))
        closest = max(low, min(target, high))
        minimum = min(minimum, (max(target, closest)+.05)/(min(target, closest)+.05))
    if not math.isfinite(minimum):
        raise ValueError("leere Verlaufsprojektion")
    return minimum


def canvas_text_rect(ctx, n, st, frame, fs, rules, theme):
    """Resolve child Scale/Offset and AnchorPoint in the parent's local space."""
    if frame is not ctx.parent.get(n["id"]) or frame["className"] not in ("Frame", "CanvasGroup"):
        raise ValueError("Verlauf liegt nicht im direkten Elternrahmen")
    if (fs.get("BackgroundTransparency", 0) != 0 or fs.get("GroupTransparency", 0) != 0 or
            st.get("TextTransparency", 0) != 0 or st.get("BackgroundTransparency", 0) != 1):
        raise ValueError("Transparenz oder zusätzliche Hintergrundfarbe")
    if any(props.get("Rotation", 0) or enum_val(props.get("AutomaticSize"), "None") != "None"
           for props in (fs, st)):
        raise ValueError("Drehung oder automatische Grösse")
    if any(c["className"] in LAYOUTS | {"UISizeConstraint", "UIAspectRatioConstraint", "UIScale"}
           for node in (frame, n) for c in node.get("children", [])):
        raise ValueError("Layout oder Grössenbeschränkung")
    if any(c["className"] == "UIGradient" and styled(ctx, c, rules, theme).get("Enabled", True) is not True
           for c in frame.get("children", [])) or any(c["className"] == "UIGradient" for c in n.get("children", [])):
        raise ValueError("deaktivierter Verlauf oder zusätzlicher Textverlauf")
    parent_size = udim2(fs.get("Size"), None)
    child_size = udim2(st.get("Size"), None)
    pos = udim2(st.get("Position"), None) if "Position" in st else [0, 0, 0, 0]
    anchor = vec2(st.get("AnchorPoint"), None) if "AnchorPoint" in st else [0, 0]
    if not parent_size or parent_size[0] or parent_size[2] or not child_size or not pos or not anchor:
        raise ValueError("keine festen lokalen Abmessungen")
    w, h = parent_size[1], parent_size[3]
    padding = next((styled(ctx, c, rules, theme) for c in frame.get("children", []) if c["className"] == "UIPadding"),
                   styled(ctx, frame, rules, theme, "UIPadding"))
    def pad(name, axis):
        p = padding.get("Padding" + name)
        if p is not None and p.get("$type") != "UDim":
            raise ValueError("dynamischer Innenabstand")
        scale, offset = udim(p)
        return scale * axis + offset
    left, top = pad("Left", w), pad("Top", h)
    cw, ch = w - left - pad("Right", w), h - top - pad("Bottom", h)
    sc = enum_val(st.get("SizeConstraint"), "RelativeXY")
    width = child_size[0]*(ch if sc == "RelativeYY" else cw) + child_size[1]
    height = child_size[2]*(cw if sc == "RelativeXX" else ch) + child_size[3]
    x = left + pos[0]*cw + pos[1] - anchor[0]*width
    y = top + pos[2]*ch + pos[3] - anchor[1]*height
    return (w, h), (x, y, width, height)


def design_checks(ctx, rule_list, themes):
    # W2: Groessen-Query misst ein Element, dessen Groesse selbst von einer @Query-Regel abhaengt
    for q in ctx.nodes.values():
        if q["className"] != "StyleQuery" or not set(q.get("conditions", {})) & {"MinSize", "MaxSize", "AspectRatioRange"}:
            continue
        measured = []
        p = ctx.parent.get(q["id"])
        while p is not None:
            measured.append(p)
            p = ctx.parent.get(p["id"])
        for s, r, cx in rule_list:
            if not SIZE_PROPS & set(r.get("properties", {})):
                continue
            for parts in cx:
                qs = [qq for _, c in parts for qq in c["queries"]]
                if qs and not parts[-1][1]["pseudo"] and any(complex_matches(ctx, parts, m) for m in measured):
                    ctx.warn("W2", f"StyleQuery '{q['name']}' misst {measured[0]['id']}, dessen Groesse (oder die eines Vorfahren) Regel {r['id']} per @{', @'.join(qs)} aendert. Die Queries sind gekoppelt; Query hoeher im Baum (z. B. an der ScreenGui) ansetzen.")

    # W3: Textkontrast im Basiszustand, pro Theme (WCAG: 4.5, grosse Schrift 3.0)
    canvas = ctx.doc.get("extensions", {}).get("swissui.canvas")
    paints = canvas.get("paints") if isinstance(canvas, dict) else None
    paints = paints if isinstance(paints, dict) else {}
    stacks = canvas.get("stacks") if isinstance(canvas, dict) else None
    stacks = stacks if isinstance(stacks, dict) else {}
    for n in ctx.nodes.values():
        if n["className"] not in TEXT_CLASSES:
            continue
        for theme in themes:
            st = styled(ctx, n, rule_list, theme)
            fg = color_of(st.get("TextColor3"))
            if not fg:
                continue
            bg, cur, cst, ratio = None, n, st, None
            # Kontur (UIStroke Contextual, >= 2 px, deckend) liegt direkt um die Glyphen: dann zaehlt sie als Hintergrund
            for ch in n.get("children", []):
                if ch["className"] != "UIStroke":
                    continue
                sst = styled(ctx, ch, rule_list, theme)
                mode = sst.get("ApplyStrokeMode", {})
                if (mode.get("value") if isinstance(mode, dict) else mode) == "Border":
                    continue
                th, tr = sst.get("Thickness", 1), sst.get("Transparency", 0)
                if isinstance(th, (int, float)) and th >= 2 and isinstance(tr, (int, float)) and tr <= 0.5 and color_of(sst.get("Color")):
                    bg, cur = color_of(sst["Color"]), None
            while cur is not None:
                stack = stacks.get(cur["id"])
                if isinstance(stack, dict) and (
                    stack.get("opacity", 1) != 1 or stack.get("blend", "normal") != "normal"
                    or isinstance(stack.get("mask"), dict) and stack["mask"].get("visible", True)
                    or any(isinstance(entry, dict) and entry.get("visible", True) and entry.get("opacity", 1) != 0
                           for field in ("fills", "effects") if isinstance(stack.get(field), list)
                           for entry in stack[field])
                ):
                    ctx.warn("W3", f"{n['id']}: Kontrast am Füllstapel von {cur['id']} manuell prüfen"
                             + (f" im Theme '{theme}'" if theme else ""))
                    break
                if cur["id"] in paints:
                    try:
                        dims, rect = canvas_text_rect(ctx, n, st, cur, cst, rule_list, theme)
                        ratio = gradient_contrast(fg, paints[cur["id"]], dims, rect)
                        bg = f"Verlauf von {cur['id']} im Textrahmen"
                    except (ValueError, TypeError, OverflowError, AttributeError) as exc:
                        ctx.warn("W3", f"{n['id']}: Kontrast am Verlauf von {cur['id']} manuell prüfen ({exc})"
                                 + (f" im Theme '{theme}'" if theme else ""))
                    break
                if cur is n and (ctx.parent.get(n["id"]) or {}).get("id") in paints and cst.get("BackgroundTransparency", 0) not in (0, 1):
                    cur = ctx.parent[n["id"]]
                    cst = styled(ctx, cur, rule_list, theme)
                    continue
                if cst.get("BackgroundTransparency", 0) < 1 and color_of(cst.get("BackgroundColor3")):
                    bg = color_of(cst["BackgroundColor3"])
                    break
                cur = ctx.parent.get(cur["id"])
                cst = styled(ctx, cur, rule_list, theme) if cur is not None else {}
            if not bg:
                continue
            size = st.get("TextSize") if isinstance(st.get("TextSize"), (int, float)) else 14
            font = st.get("FontFace") if isinstance(st.get("FontFace"), dict) else {}
            large = size >= 24 or (size >= 18.66 and font.get("weight") in BOLD)
            need = 3.0 if large else 4.5
            measured = ratio is not None
            if not measured:
                ratio = contrast(fg, bg)
            if ratio < need:
                shown = f"{ratio:.5f}" if measured and round(ratio, 2) >= need else f"{ratio:.2f}"
                ctx.warn("W3", f"{n['id']}: Kontrast {shown}:1 ({fg} auf {bg}) unter {need}:1" + (f" im Theme '{theme}'" if theme else ""))

    # W4: UIScale skaliert um den AnchorPoint seines Elements
    scaled = []
    for s, r, cx in rule_list:
        for parts in cx:
            if parts[-1][1]["pseudo"] == "UIScale":
                scaled += [(n, f"Regel {r['id']}") for n in ctx.nodes.values() if complex_matches(ctx, parts, n)]
    for a in ctx.doc.get("animations", []):
        t = ctx.nodes.get(a["target"])
        if t and t["className"] == "UIScale" and ctx.parent.get(t["id"]) is not None:
            scaled.append((ctx.parent[t["id"]], f"Animation {a['id']}"))
    for n, why in scaled:
        st = styled(ctx, n, rule_list, themes[0])
        ap = st["AnchorPoint"].get("value", [0, 0]) if isinstance(st.get("AnchorPoint"), dict) else [0, 0]
        if ap != [0.5, 0.5]:
            ctx.warn("W4", f"{why}: UIScale auf {n['id']} skaliert um AnchorPoint {ap}, nicht um die Mitte. AnchorPoint 0.5, 0.5 setzen.")
        par = ctx.parent.get(n["id"])
        if par is not None and any(c["className"] in LAYOUTS for c in par.get("children", [])):
            ctx.warn("W4", f"{why}: {n['id']} wird von einem Layout positioniert; Element in einen Wrapper-Frame legen, damit es um die Mitte skaliert.")


    # W7: SortOrder Name (Standard) mit gleichnamigen oder wiederholten Geschwistern -> Reihenfolge zufaellig
    for lay in ctx.nodes.values():
        if lay["className"] not in LAYOUTS or ctx.parent.get(lay["id"]) is None:
            continue
        so = styled(ctx, lay, rule_list, themes[0]).get("SortOrder")
        order = so.get("value") if isinstance(so, dict) else "Name"
        if order != "Name":
            continue
        sibs = [c for c in ctx.parent[lay["id"]].get("children", [])
                if c["className"] not in LAYOUTS and c["className"] not in NON_LAYOUT and ctx.is_a(c["className"], "GuiObject")]
        names = [c["name"] for c in sibs]
        reps = [c["id"] for c in sibs if "repeat" in c]
        dups = sorted({n for n in names if names.count(n) > 1})
        if reps or dups:
            what = (f"wiederholte Knoten {', '.join(reps)}" if reps else "") + (" und " if reps and dups else "") + \
                   (f"gleiche Namen {', '.join(dups)}" if dups else "")
            ctx.warn("W7", f"{lay['id']} sortiert nach Name (SortOrder Standard), aber {what}: Reihenfolge ist nicht festgelegt, LayoutOrder wirkt nicht. SortOrder LayoutOrder setzen.")


# ---------------------------------------------------------------- Layout-Naeherung + Sperrzonen (V10, W5, W6)
NON_LAYOUT = {"StyleQuery", "StyleLink", "ParticleEmitter2D", "AnimationPlayer"}
DEFAULT_SIZE = {"TextLabel": [0, 200, 0, 50], "TextButton": [0, 200, 0, 50], "TextBox": [0, 200, 0, 50]}
SIZE_CONDITIONS = {"MinSize", "MaxSize", "AspectRatioRange"}


def is_gui_object(ctx, n):
    if n["className"] in NON_LAYOUT or n["className"].startswith("UI"):
        return False
    return ctx.is_a(n["className"], "GuiObject") if ctx.reg else True


def is_interactive(ctx, n):
    return bool(n.get("events")) or ctx.is_a(n["className"], "GuiButton") or n["className"] in ("TextBox", "ImageButton", "TextButton")


def udim2(v, default):
    return v["value"] if isinstance(v, dict) and v.get("$type") == "UDim2" else default


def udim(v):
    return v["value"] if isinstance(v, dict) and v.get("$type") == "UDim" else [0, 0]


def vec2(v, default):
    return v["value"] if isinstance(v, dict) and v.get("$type") == "Vector2" else default


def enum_val(v, default):
    return v["value"] if isinstance(v, dict) and v.get("$type") == "Enum" else default


def intersect(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    return (x1, y1, x2 - x1, y2 - y1) if x2 > x1 and y2 > y1 else None


def query_active(q, parent_rect, vp):
    """Bedingungen gegen den Testbildschirm. Annahmen: ReducedMotion aus, PreferredTextSize Medium."""
    for k, v in q.get("conditions", {}).items():
        if k == "PreferredInput" and enum_val(v, None) != vp["input"]:
            return False
        if k == "ReducedMotionEnabled" and v is not False:
            return False
        if k == "PreferredTextSize" and enum_val(v, None) != "Medium":
            return False
        if k == "ViewportDisplaySize" and enum_val(v, None) != vp.get("displaySize"):
            return False
        if k in SIZE_CONDITIONS:
            if parent_rect is None:
                return False
            if k == "MinSize" and (parent_rect[2] < v["value"][0] or parent_rect[3] < v["value"][1]):
                return False
            if k == "MaxSize" and not (parent_rect[2] < v["value"][0] and parent_rect[3] < v["value"][1]):
                return False
            if k == "AspectRatioRange" and not (v["value"][0] <= parent_rect[2] / max(parent_rect[3], 1e-6) < v["value"][1]):
                return False
    return True


class Layout:
    """Vereinfachte Roblox-Layout-Engine fuer die Zonenpruefung: UDim2, AnchorPoint, UIPadding (echt und ::),
    UIListLayout, UIGridLayout, UISizeConstraint, ScrollingFrame-Clipping, repeat mit Mock-Laenge.
    Kein Flex, keine Textmessung, AutomaticSize nur fuer Kinder-Platz."""

    def __init__(self, ctx, rule_list, theme, vp):
        self.ctx, self.rules, self.theme, self.vp = ctx, rule_list, theme, vp
        self.rects = []  # (node, rect, clip)

    def st(self, n, pseudo=None):
        return styled(self.ctx, n, self.rules, self.theme, pseudo)

    def child_props(self, n, cls):
        real = [c for c in n.get("children", []) if c["className"] == cls]
        props = self.st(n, cls)
        if real:
            props = {**props, **self.st(real[0])}
        return props if (real or props) else None

    def input_queries(self, n):
        for q in n.get("children", []):
            if q["className"] == "StyleQuery" and not set(q.get("conditions", {})) & SIZE_CONDITIONS and query_active(q, None, self.vp):
                self.ctx.active_queries.add((n["id"], q["name"]))

    def size_queries(self, n, rect):
        for q in n.get("children", []):
            if q["className"] == "StyleQuery" and set(q.get("conditions", {})) & SIZE_CONDITIONS and query_active(q, rect, self.vp):
                self.ctx.active_queries.add((n["id"], q["name"]))

    def size_of(self, n, st, c):
        s = udim2(st.get("Size"), DEFAULT_SIZE.get(n["className"], [0, 100, 0, 100]))
        w, h = s[0] * c[2] + s[1], s[2] * c[3] + s[3]
        lim = self.child_props(n, "UISizeConstraint")
        if lim:
            mx, mn = vec2(lim.get("MaxSize"), [1e9, 1e9]), vec2(lim.get("MinSize"), [0, 0])
            w, h = min(max(w, mn[0]), mx[0]), min(max(h, mn[1]), mx[1])
        return w, h

    def screen(self, sg):
        W, H = self.vp["size"]
        self.input_queries(sg)
        st = self.st(sg)
        if st.get("Enabled") is False:
            return
        inset = enum_val(st.get("ScreenInsets"), "CoreUISafeInsets")
        top = self.vp["topInset"] if inset in ("CoreUISafeInsets", "TopbarSafeInsets") and st.get("IgnoreGuiInset") is not True else 0
        rect = (0, top, W, H - top)
        self.size_queries(sg, rect)
        self.children(sg, rect, (0, 0, W, H))

    def children(self, p, rect, clip):
        pad = self.child_props(p, "UIPadding") or {}
        pl, pr, pt, pb = (udim(pad.get(k)) for k in ("PaddingLeft", "PaddingRight", "PaddingTop", "PaddingBottom"))
        c = (rect[0] + pl[0] * rect[2] + pl[1], rect[1] + pt[0] * rect[3] + pt[1],
             rect[2] - (pl[0] + pr[0]) * rect[2] - pl[1] - pr[1], rect[3] - (pt[0] + pb[0]) * rect[3] - pt[1] - pb[1])
        kids = []
        for k in p.get("children", []):
            if not is_gui_object(self.ctx, k):
                continue
            count = 1
            if "repeat" in k:
                mock = self.ctx.doc.get("state", {}).get("variables", {}).get(k["repeat"]["$state"], {}).get("mock")
                count = len(mock) if isinstance(mock, list) else 3
            kids += [k] * count
        lst, grid = self.child_props(p, "UIListLayout"), self.child_props(p, "UIGridLayout")
        if lst or grid:
            def lo(k):
                v = self.st(k).get("LayoutOrder", 0)
                return v if isinstance(v, (int, float)) else 0
            kids.sort(key=lo)
        x, y, line_h = c[0], c[1], 0
        for k in kids:
            self.input_queries(k)
            st = self.st(k)
            if st.get("Visible") is False:
                continue
            if grid:
                cs, cp = udim2(grid.get("CellSize"), [0, 100, 0, 100]), udim2(grid.get("CellPadding"), [0, 5, 0, 5])
                w, h = cs[0] * c[2] + cs[1], cs[2] * c[3] + cs[3]
                px, py = cp[0] * c[2] + cp[1], cp[2] * c[3] + cp[3]
                if x > c[0] and x + w > c[0] + c[2] + 0.5:
                    x, y = c[0], y + line_h + py
                r = (x, y, w, h)
                x, line_h = x + w + px, h
            else:
                w, h = self.size_of(k, st, c)
                if lst and enum_val(lst.get("FillDirection"), "Vertical") == "Vertical":
                    gap = udim(lst.get("Padding"))
                    ox = {"Left": 0, "Center": (c[2] - w) / 2, "Right": c[2] - w}[enum_val(lst.get("HorizontalAlignment"), "Left")]
                    r = (c[0] + ox, y, w, h)
                    y += h + gap[0] * c[3] + gap[1]
                elif lst:
                    gap = udim(lst.get("Padding"))
                    r = (x, c[1], w, h)
                    x += w + gap[0] * c[2] + gap[1]
                else:
                    pos, ap = udim2(st.get("Position"), [0, 0, 0, 0]), vec2(st.get("AnchorPoint"), [0, 0])
                    r = (c[0] + pos[0] * c[2] + pos[1] - ap[0] * w, c[1] + pos[2] * c[3] + pos[3] - ap[1] * h, w, h)
            self.size_queries(k, r)
            kclip = intersect(clip, r) if (k["className"] == "ScrollingFrame" or st.get("ClipsDescendants") is True) else clip
            self.rects.append((k, r, kclip))
            if k.get("children") and kclip:
                inner = (r[0], r[1], r[2], 1e5) if k["className"] == "ScrollingFrame" else r
                self.children(k, inner, kclip)


def zone_dim(v, total):
    """px-Zahl, null (= ganze Laenge) oder {scale, offset, max} relativ zum Bildschirm."""
    if v is None:
        return total
    if isinstance(v, dict):
        d = v.get("scale", 0) * total + v.get("offset", 0)
        return min(d, v["max"]) if "max" in v else d
    return v


def zone_applies(z, vp):
    if z.get("inputs") and vp["input"] not in z["inputs"]:
        return False
    dev, m = z.get("devices", {}), min(vp["size"])
    if "minAxisMax" in dev and m > dev["minAxisMax"]:
        return False
    if "minAxisMin" in dev and m < dev["minAxisMin"]:
        return False
    return True


def zone_rect(z, vp):
    W, H = vp["size"]
    w, h = zone_dim(z["size"][0], W), zone_dim(z["size"][1], H)
    ox, oy = z.get("offset", [0, 0])
    a = z["anchor"]
    x = W - w - ox if a in ("right", "topRight", "bottomRight") else ox
    y = H - h - oy if a in ("bottom", "bottomLeft", "bottomRight") else oy
    return (x, y, w, h)


def safe_area_checks(ctx, rule_list, theme):
    prof = ctx.profile
    sa = ctx.doc.get("safeAreas", {})
    enabled = set(sa.get("enable", []))
    disabled = {d["zone"] for d in sa.get("disable", [])}
    zones = [z for z in prof["zones"] + sa.get("extraZones", [])
             if (not z.get("optional") or z["id"] in enabled) and z["id"] not in disabled]
    # Touch-Zonen entfallen fuer ScreenGuis, die beim Anzeigen die Touch-Steuerung ausblenden:
    # Enabled = {$state X} und services.GuiService.TouchControlsEnabled = {$state X, map: true -> false}
    tce = ctx.doc.get("services", {}).get("GuiService", {}).get("TouchControlsEnabled")
    hides_touch = set()
    if isinstance(tce, dict) and "$state" in tce:
        cases = {c["when"]: c["value"] for c in tce.get("map", {}).get("cases", [])}
        for sg in ctx.screens:
            en = sg.get("properties", {}).get("Enabled")
            if isinstance(en, dict) and en.get("$state") == tce["$state"] and "map" not in en and cases.get(True) is False:
                hides_touch.add(sg["id"])
    if tce is False:
        hides_touch = {sg["id"] for sg in ctx.screens}
    # Erweiterung rui.coregui (Vollbild-Menue, wie im Renderer): Touch-Steuerung und Chat sind aus, solange die UI offen ist
    cg = ctx.doc.get("extensions", {}).get("rui.coregui", {})
    if cg.get("touchControls") is False:
        hides_touch = {sg["id"] for sg in ctx.screens}
    if "Chat" in cg.get("disableCoreGui", []):
        zones = [z for z in zones if z["id"] != "chat"]

    def screen_of(n):
        while ctx.parent.get(n["id"]) is not None:
            n = ctx.parent[n["id"]]
        return n["id"]

    reported = set()
    for vp in prof["viewports"]:
        ctx.active_queries = set()
        lay = Layout(ctx, rule_list, theme, vp)
        for sg in ctx.screens:
            lay.screen(sg)
        for n, r, clip in lay.rects:
            if not is_interactive(ctx, n):
                continue
            vis = intersect(r, clip) if clip else None
            if not vis:
                continue
            for z in zones:
                if not zone_applies(z, vp):
                    continue
                if "Touch" in z.get("inputs", []) and screen_of(n) in hides_touch:
                    continue
                hit = intersect(vis, zone_rect(z, vp))
                key = (n["id"], z["id"], vp["id"])
                if hit and key not in reported:
                    reported.add(key)
                    msg = (f"{n['id']} ({n['className']}) liegt auf {vp['id']} ({vp['size'][0]}x{vp['size'][1]}, {vp['input']}) "
                           f"in Sperrzone '{z['id']}', Ueberlappung {hit[2]:.0f}x{hit[3]:.0f} px")
                    if z.get("status") == "measured":
                        ctx.err("V10", msg)
                    else:
                        ctx.warn("W5", msg + " [Zonenmass vorlaeufig]")
    ctx.active_queries = None

    # W6: Overlay-ScreenGui (ohne interaktive Elemente) muss unter interaktiven ScreenGuis liegen
    def order(sg):
        v = sg.get("properties", {}).get("DisplayOrder", 0)
        return v if isinstance(v, (int, float)) else 0
    inter = [sg for sg in ctx.screens if any(is_interactive(ctx, n) for n, _ in walk(sg))]
    for sg in ctx.screens:
        if sg in inter:
            continue
        for other in inter:
            if order(sg) >= order(other):
                ctx.warn("W6", f"Overlay {sg['id']} (DisplayOrder {order(sg)}) can cover buttons on {other['id']} (DisplayOrder {order(other)}). Lower the overlay display order.")
        if enum_val(sg.get("properties", {}).get("ScreenInsets"), "CoreUISafeInsets") != "None":
            ctx.warn("W6", f"Overlay {sg['id']} does not extend behind the top bar because ScreenInsets is not None")


# ---------------------------------------------------------------- Stapelreihenfolge (W10)
DEFAULT_VIEWPORT = {"id": "desktop-1080", "size": [1920, 1080], "input": "KeyboardAndMouse", "topInset": 58}
IMAGE_CLASSES = {"ImageLabel", "ImageButton"}


def num(v, default):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else default


def covers(ctx, st, cls):
    """Deckt das Element seine Flaeche (sichtbarer Hintergrund oder Bild)?"""
    if num(st.get("BackgroundTransparency"), 0) < 0.5:
        return True
    if cls in IMAGE_CLASSES and st.get("Image") and num(st.get("ImageTransparency"), 0) < 0.5:
        return True
    return False


def stacking_checks(ctx, rule_list, theme):
    """W10 (Issue #7): Geschwister ohne Layout, die sich ueberlappen und denselben ZIndex haben, stapelt Roblox
    nach der Reihenfolge im Baum. Deckt eines davon die Flaeche, haengt das Bild an dieser Reihenfolge.
    Gemessen mit der Layout-Naeherung auf einem Desktop-Bildschirm."""
    vp = (ctx.profile or {}).get("viewports", [DEFAULT_VIEWPORT])[0]
    ctx.active_queries = set()
    lay = Layout(ctx, rule_list, theme, vp)
    for sg in ctx.screens:
        lay.screen(sg)
    ctx.active_queries = None
    by_parent = {}
    for n, r, clip in lay.rects:
        p = ctx.parent.get(n["id"])
        if p is None or any(c["className"] in LAYOUTS for c in p.get("children", [])):
            continue
        by_parent.setdefault(p["id"], []).append((n, r))
    for pid, items in by_parent.items():
        info = []
        for n, r in items:
            st = styled(ctx, n, rule_list, theme)
            info.append((n, r, num(st.get("ZIndex"), 1), covers(ctx, st, n["className"])))
        # Gefaehrlich ist ein deckendes frueheres Geschwister, das ein spaeteres (fast) ganz enthaelt:
        # dreht sich die Reihenfolge, verschwindet das spaetere dahinter (Backdrop ueber Inhalt).
        for i, (a, ra, za, ca) in enumerate(info):
            if not ca:
                continue
            hidden = []
            for b, rb, zb, _ in info[i + 1:]:
                if b["id"] == a["id"] or zb != za or b["id"] in hidden:
                    continue
                hit = intersect(ra, rb)
                if hit and rb[2] * rb[3] > 0 and hit[2] * hit[3] >= 0.9 * rb[2] * rb[3]:
                    hidden.append(b["id"])
            if hidden:
                shown = ", ".join(hidden[:4]) + (f" und {len(hidden) - 4} weitere" if len(hidden) > 4 else "")
                ctx.warn("W10", f"{pid}: {a['id']} deckt {shown} bei gleichem ZIndex {za:g}; dass {a['id']} darunter liegt, "
                                f"haengt nur an der Reihenfolge im Baum. Eigenen ZIndex per Regel setzen, z. B. ZIndex 0 fuer {a['id']}.")


def load_design_module():
    """schema/design.py laden (auch wenn validate.py per Pfad oder mit python -I laeuft)."""
    import importlib.util
    if "rui_design_schema" in sys.modules:
        return sys.modules["rui_design_schema"]
    spec = importlib.util.spec_from_file_location("rui_design_schema", os.path.join(HERE, "design.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["rui_design_schema"] = mod
    spec.loader.exec_module(mod)
    return mod


def default_profile():
    p = os.path.join(HERE, "safe-areas", "roblox-coregui.json")
    return p if os.path.exists(p) else None


def default_registry():
    p = os.path.join(HERE, "..", "api-registry", "ui-registry.json")
    return p if os.path.exists(p) else None


def main(argv):
    args = {"schema": os.path.join(HERE, "roblox-ui-document.schema.json"), "registry": default_registry(), "profile": default_profile()}
    pos = []
    it = iter(argv)
    for a in it:
        if a in ("--schema", "--registry", "--profile"):
            args[a[2:]] = next(it)
        else:
            pos.append(a)
    doc = json.load(open(pos[0], encoding="utf-8"))
    schema = json.load(open(args["schema"], encoding="utf-8"))
    registry = json.load(open(args["registry"], encoding="utf-8")) if args["registry"] else None
    errs = [f"SCHEMA {list(e.absolute_path)}: {e.message[:200]}" for e in jsonschema.Draft202012Validator(schema).iter_errors(doc)]
    warns = []
    if not errs:
        doc, errs = load_design_module().resolve(doc, pos[0])
    if not errs:
        profile = json.load(open(args["profile"], encoding="utf-8")) if args["profile"] else None
        ctx = Ctx(doc, registry, profile)
        semantic(ctx)
        errs, warns = ctx.errors, ctx.warnings
        if not registry:
            warns.append("INFO ohne API Registry: V2, V3 und Klassenpruefung in V4 uebersprungen")
    for e in errs:
        print("FEHLER ", e)
    for w in warns:
        print("WARNUNG", w)
    print("OK" if not errs else f"{len(errs)} Fehler", f"({len(warns)} Warnungen)")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
