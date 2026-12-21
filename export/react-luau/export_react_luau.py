#!/usr/bin/env python3
"""Roblox UI Document (Schema v2) -> React Luau fuer jsdotlua/react 17.

Aufruf:
    python3 -I export/react-luau/export_react_luau.py <dokument.json> --out <ordner>
        [--packages LUAU-AUSDRUCK] [--asset-map uris.json] [--debug-ids] [--fail-on-contract-change] [--runtime embedded|package]
        [--registry PFAD] [--schema PFAD]

Erzeugt <ordner>/<Name>/ als Rojo-kompatibles ModuleScript mit:
    init.luau          mount(), App, Styles
    App.luau           React-Komponente (Instance Tree, State, Actions, Animationen)
    Styles.luau        StyleSheets, StyleRules, StyleDerive, Tokens als native Instances
    Assets.luau        Asset-ID -> URI
    Mock.luau          Beispieldaten fuer externe State-Variablen
    Localization.luau  LocalizationTable (nur wenn das Dokument LocalizedStrings hat)
    Runtime.luau       kleine Laufzeit-Hilfen (unveraendert kopiert)
    Contract.luau      Vertrag mit dem Spiel: externe Variablen, Signale, Beta-Features, Vertrags-Hash
    Manifest.luau      Dokument-Hash, Exporter- und API-Version, Dateiliste (einzige Datei mit dem Hash)

Schreiben: nur Dateien mit geaendertem Inhalt, atomar (erst .tmp, dann umbenennen), siehe write_export().

Grundsaetze:
- Deterministisch: gleicher Inhalt ergibt byte-gleichen Output (Objekt-Schluessel werden
  sortiert, Arrays behalten ihre Reihenfolge, keine Zeitstempel, keine Pfade).
- Direkte Properties gewinnen in Roblox gegen StyleRules. Der Export setzt deshalb nur
  die Properties, die im Dokument direkt stehen, nie Default-Werte.
- StyleSheets sind native Instances und werden in Styles.luau gebaut, nicht als React-Props.
- Vor dem Export laeuft der Validator (Schema + Regeln V1-V10). Fehler brechen ab.
"""
import hashlib
import importlib.util
import json
import os
import re
import sys

EXPORTER_VERSION = "0.2.0"
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
DEFAULT_PACKAGES = 'game:GetService("ReplicatedStorage"):WaitForChild("Packages")'

LUAU_KEYWORDS = {
    "and", "break", "do", "else", "elseif", "end", "false", "for", "function", "if", "in",
    "local", "nil", "not", "or", "repeat", "return", "then", "true", "until", "while",
    "continue", "export", "type", "typeof",
}
# Namen, die im generierten App-Modul schon belegt sind
RESERVED = LUAU_KEYWORDS | {
    "React", "Runtime", "Assets", "Styles", "Packages", "GuiService", "e", "props", "App",
    "ANIMATIONS", "playAnimation", "targets", "game", "script", "task", "string", "table",
    "math", "tostring", "tonumber", "Instance", "Enum", "Content", "Color3", "UDim", "UDim2",
    "Vector2", "Vector3", "CFrame", "Rect", "Font", "TweenInfo", "NumberRange", "NumberSequence",
    "NumberSequenceKeypoint", "ColorSequence", "ColorSequenceKeypoint", "styles", "localization",
}
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ExportError(Exception):
    pass


RUNTIME_FILE = os.path.join(HERE, "runtime", "Runtime.luau")


def runtime_version():
    with open(RUNTIME_FILE, encoding="utf-8") as f:
        m = re.search(r'^Runtime\.version = "([0-9]+\.[0-9]+\.[0-9]+)"', f.read(), re.M)
    if not m:
        raise ExportError("Runtime.version fehlt in runtime/Runtime.luau")
    return m.group(1)


# ---------------------------------------------------------------- Luau-Literale
def lstr(s):
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif o < 32 or o == 127:
            out.append("\\%03d" % o)
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def lnum(x):
    if isinstance(x, bool):
        raise ExportError("Bool ist keine Zahl")
    if isinstance(x, int):
        return str(x)
    if x != x or x in (float("inf"), float("-inf")):
        raise ExportError(f"Zahl nicht darstellbar: {x}")
    if x.is_integer() and abs(x) < 1e15:
        return str(int(x))
    return repr(x)


def lkey(k):
    return k if IDENT.match(k) and k not in LUAU_KEYWORDS else f"[{lstr(k)}]"


def pascal(s):
    return "".join(p[:1].upper() + p[1:] for p in re.split(r"[^A-Za-z0-9]+", s) if p)


def camel(s):
    p = pascal(s)
    return p[:1].lower() + p[1:]


def canonical_hash(doc):
    data = json.dumps(doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------- Code-Puffer
class Code:
    def __init__(self):
        self.lines = []
        self.level = 0

    def line(self, text=""):
        self.lines.append(("\t" * self.level + text) if text else "")

    def indent(self):
        self.level += 1

    def dedent(self):
        self.level -= 1

    def text(self):
        return "\n".join(self.lines).rstrip("\n") + "\n"


def load_validator():
    path = os.path.join(ROOT, "schema", "validate.py")
    spec = importlib.util.spec_from_file_location("rui_validate", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def walk(node, parent=None):
    yield node, parent
    for c in node.get("children", []):
        yield from walk(c, node)


# ---------------------------------------------------------------- Exporter
class Exporter:
    def __init__(self, doc, registry, packages=DEFAULT_PACKAGES, asset_map=None, debug_ids=False, runtime="embedded"):
        if runtime not in ("embedded", "package"):
            raise ExportError(f"runtime muss embedded oder package sein, nicht {runtime}")
        self.runtime = runtime
        self.doc = doc
        self.reg = registry
        self.packages = packages
        self.asset_map = asset_map or {}
        self.debug_ids = debug_ids
        canvas = (doc.get("extensions") or {}).get("swissui.canvas", {})
        self.motion = canvas.get("transitions", {}) if isinstance(canvas, dict) else {}
        self.has_motion = False
        self.fx = canvas.get("fx") or {} if isinstance(canvas, dict) else {}
        self.warnings = []
        self.module = pascal(doc["meta"]["name"]) or "UI"
        self.screens = doc.get("screens") or [doc["root"]]
        self.nodes, self.parent = {}, {}
        for s in self.screens:
            for n, p in walk(s):
                self.nodes[n["id"]] = n
                self.parent[n["id"]] = p
        self.sheets = {s["id"]: s for s in doc.get("stylesheets", [])}
        # Issue #13: aus der Design-Datei importierte StyleSheets baut das gemeinsame Modul _Design
        self.design = (doc.get("extensions") or {}).get("rui.design")
        self.imported = set(self.design["sheets"]) if self.design else set()
        self.components = {}
        self.uses_components = False
        self.assets = {a["id"]: a for a in doc.get("assets", [])}
        self.actions = {a["id"]: a for a in doc.get("actions", [])}
        self.animations = {a["id"]: a for a in doc.get("animations", [])}
        self.vars = doc.get("state", {}).get("variables", {})
        self.used_names = set(RESERVED)
        self.var_local = {}
        self.var_setter = {}
        for name in sorted(self.vars):
            self.var_local[name] = self.alloc(name)
            if self.vars[name].get("source", "local") != "external":
                self.var_setter[name] = self.alloc("set" + name[:1].upper() + name[1:])
        self.localized = {}
        self.uses_localization = '"LocalizedString"' in json.dumps(self.screens)
        self.screen_ids = {sc["id"] for sc in self.screens}
        # Knoten, die eine Objekt-Referenz brauchen (Animationsziele, Ref-Werte)
        self.ref_nodes = set(self.screen_ids) if self.fx else set()
        for a in doc.get("animations", []):
            self.ref_nodes.add(a["target"])
        for n in self.nodes.values():
            for v in (n.get("properties") or {}).values():
                if isinstance(v, dict) and v.get("$type") == "Ref":
                    self.ref_nodes.add(n["id"])
                    self.ref_nodes.add(v["node"])
        self.ref_local = {nid: self.alloc("ref" + pascal(nid)) for nid in sorted(self.ref_nodes)}
        self.init_fns = {}
        self.repeat_ids = set()
        for s in self.screens:
            self._mark_repeats(s, False)
        for nid in sorted(self.ref_nodes):
            if nid in self.repeat_ids:
                raise ExportError(f"Knoten {nid}: Animationsziele und Ref-Werte innerhalb von repeat werden nicht unterstuetzt")
        # Animationen, die ueber ein Event an einem Knoten starten
        self.event_anims = {}
        for a in doc.get("animations", []):
            trig = a.get("trigger", "manual")
            if isinstance(trig, dict):
                node = trig.get("node", a["target"])
                self.event_anims.setdefault(node, {}).setdefault(trig["event"], []).append(a["id"])

    def _mark_repeats(self, node, inside):
        inside = inside or "repeat" in node
        if inside:
            self.repeat_ids.add(node["id"])
        for c in node.get("children", []):
            self._mark_repeats(c, inside)

    def alloc(self, base):
        base = base if IDENT.match(base) else camel(base)
        name, i = base, 2
        while name in self.used_names:
            name = f"{base}{i}"
            i += 1
        self.used_names.add(name)
        return name

    def warn(self, msg):
        if msg not in self.warnings:
            self.warnings.append(msg)

    # ---------------------------------------------------------- Registry
    def cls(self, name):
        return (self.reg or {}).get("classes", {}).get(name)

    def prop(self, class_name, prop):
        c = self.cls(class_name)
        if not c:
            return None
        for cn in [class_name] + c.get("inherits", []):
            for p in (self.cls(cn) or {}).get("properties", []):
                if p["name"] == prop:
                    return p
        return None

    def has_event(self, class_name, event):
        c = self.cls(class_name)
        if not c:
            return False
        for cn in [class_name] + c.get("inherits", []):
            for ev in (self.cls(cn) or {}).get("events", []):
                if (ev["name"] if isinstance(ev, dict) else ev) == event:
                    return True
        return False

    def settable(self, class_name, prop, where):
        """Prop-Validierung gegen die API Registry: existiert, scriptable, nicht read-only."""
        if not self.reg:
            return None
        p = self.prop(class_name, prop)
        if p is None:
            raise ExportError(f"{where}: {class_name}.{prop} existiert nicht (API Registry)")
        if not p.get("scriptable", True):
            raise ExportError(f"{where}: {class_name}.{prop} ist nicht per Script setzbar (NotScriptable)")
        if p.get("readOnly"):
            raise ExportError(f"{where}: {class_name}.{prop} ist read-only")
        if p.get("deprecated"):
            self.warn(f"{where}: {class_name}.{prop} ist deprecated")
        return p

    # ---------------------------------------------------------- Werte
    def asset_uri(self, asset_id):
        return f"Assets[{lstr(asset_id)}]"

    def typed(self, v, pinfo=None, mode="node"):
        """TypedValue -> Luau-Ausdruck. mode: node | style | token | plain."""
        t = v["$type"]
        a = v.get("value")
        if t == "UDim":
            return f"UDim.new({lnum(a[0])}, {lnum(a[1])})"
        if t == "UDim2":
            return f"UDim2.new({', '.join(lnum(x) for x in a)})"
        if t == "Vector2":
            return f"Vector2.new({lnum(a[0])}, {lnum(a[1])})"
        if t == "Vector3":
            return f"Vector3.new({', '.join(lnum(x) for x in a)})"
        if t == "CFrame":
            return f"CFrame.new({', '.join(lnum(x) for x in a)})"
        if t == "Rect":
            return f"Rect.new({', '.join(lnum(x) for x in a)})"
        if t == "NumberRange":
            return f"NumberRange.new({lnum(a[0])}, {lnum(a[1])})"
        if t == "Color3":
            return f"Color3.fromHex({lstr(a)})"
        if t == "Enum":
            return f"Enum.{v['enum']}.{v['value']}"
        if t == "Font":
            fam = v["family"]
            fam = self.asset_uri(fam["asset"]) if isinstance(fam, dict) else lstr(fam)
            return f"Font.new({fam}, Enum.FontWeight.{v.get('weight', 'Regular')}, Enum.FontStyle.{v.get('style', 'Normal')})"
        if t == "ColorSequence":
            kps = ", ".join(f"ColorSequenceKeypoint.new({lnum(k['time'])}, Color3.fromHex({lstr(k['color'])}))" for k in v["keypoints"])
            return f"ColorSequence.new({{ {kps} }})"
        if t == "NumberSequence":
            kps = ", ".join(f"NumberSequenceKeypoint.new({lnum(k['time'])}, {lnum(k['value'])}, {lnum(k.get('envelope', 0))})" for k in v["keypoints"])
            return f"NumberSequence.new({{ {kps} }})"
        if t == "TweenInfo":
            return (f"TweenInfo.new({lnum(v['time'])}, Enum.EasingStyle.{v.get('easingStyle', 'Quad')}, "
                    f"Enum.EasingDirection.{v.get('easingDirection', 'Out')}, {lnum(v.get('repeatCount', 0))}, "
                    f"{'true' if v.get('reverses') else 'false'}, {lnum(v.get('delayTime', 0))})")
        if t == "Content":
            uri = self.asset_uri(v["asset"]) if "asset" in v else lstr(v["uri"])
            if pinfo is not None and pinfo.get("type") == "Content":
                return f"Runtime.content({uri})"
            return uri
        if t == "LocalizedString":
            self.localized.setdefault(v["key"], v)
            if self.localized[v["key"]] != v:
                self.warn(f"LocalizedString {v['key']}: unterschiedliche Texte unter demselben Key, erster gewinnt")
            return lstr(v["source"])
        if t == "Ref":
            raise ExportError("Ref-Werte nur als direkte Property moeglich")
        raise ExportError(f"Unbekannter Werttyp {t}")

    def static(self, v, pinfo=None, mode="node"):
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (int, float)):
            return lnum(v)
        if isinstance(v, str):
            return lstr(v)
        if isinstance(v, dict):
            if "$token" in v:
                if mode in ("style", "token"):
                    return lstr("$" + v["$token"])
                raise ExportError(f"$token {v['$token']} ausserhalb von StyleRules")
            if "$type" in v:
                return self.typed(v, pinfo, mode)
            if "$state" in v:
                raise ExportError(f"$state {v['$state']} hier nicht erlaubt")
        raise ExportError(f"Wert nicht exportierbar: {json.dumps(v)[:80]}")

    def plain(self, v):
        """Beliebiges JSON (Mock-Daten, Defaults, Payloads) -> Luau-Tabelle."""
        if v is None:
            return "nil"
        if isinstance(v, list):
            return "{ " + ", ".join(self.plain(x) for x in v) + " }" if v else "{}"
        if isinstance(v, dict) and "$type" not in v and "$token" not in v and "$state" not in v:
            if not v:
                return "{}"
            return "{ " + ", ".join(f"{lkey(k)} = {self.plain(v[k])}" for k in sorted(v)) + " }"
        return self.static(v)

    def path_type(self, path, scope):
        parts = path.split(".")
        if parts[0] in scope:
            shape = scope[parts[0]][1]
            if len(parts) == 2 and shape:
                return shape.get(parts[1])
            return None
        var = self.vars.get(parts[0])
        if var is None:
            return None
        if len(parts) == 1:
            return var["type"]
        if len(parts) == 2:
            return (var.get("itemShape") or {}).get(parts[1])
        return None

    def state_path(self, path, scope, where):
        parts = path.split(".")
        if parts[0] in scope:
            base = scope[parts[0]][0]
        elif parts[0] in self.vars:
            base = self.var_local[parts[0]]
        else:
            raise ExportError(f"{where}: State-Pfad {path} unbekannt")
        return base + "".join("." + p if IDENT.match(p) else f"[{lstr(p)}]" for p in parts[1:])

    def state_deps(self, v, out):
        if isinstance(v, dict):
            if "$state" in v:
                root = v["$state"].split(".")[0]
                if root in self.vars:
                    out.add(self.var_local[root])
            for x in v.values():
                self.state_deps(x, out)
        elif isinstance(v, list):
            for x in v:
                self.state_deps(x, out)
        return out

    def node_value(self, v, pinfo, scope, where):
        if isinstance(v, dict) and "$expr" in v:  # intern: fertiger Luau-Ausdruck
            return v["$expr"]
        if isinstance(v, dict) and "$input" in v:
            if v["$input"] not in getattr(self, "input_local", {}):
                raise ExportError(f"{where}: $input '{v['$input']}' ausserhalb einer Komponente")
            expr, itype = self.input_local[v["$input"]]
            ptype = (pinfo or {}).get("type")
            if ptype == "Content":
                return f"Runtime.content({expr})"
            if ptype == "string" and itype not in ("string", None):
                return f"tostring({expr})"
            return expr
        if isinstance(v, dict) and "$state" in v:
            expr = self.state_path(v["$state"], scope, where)
            if "map" in v:
                m = v["map"]
                parts = []
                for i, case in enumerate(m["cases"]):
                    kw = "if" if i == 0 else "elseif"
                    parts.append(f"{kw} {expr} == {self.static(case['when'])} then {self.node_value(case['value'], pinfo, scope, where)}")
                default = self.node_value(m["default"], pinfo, scope, where) if "default" in m else "nil"
                return "(" + " ".join(parts) + f" else {default})"
            if "format" in v:
                return f"Runtime.format({lstr(v['format'])}, {expr})"
            ptype = (pinfo or {}).get("type")
            if ptype == "string" and self.path_type(v["$state"], scope) != "string":
                return f"tostring({expr})"
            if ptype == "Content":
                return f"Runtime.content({expr})"
            return expr
        return self.static(v, pinfo, "node")

    # ---------------------------------------------------------- Kopf
    def header(self, file, purpose):
        meta = self.doc["meta"]
        lines = [
            f"-- {self.module}/{file}: {purpose}",
            f"-- Erzeugt von swissui-studio React-Luau-Export {EXPORTER_VERSION} (jsdotlua/react 17).",
            f"-- Quelle: Roblox UI Document {lstr(meta['name'])}, Roblox API {meta.get('apiVersion', 'unbekannt')}. Hash des Dokuments: Manifest.luau.",
            "-- Nicht von Hand aendern: das Dokument bearbeiten und neu exportieren.",
        ]
        return "\n".join(lines) + "\n"

    # ---------------------------------------------------------- Styles.luau
    def gen_styles(self):
        c = Code()
        c.line("local Runtime = require(script.Parent.Runtime)")
        c.line("local Assets = require(script.Parent.Assets)")
        if self.design:
            c.line("local Design = require(script.Parent.Parent._Design)")
        c.line()
        c.line("local Styles = {}")
        c.line()
        c.line("export type Handle = {")
        c.indent()
        c.line("folder: Folder,")
        c.line("sheets: { [string]: StyleSheet },")
        c.line("setTheme: (themeId: string) -> (),")
        c.line("getTheme: () -> string?,")
        c.line("selectorErrors: () -> { string },")
        c.line("destroy: () -> (),")
        c.dedent()
        c.line("}")
        c.line()
        themes = self.doc.get("themes")
        if self.design and self.design.get("themes"):
            c.line("Styles.themes = Design.themes")
            c.line("Styles.defaultTheme = Design.defaultTheme")
        elif themes:
            c.line("Styles.themes = { " + ", ".join(lstr(t) for t in themes["available"]) + " }")
            c.line(f"Styles.defaultTheme = {lstr(themes['default'])}")
        else:
            c.line("Styles.themes = {}")
            c.line("Styles.defaultTheme = nil :: string?")
        c.line()
        c.line("function Styles.build(parent: Instance): Handle")
        c.indent()
        c.line("local folder = Instance.new(\"Folder\")")
        c.line(f"folder.Name = {lstr(self.doc['meta']['name'] + '_Styles')}")
        c.line("local sheets: { [string]: StyleSheet } = {}")
        c.line("local activeDerives: { StyleDerive } = {}")
        if self.design:
            c.line("-- Gemeinsame StyleSheets der Design-Datei: einmal gebaut im Modul _Design")
            c.line("local design = Design.build(parent)")
            for sid in self.design["sheets"]:
                c.line(f"sheets[{lstr(sid)}] = design.sheets[{lstr(sid)}]")
            c.line("local activeTheme: string? = Design.getTheme()")
        else:
            c.line("local activeTheme: string? = Styles.defaultTheme")
        self.gen_sheet_blocks(c, [x for x in self.doc.get("stylesheets", []) if x["id"] not in self.imported])
        themes = self.doc.get("themes")
        derive_lines = self.derive_lines([x for x in self.doc.get("stylesheets", []) if x["id"] not in self.imported], themes)
        if derive_lines:
            c.line()
            c.line("-- StyleDerive (Reihenfolge wie im Dokument)")
            for ln in derive_lines:
                c.line(ln)
        c.line()
        c.line("folder.Parent = parent")
        self.gen_styles_handle(c)
        c.line()
        c.line("return Styles")
        # Assets nur importieren, wenn benutzt (sonst Lint-Warnung)
        text = c.text()
        if "Assets[" not in text.split("\n", 2)[2]:
            text = text.replace("local Assets = require(script.Parent.Assets)\n", "", 1)
        return self.header("Styles.luau", "StyleSheets, Tokens und StyleRules als native Instances.") + "\n" + text

    def gen_sheet_blocks(self, c, sheet_list):
        for s in sheet_list:
            c.line()
            c.line(f"-- {s['name']} ({s['role']})")
            c.line("do")
            c.indent()
            c.line("local sheet = Instance.new(\"StyleSheet\")")
            c.line(f"sheet.Name = {lstr(s['name'])}")
            for k in sorted(s.get("tokens", {})):
                c.line(f"sheet:SetAttribute({lstr(k)}, {self.static(s['tokens'][k], None, 'token')})")
            for i, r in enumerate(s.get("rules", []), 1):
                self.gen_rule(c, r, "sheet", f"{s['id']}.rules[{i}]")
            c.line("sheet.Parent = folder")
            c.line(f"sheets[{lstr(s['id'])}] = sheet")
            c.dedent()
            c.line("end")
    def derive_lines(self, sheet_list, themes):
        out = []
        shared_theme = bool(self.design and self.design.get("themes"))
        for s in sheet_list:
            for i, d in enumerate(s.get("derives", []), 1):
                prio = lnum(d["priority"]) if "priority" in d else "nil"
                if d.get("activeTheme"):
                    if not themes:
                        raise ExportError(f"StyleSheet {s['id']}: activeTheme ohne themes")
                    target = "sheets[activeTheme :: string]" if shared_theme else f"sheets[{lstr(themes['default'])}]"
                    out.append(f"table.insert(activeDerives, Runtime.derive(sheets[{lstr(s['id'])}], \"ActiveTheme\", {target}, {prio}))")
                else:
                    out.append(f"Runtime.derive(sheets[{lstr(s['id'])}], \"Derive{i}\", sheets[{lstr(d['stylesheet'])}], {prio})")
        return out

    def gen_styles_handle(self, c):
        shared_theme = bool(self.design and self.design.get("themes"))
        if shared_theme:
            c.line("-- Theme gilt fuer alle UIs des Spiels: Design.setTheme schaltet jede eingehaengte UI um")
            c.line("local disconnect = Design.onTheme(function(themeId: string)")
            c.indent()
            c.line("activeTheme = themeId")
            c.line("for _, derive in activeDerives do")
            c.indent()
            c.line("derive.StyleSheet = sheets[themeId]")
            c.dedent()
            c.line("end")
            c.dedent()
            c.line("end)")
        c.line()
        c.line("local handle = {} :: Handle")
        c.line("handle.folder = folder")
        c.line("handle.sheets = sheets")
        c.line("function handle.setTheme(themeId: string)")
        c.indent()
        if shared_theme:
            c.line("Design.setTheme(themeId)")
        else:
            c.line("assert(table.find(Styles.themes, themeId), \"Unbekanntes Theme: \" .. themeId)")
            c.line("activeTheme = themeId")
            c.line("for _, derive in activeDerives do")
            c.indent()
            c.line("derive.StyleSheet = sheets[themeId]")
            c.dedent()
            c.line("end")
        c.dedent()
        c.line("end")
        c.line("function handle.getTheme(): string?")
        c.indent()
        c.line("return activeTheme")
        c.dedent()
        c.line("end")
        c.line("function handle.selectorErrors(): { string }")
        c.indent()
        c.line("return Runtime.selectorErrors(folder)")
        c.dedent()
        c.line("end")
        c.line("function handle.destroy()")
        c.indent()
        if shared_theme:
            c.line("disconnect()")
        c.line("folder:Destroy()")
        c.dedent()
        c.line("end")
        c.line("return handle")
        c.dedent()
        c.line("end")

    def gen_rule(self, c, r, parent, where):
        has_kids = bool(r.get("rules"))
        if has_kids:
            c.line("do")
            c.indent()
        var = "rule" + str(c.level - 1)
        props = r.get("properties", {})
        body = "{}" if not props else None
        prio = lnum(r.get("priority", 0))
        trans = r.get("transitions")
        default_t = r.get("defaultTransition")
        prefix = f"local {var} = " if has_kids else ""
        args_tail = ""
        if trans or default_t:
            tt = "nil"
            if trans:
                tt = "{ " + ", ".join(f"{lkey(k)} = {self.static(trans[k], None, 'style')}" for k in sorted(trans)) + " }"
            dt = self.static(default_t, None, "style") if default_t else None
            args_tail = f", {tt}" + (f", {dt}" if dt else "")
        head = f"{prefix}Runtime.rule({parent}, {lstr(r['id'])}, {lstr(r['selector'])}, {prio}, "
        if body == "{}":
            c.line(f"{head}{{}}{args_tail})")
        else:
            c.line(head + "{")
            c.indent()
            for k in sorted(props):
                c.line(f"{lkey(k)} = {self.static(props[k], None, 'style')},")
            c.dedent()
            c.line(f"}}{args_tail})")
        if has_kids:
            for i, child in enumerate(r["rules"], 1):
                self.gen_rule(c, child, var, f"{where}.rules[{i}]")
            c.dedent()
            c.line("end")

    # ---------------------------------------------------------- App.luau
    def gen_app(self):
        text = self._gen_app()
        if self.uses_components:
            text = text.replace("local Styles = require(script.Parent.Styles)\n",
                                "local Styles = require(script.Parent.Styles)\nlocal Design = require(script.Parent.Parent._Design)\n", 1)
        return text

    def _gen_app(self):
        c = Code()
        c.line(f"local Packages = {self.packages}")
        c.line("local React = require(Packages.React)")
        services = sorted(self.doc.get("services", {}))
        for svc in services:
            c.line(f"local {svc} = game:GetService({lstr(svc)})")
        c.line()
        c.line("local Runtime = require(script.Parent.Runtime)")
        c.line("local Assets = require(script.Parent.Assets)")
        c.line("local Styles = require(script.Parent.Styles)")
        c.line()
        c.line("local e = React.createElement")
        c.line()
        self.gen_types(c)
        self.gen_static_tables(c)
        # Render-Teil zuerst erzeugen, damit Init-Funktionen bekannt sind
        body = Code()
        body.level = 1
        if self.fx:
            c.line("local mountStudioFx = require(script.Parent.StudioFx)")
            c.line("local studioFxSettings = require(script.Parent.StudioFxData)")
        self.gen_app_body(body)
        if self.has_motion:
            c.line("local runCanvasMotion = require(script.Parent.CanvasMotion)")
        for name in sorted(self.init_fns):
            c.lines.extend(self.init_fns[name])
            c.line()
        c.line("local function App(props: Props)")
        c.lines.extend(body.lines)
        c.line("end")
        c.line()
        c.line("return App")
        text = c.text()
        used = text.split("local e = React.createElement", 1)[1]
        for mod in ("Assets", "Runtime"):
            if f"{mod}." not in used and f"{mod}[" not in used:
                text = text.replace(f"local {mod} = require(script.Parent.{mod})\n", "", 1)
        return self.header("App.luau", "React-Komponente mit Instance Tree, State, Actions und Animationen.") + "\n" + text

    def luau_type(self, t, _hint=None):
        return {"boolean": "boolean", "number": "number", "string": "string", "Content": "string", "Color3": "Color3"}.get(t, "any")

    def gen_types(self, c):
        self.item_types = {}
        for name in sorted(self.vars):
            var = self.vars[name]
            if var["type"] in ("list", "record") and var.get("itemShape"):
                if var["type"] == "list":
                    tname = pascal(name[:-1]) if name.endswith("s") and len(name) > 1 else pascal(name) + "Item"
                else:
                    tname = pascal(name)
                fields = ", ".join(f"{lkey(k)}: {self.luau_type(t, k)}" for k, t in sorted(var["itemShape"].items()))
                c.line(f"export type {tname} = {{ {fields} }}")
                self.item_types[name] = tname
        if self.item_types:
            c.line()
        # Nutzdaten je Signal (Issue #11): typisiert, wenn das Dokument signals deklariert
        declared = self.doc.get("signals")
        self.payload_types = {}
        for sig in self.signals():
            fields = (declared or {}).get(sig, {}).get("fields") if declared is not None else None
            tname = pascal(sig) + "Payload"
            if fields is None:
                c.line(f"export type {tname} = {{ [string]: any }}")
            elif fields:
                c.line(f"export type {tname} = {{ " + ", ".join(f"{lkey(k)}: {self.luau_type(t)}" for k, t in sorted(fields.items())) + " }")
            else:
                c.line(f"export type {tname} = {{}}")
            self.payload_types[sig] = tname
        if self.payload_types:
            c.line()
        ext = [n for n in sorted(self.vars) if self.vars[n].get("source", "local") == "external"]
        c.line("-- Vertrag nach aussen: was das Spiel uebergibt (Variablen) und was die UI meldet (on<Signal>).")
        c.line("export type ExternalProps = {")
        c.indent()
        for name in ext:
            opt = "" if self.vars[name].get("required") else "?"
            c.line(f"{lkey(name)}: {self.var_type(name)}{opt},")
        for sig in self.signals():
            c.line(f"{lkey('on' + sig)}: ((payload: {self.payload_types[sig]}) -> ())?,")
        c.dedent()
        c.line("}")
        c.line()
        c.line("-- Fuer handle.patch: nur die genannten Werte aendern sich.")
        c.line("export type ExternalPatch = {")
        c.indent()
        for name in ext:
            c.line(f"{lkey(name)}: {self.var_type(name)}?,")
        for sig in self.signals():
            c.line(f"{lkey('on' + sig)}: ((payload: {self.payload_types[sig]}) -> ())?,")
        c.dedent()
        c.line("}")
        c.line()
        c.line("export type Props = ExternalProps & {")
        c.indent()
        c.line("styles: Styles.Handle,")
        c.line("localization: LocalizationTable?,")
        c.dedent()
        c.line("}")
        c.line()

    def var_type(self, name):
        var = self.vars[name]
        t = var["type"]
        if t == "list":
            return "{ " + self.item_types.get(name, "any") + " }"
        if t == "record":
            return self.item_types.get(name, "{ [string]: any }")
        return self.luau_type(t, name)

    def signals(self):
        return sorted({a["signal"] for a in self.doc.get("actions", []) if a["kind"] == "fireSignal"})

    def var_default(self, name):
        var = self.vars[name]
        if "default" in var:
            return self.plain(var["default"])
        return {"boolean": "false", "number": "0", "string": '""', "list": "{}", "record": "{}"}[var["type"]]

    def gen_static_tables(self, c):
        anims = self.doc.get("animations", [])
        if not anims:
            return
        c.line("-- Animationen: Tweens setzen Properties direkt, deshalb nur auf Properties ohne StyleRule (Regel V8).")
        c.line("local ANIMATIONS: { [string]: Runtime.Animation } = {")
        c.indent()
        for a in sorted(anims, key=lambda a: a["id"]):
            target = self.nodes.get(a["target"])
            if target is None:
                raise ExportError(f"Animation {a['id']}: Ziel {a['target']} fehlt")
            cls = target["className"]
            c.line(f"[{lstr(a['id'])}] = {{")
            c.indent()
            c.line(f"target = {lstr(a['target'])},")
            c.line(f"tween = {self.static(a['tween'])},")
            for part in ("from", "to"):
                if part in a:
                    vals = a[part]
                    items = []
                    for k in sorted(vals):
                        p = self.settable(cls, k, f"animations.{a['id']}.{part}")
                        if isinstance(vals[k], dict) and "$state" in vals[k]:
                            raise ExportError(f"Animation {a['id']}: $state in {part} nicht unterstuetzt")
                        items.append(f"{lkey(k)} = {self.static(vals[k], p)}")
                    c.line(f"{part} = {{ {', '.join(items)} }},")
            c.line(f"reducedMotion = {lstr(a.get('reducedMotion', 'instant'))},")
            if "then" in a:
                c.line(f"andThen = {lstr(a['then'])},")
            c.dedent()
            c.line("},")
        c.dedent()
        c.line("}")
        c.line()

    def gen_app_body(self, c):
        self.ref_inits = []
        tree = Code()
        tree.level = c.level
        tree.line("return e(React.Fragment, nil, {")
        tree.indent()
        keys = self.child_keys(self.screens)
        for s in self.screens:
            self.gen_element(tree, s, {}, keys[s["id"]], trailing=",")
        tree.dedent()
        tree.line("})")
        ext = [n for n in sorted(self.vars) if self.vars[n].get("source", "local") == "external"]
        loc = [n for n in sorted(self.vars) if self.vars[n].get("source", "local") != "external"]
        if loc:
            c.line("-- Lokaler State")
            for n in loc:
                c.line(f"local {self.var_local[n]}, {self.var_setter[n]} = React.useState({self.var_default(n)})")
        if ext:
            c.line("-- Externer State (vom Spiel uebergeben, sonst Default)")
            for n in ext:
                c.line(f"local {self.var_local[n]}: {self.var_type(n)} = if props.{n} ~= nil then props.{n} else {self.var_default(n)}")
        if self.ref_nodes:
            c.line()
            c.line("-- Referenzen auf Instances (Animationsziele, Ref-Werte)")
            for nid in sorted(self.ref_nodes):
                c.line(f"local {self.ref_local[nid]} = React.useRef(nil :: Instance?)")
        anims = self.doc.get("animations", [])
        if anims:
            c.line()
            c.line("local targets: { [string]: { current: Instance? } } = {")
            c.indent()
            for nid in sorted({a["target"] for a in anims}):
                c.line(f"[{lstr(nid)}] = {self.ref_local[nid]},")
            c.dedent()
            c.line("}")
            c.line()
            c.line("-- Spielt eine Animation; wait = true wartet auf das Ende (fuer Action-Ketten).")
            c.line("local function playAnimation(id: string, wait: boolean?)")
            c.indent()
            c.line("local animation = ANIMATIONS[id]")
            c.line("local tween = Runtime.animate(targets[animation.target].current, animation)")
            c.line("local andThen = animation.andThen")
            c.line("if andThen then")
            c.indent()
            c.line("if tween then")
            c.indent()
            c.line("tween.Completed:Once(function()")
            c.indent()
            c.line("playAnimation(andThen)")
            c.dedent()
            c.line("end)")
            c.dedent()
            c.line("else")
            c.indent()
            c.line("playAnimation(andThen)")
            c.dedent()
            c.line("end")
            c.dedent()
            c.line("end")
            c.line("if wait and tween then")
            c.indent()
            c.line("tween.Completed:Wait()")
            c.dedent()
            c.line("end")
            c.dedent()
            c.line("end")
            mount = sorted(a["id"] for a in anims if a.get("trigger", "manual") == "mount")
            unmount = sorted(a["id"] for a in anims if a.get("trigger", "manual") == "unmount")
            if mount or unmount:
                c.line()
                c.line("-- Animationen beim Ein- und Aushaengen")
                c.line("React.useLayoutEffect(function()")
                c.indent()
                for a in mount:
                    c.line(f"playAnimation({lstr(a)})")
                if unmount:
                    c.line("return function()")
                    c.indent()
                    for a in unmount:
                        c.line(f"playAnimation({lstr(a)})")
                    c.dedent()
                    c.line("end")
                else:
                    c.line("return nil")
                c.dedent()
                c.line("end, {})")
        # Ref-Werte (z. B. NextSelectionDown) nach dem Einhaengen setzen
        ref_props = []
        for nid in sorted(self.nodes):
            n = self.nodes[nid]
            for k in sorted(n.get("properties") or {}):
                v = n["properties"][k]
                if isinstance(v, dict) and v.get("$type") == "Ref":
                    self.settable(n["className"], k, f"{nid}.{k}")
                    ref_props.append((nid, k, v["node"]))
        if ref_props:
            c.line()
            c.line("-- Instance-Referenzen (Ref-Werte)")
            c.line("React.useLayoutEffect(function()")
            c.indent()
            for nid, k, target in ref_props:
                a, b = self.ref_local[nid], self.ref_local[target]
                c.line(f"if {a}.current and {b}.current then")
                c.indent()
                c.line(f"({a}.current :: any).{k} = {b}.current")
                c.dedent()
                c.line("end")
            c.line("return nil")
            c.dedent()
            c.line("end, {})")
        for svc in sorted(self.doc.get("services", {})):
            for prop in sorted(self.doc["services"][svc]):
                v = self.doc["services"][svc][prop]
                p = self.settable(svc, prop, f"services.{svc}.{prop}")
                deps = sorted(self.state_deps(v, set()))
                c.line()
                c.line(f"-- {svc}.{prop} folgt dem State, beim Aushaengen wird der alte Wert wiederhergestellt")
                c.line("React.useEffect(function()")
                c.indent()
                c.line(f"local changed, previous = Runtime.setService({svc}, {lstr(prop)}, {self.node_value(v, p, {}, f'services.{svc}.{prop}')})")
                c.line("return function()")
                c.indent()
                c.line("if changed then")
                c.indent()
                c.line(f"Runtime.setService({svc}, {lstr(prop)}, previous)")
                c.dedent()
                c.line("end")
                c.dedent()
                c.line("end")
                c.dedent()
                c.line("end, { " + ", ".join(deps) + " })" if deps else "end, {})")
        if self.ref_inits:
            c.line()
            c.line("-- Bedingungen und Attribute fuer Instances mit Objekt-Referenz")
            c.line("React.useLayoutEffect(function()")
            c.indent()
            for ref, body in self.ref_inits:
                c.line(f"local instance = {ref}.current")
                c.line("if instance then")
                c.indent()
                for ln in body:
                    c.line(ln)
                c.dedent()
                c.line("end")
            c.line("return nil")
            c.dedent()
            c.line("end, {})")
        c.line()
        if self.fx:
            for key in sorted(self.screen_ids):
                c.line("React.useEffect(function()")
                c.indent()
                c.line(f"local screen = {self.ref_local[key]}.current")
                c.line("if screen and game:GetService(\"RunService\"):IsClient() then return mountStudioFx(screen, studioFxSettings) end")
                c.line("return nil")
                c.dedent()
                c.line("end, {})")
        c.lines.extend(tree.lines)

    def child_keys(self, children):
        """Stabile React-Keys = Instance-Namen. Doppelte Namen bekommen _<id>, Name wird dann explizit gesetzt."""
        counts = {}
        for ch in children:
            counts[ch["name"]] = counts.get(ch["name"], 0) + 1
        out = {}
        for ch in children:
            if counts[ch["name"]] > 1 or ch["name"] == "StyleLink":
                out[ch["id"]] = (f"{ch['name']}_{ch['id']}", True)
            else:
                out[ch["id"]] = (ch["name"], False)
        return out

    def actions_code(self, c, ids, scope, where):
        """Erzeugt die Anweisungen einer Action-Kette."""
        for i, aid in enumerate(ids):
            a = self.actions.get(aid)
            if a is None:
                raise ExportError(f"{where}: Action {aid} fehlt")
            last = i == len(ids) - 1
            k = a["kind"]
            if k == "setState":
                var = a["variable"]
                val = a["value"]
                expr = self.node_value(val, None, scope, where) if isinstance(val, dict) and "$state" in val else self.plain(val)
                if var in self.var_setter:
                    c.line(f"{self.var_setter[var]}({expr})")
                else:
                    raise ExportError(f"Action {aid}: setState auf externe Variable {var} (nur das Spiel setzt sie)")
            elif k == "toggleState":
                var = a["variable"]
                if var not in self.var_setter:
                    raise ExportError(f"Action {aid}: toggleState auf externe Variable {var}")
                c.line(f"{self.var_setter[var]}(function(value: boolean)")
                c.indent()
                c.line("return not value")
                c.dedent()
                c.line("end)")
            elif k == "playAnimation":
                c.line(f"playAnimation({lstr(a['animation'])}{'' if last else ', true'})")
            elif k == "setTheme":
                c.line(f"props.styles.setTheme({lstr(a['theme'])})")
            elif k == "fireSignal":
                payload = a.get("payload") or {}
                items = []
                for key in sorted(payload):
                    pv = payload[key]
                    expr = self.node_value(pv, None, scope, where) if isinstance(pv, dict) and "$state" in pv else self.plain(pv)
                    items.append(f"{lkey(key)} = {expr}")
                cb = "on" + a["signal"]
                c.line(f"if props.{cb} then")
                c.indent()
                c.line(f"props.{cb}({{ {', '.join(items)} }})" if items else f"props.{cb}({{}})")
                c.dedent()
                c.line("end")
            elif k == "custom":
                c.line(f"do -- custom: {aid}")
                c.indent()
                for ln in a["luau"].splitlines():
                    c.line(ln.rstrip())
                c.dedent()
                c.line("end")
            else:
                raise ExportError(f"Action {aid}: Art {k} unbekannt")

    def needs_spawn(self, ids):
        return any(self.actions[a]["kind"] in ("playAnimation", "custom") for a in ids[:-1])

    def init_fn(self, node, suffix):
        """Statische Init-Funktion fuer StyleQuery-Bedingungen und Attribute (callback ref)."""
        lines_body = []
        if node["className"] == "StyleQuery":
            conds = node["conditions"]
            items = ", ".join(f"{lkey(k)} = {self.static(conds[k])}" for k in sorted(conds))
            lines_body.append(f"(instance :: any):SetConditions({{ {items} }})")
        for k in sorted(node.get("attributes") or {}):
            v = node["attributes"][k]
            if isinstance(v, dict) and "$state" in v:
                raise ExportError(f"{node['id']}: $state in Attributen nicht unterstuetzt")
            lines_body.append(f"instance:SetAttribute({lstr(k)}, {self.static(v)})")
        if self.debug_ids or node["id"] in self.fx:
            rid = lstr(node["id"]) if suffix is None else f"{lstr(node['id'])} .. {suffix}"
            lines_body.append(f"instance:SetAttribute(\"rui_id\", {rid})")
        return lines_body

    INPUT_PINFO = {"string": {"type": "string"}, "number": {"type": "float"}, "boolean": {"type": "bool"},
                   "Content": {"type": "Content"}, "Color3": {"type": "Color3"}}

    def gen_component_call(self, c, node, scope, key, explicit_name, trailing, item, lead):
        """Knoten mit component -> Aufruf der React-Komponente aus _Design (Issue #13, Stufe 2)."""
        use = node["component"]
        comp = (self.components or {}).get(use["name"])
        where = node["id"]
        if comp is None:
            raise ExportError(f"{where}: Komponente {use['name']} unbekannt")
        self.uses_components = True
        c.line(f"{lead}e(Design.Components.{use['name']}, {{")
        c.indent()
        c.line(f"key = {key},")
        c.line(f"name = {lstr(node['name'])},")
        if use.get("variant"):
            c.line(f"variant = {lstr(use['variant'])},")
        inputs = comp.get("inputs", {})
        for k in sorted(use.get("props") or {}):
            v = use["props"][k]
            t = inputs[k]["type"]
            if t == "event":
                c.line(f"{k} = function()")
                c.indent()
                spawn = self.needs_spawn(v)
                if spawn:
                    c.line("task.spawn(function()")
                    c.indent()
                self.actions_code(c, v, scope, f"{where}.component.props.{k}")
                if spawn:
                    c.dedent()
                    c.line("end)")
                c.dedent()
                c.line("end,")
            else:
                c.line(f"{k} = {self.node_value(v, self.INPUT_PINFO.get(t), scope, f'{where}.component.props.{k}')},")
        direct = dict(node.get("properties") or {})
        cls = node["className"]
        root_props = []
        for k in sorted(direct):
            p = self.settable(cls, k, f"{where}.{k}")
            root_props.append(f"{lkey(k)} = {self.node_value(direct[k], p, scope, f'{where}.{k}')}")
        if item is not None and "LayoutOrder" not in direct and self.prop(cls, "LayoutOrder"):
            root_props.append(f"LayoutOrder = {item[1]}")
        if root_props:
            c.line("rootProps = { " + ", ".join(root_props) + " },")
        if node.get("tags"):
            parts = [lstr(t) if isinstance(t, str) else self.node_value(t, None, scope, f"{where}.tags") for t in node["tags"]]
            c.line("tags = { " + ", ".join(parts) + " },")
        c.dedent()
        c.line(f"}}){trailing}")

    def gen_element(self, c, node, scope, keyinfo, trailing=","):
        key, explicit_name = keyinfo
        self.gen_host(c, node, scope, lstr(key), explicit_name, trailing)

    def gen_repeat(self, c, node, scope, lead):
        r = node["repeat"]
        if r["$state"] not in self.vars:
            raise ExportError(f"{node['id']}: repeat auf unbekannte Variable {r['$state']}")
        item_var = self.alloc(r["as"])
        idx_var = self.alloc("index")
        inner = dict(scope)
        inner[r["as"]] = (item_var, self.vars[r["$state"]].get("itemShape"))
        if r.get("key"):
            keyexpr = f"{item_var}.{r['key']}" if IDENT.match(r["key"]) else f"{item_var}[{lstr(r['key'])}]"
        else:
            keyexpr = idx_var
        part = f'"[" .. tostring({keyexpr}) .. "]"'
        inner["$suffix"] = f"{scope['$suffix']} .. {part}" if "$suffix" in scope else part
        c.line(f"{lead}Runtime.list({self.var_local[r['$state']]}, function({item_var}: {self.item_types.get(r['$state'], 'any')}, {idx_var}: number)")
        c.indent()
        key_expr = f"{lstr(node['name'] + '_')} .. tostring({keyexpr})"
        self.gen_host(c, node, inner, key_expr, True, "", item=(keyexpr, idx_var), lead="return ")
        c.dedent()

    def gen_host(self, c, node, scope, key, explicit_name, trailing, item=None, lead=""):
        """key: Luau-Ausdruck fuer den React-Key (wird zum Instance-Namen, ausser Name ist explizit).
        Kinder werden als Liste in Dokument-Reihenfolge erzeugt (Issue #7): Geschwister mit gleichem
        ZIndex stapelt Roblox nach ihrer Reihenfolge im Baum, eine Tabelle mit Namen als Schluessel
        haette in Luau keine feste Reihenfolge."""
        if "component" in node:
            return self.gen_component_call(c, node, scope, key, explicit_name, trailing, item, lead)
        cls = node["className"]
        where = node["id"]
        if self.reg and not self.cls(cls):
            raise ExportError(f"{where}: Klasse {cls} fehlt in der API Registry")
        if self.reg and not self.cls(cls).get("creatable", True):
            raise ExportError(f"{where}: Klasse {cls} ist nicht erstellbar")
        props = []
        if explicit_name:
            props.append(("Name", lstr(node["name"])))
        direct = node.get("properties") or {}
        for k in sorted(direct):
            v = direct[k]
            if isinstance(v, dict) and v.get("$type") == "Ref":
                continue
            p = self.settable(cls, k, f"{where}.{k}")
            props.append((k, self.node_value(v, p, scope, f"{where}.{k}")))
        if (node["id"] in self.screen_ids and self.uses_localization and "RootLocalizationTable" not in direct
                and self.prop(cls, "RootLocalizationTable")):
            props.append(("RootLocalizationTable", "props.localization"))
        if item is not None and "LayoutOrder" not in direct and self.prop(cls, "LayoutOrder"):
            # Reihenfolge wiederholter Elemente festlegen (React erzeugt Kinder in Tabellenreihenfolge)
            props.append(("LayoutOrder", item[1]))
        props.sort(key=lambda kv: kv[0])
        special = []
        if node.get("tags"):
            tags = node["tags"]
            if all(isinstance(t, str) for t in tags):
                special.append(("[React.Tag]", lstr(" ".join(tags))))
            else:
                # Tag-Bindungen ({"$state": ...}): String oder Liste aus dem State, zur Laufzeit zusammengesetzt
                parts = [lstr(t) if isinstance(t, str) else self.node_value(t, None, scope, f"{node['id']}.tags") for t in tags]
                special.append(("[React.Tag]", "Runtime.tags({ " + ", ".join(parts) + " })"))
        events = {}
        for ev, ids in (node.get("events") or {}).items():
            events[ev] = (list(ids), [])
        for ev, anim_ids in self.event_anims.get(node["id"], {}).items():
            events.setdefault(ev, ([], []))[1].extend(anim_ids)
        for ev in events:
            if self.reg and not self.has_event(cls, ev):
                raise ExportError(f"{where}: Event {cls}.{ev} existiert nicht (API Registry)")
        suffix = scope.get("$suffix")
        init_body = self.init_fn(node, suffix)
        ref_expr = None
        if node["id"] in self.ref_nodes:
            ref_expr = self.ref_local[node["id"]]
            if init_body:
                self.ref_inits.append((ref_expr, init_body))
        elif suffix is None and init_body:
            fname = "init" + pascal(node["id"])
            fn = [f"local function {fname}(instance: Instance?)", "\tif instance then"]
            fn += ["\t\t" + ln for ln in init_body]
            fn += ["\tend", "end"]
            self.init_fns[fname] = fn
            ref_expr = fname
        elif init_body:
            ref_expr = ("inline", init_body)
        children = node.get("children", [])
        link = node.get("styleLink")
        props.insert(0, ("key", key))
        has_children = bool(children) or bool(link)
        c.line(f"{lead}e({lstr(cls)}, {{")
        c.indent()
        for k, v in props:
            c.line(f"{lkey(k)} = {v},")
        for k, v in special:
            c.line(f"{k} = {v},")
        for ev in sorted(events):
            ids, anim_ids = events[ev]
            callbacks = [x["$input"] for x in ids if isinstance(x, dict) and "$input" in x]
            ids = [x for x in ids if isinstance(x, str)]
            entry = self.motion.get(node["id"]) if isinstance(self.motion, dict) else None
            spec = entry.get(ev) if isinstance(entry, dict) else None
            effect = spec.get("kind") if isinstance(spec, dict) else None
            duration = spec.get("duration", 0) if effect else 0
            enabled = (effect in ("fade","scale","slideRight","slideLeft","slideUp","slideDown")
                       and type(duration) in (int,float) and 0 < duration <= 10000)
            c.line(f"[React.Event.{ev}] = function({'motionSource' if enabled else ''})")
            c.indent()
            if enabled:
                self.has_motion = True
                curve = spec.get("easing","ease-out")
                c.line(f"runCanvasMotion(motionSource, {lstr(effect)}, {duration}, {lstr(str(curve))})")
            elif effect and effect != "none" and duration:
                self.warn(f"{where}.{ev}: Übergang im React-Export nicht unterstützt.")
            for cb in callbacks:
                expr = self.input_local[cb][0]
                c.line(f"if {expr} then")
                c.indent()
                c.line(f"{expr}()")
                c.dedent()
                c.line("end")
            spawn = bool(ids) and self.needs_spawn(ids)
            if spawn:
                c.line("task.spawn(function()")
                c.indent()
            self.actions_code(c, ids, scope, f"{where}.events.{ev}")
            for aid in anim_ids:
                c.line(f"playAnimation({lstr(aid)})")
            if spawn:
                c.dedent()
                c.line("end)")
            c.dedent()
            c.line("end,")
        if isinstance(ref_expr, tuple):
            c.line("ref = function(instance: Instance?)")
            c.indent()
            c.line("if instance then")
            c.indent()
            for ln in ref_expr[1]:
                c.line(ln)
            c.dedent()
            c.line("end")
            c.dedent()
            c.line("end,")
        elif ref_expr:
            c.line(f"ref = {ref_expr},")
        c.dedent()
        if not has_children:
            c.line(f"}}){trailing}")
            return
        keys = self.child_keys([ch for ch in children if "repeat" not in ch])
        link_line = f"e(\"StyleLink\", {{ key = \"StyleLink\", StyleSheet = props.styles.sheets[{lstr(link)}] }})," if link else None
        if not any("repeat" in ch for ch in children):
            c.line("}, {")
            c.indent()
            if link_line:
                c.line(link_line)
            for ch in children:
                self.gen_element(c, ch, scope, keys[ch["id"]])
            c.dedent()
            c.line(f"}}){trailing}")
            return
        # Feste und wiederholte Kinder in Dokument-Reihenfolge als Abschnitte aneinanderhaengen
        segments = []
        if link_line:
            segments.append(["fixed", []])
        for ch in children:
            if "repeat" in ch:
                segments.append(["repeat", ch])
            elif segments and segments[-1][0] == "fixed":
                segments[-1][1].append(ch)
            else:
                segments.append(["fixed", [ch]])
        c.line("}, Runtime.children(")
        c.indent()
        for i, (kind, part) in enumerate(segments):
            sep = "," if i < len(segments) - 1 else ""
            if kind == "fixed":
                c.line("{")
                c.indent()
                if link_line and i == 0:
                    c.line(link_line)
                for ch in part:
                    self.gen_element(c, ch, scope, keys[ch["id"]])
                c.dedent()
                c.line("}" + sep)
            else:
                self.gen_repeat(c, part, scope, "")
                c.line("end)" + sep)
        c.dedent()
        c.line(f")){trailing}")

    # ---------------------------------------------------------- weitere Module
    def gen_assets(self):
        c = Code()
        c.line("-- Asset-ID -> URI. Ohne URI = noch nicht hochgeladen ('rui assets upload', dann neu exportieren).")
        c.line("-- Fehlende Bilder zeigen in Studio einen sichtbaren Platzhalter, im Spiel bleiben sie leer (Warnung W14).")
        missing_img = [aid for aid in sorted(self.assets)
                       if not (self.asset_map.get(aid) or self.assets[aid]["source"].get("uri"))
                       and self.assets[aid]["kind"] in ("image", "spritesheet", "animatedImage")]
        if missing_img:
            c.line("local RunService = game:GetService(\"RunService\")")
            c.line("local MISSING = if RunService:IsStudio() then \"rbxasset://textures/ui/GuiImagePlaceholder.png\" else \"\"")
            c.line()
        c.line("local Assets: { [string]: string } = {")
        c.indent()
        for aid in sorted(self.assets):
            a = self.assets[aid]
            uri = self.asset_map.get(aid) or a["source"].get("uri", "")
            note = a["source"].get("file", "")
            if not uri:
                self.warn(f"W14 Asset {aid} hat keine URI ({note or 'ohne Datei'}): im Spiel leer, in Studio Platzhalter. "
                          "Hochladen mit 'rui assets upload'")
            if uri:
                c.line(f"[{lstr(aid)}] = {lstr(uri)},")
            elif aid in missing_img:
                c.line(f"[{lstr(aid)}] = MISSING,{' -- ' + note if note else ''}")
            else:
                c.line(f"[{lstr(aid)}] = \"\",{' -- ' + note if note else ''}")
        c.dedent()
        c.line("}")
        c.line()
        c.line("return Assets")
        return self.header("Assets.luau", "Asset-URIs.") + "\n" + c.text()

    def gen_mock(self):
        c = Code()
        c.line("-- Beispieldaten fuer externe State-Variablen (Preview, Studio-Test). Nicht im Spiel verwenden.")
        c.line("return {")
        c.indent()
        for name in sorted(self.vars):
            var = self.vars[name]
            if var.get("source", "local") == "external" and "mock" in var:
                c.line(f"{lkey(name)} = {self.plain(var['mock'])},")
        for sig in self.signals():
            c.line(f"{lkey('on' + sig)} = function(payload: {{ [string]: any }})")
            c.indent()
            c.line(f"print({lstr('[' + self.module + '] ' + sig)}, payload)")
            c.dedent()
            c.line("end,")
        c.dedent()
        c.line("}")
        return self.header("Mock.luau", "Mock-Daten.") + "\n" + c.text()

    def gen_localization(self):
        c = Code()
        c.line("local Localization = {}")
        c.line()
        c.line("function Localization.build(): LocalizationTable")
        c.indent()
        c.line("local localizationTable = Instance.new(\"LocalizationTable\")")
        c.line(f"localizationTable.Name = {lstr(self.doc['meta']['name'] + '_Localization')}")
        c.line(f"localizationTable.SourceLocaleId = {lstr(self.doc['meta'].get('defaultLocale', 'en-us'))}")
        c.line("localizationTable:SetEntries({")
        c.indent()
        for key in sorted(self.localized):
            v = self.localized[key]
            tr = v.get("translations") or {}
            values = ", ".join(f"{lkey(loc)} = {lstr(tr[loc])}" for loc in sorted(tr))
            c.line(f"{{ Key = {lstr(key)}, Source = {lstr(v['source'])}, Context = \"\", Example = \"\", Values = {{ {values} }} }},")
        c.dedent()
        c.line("})")
        c.line("return localizationTable")
        c.dedent()
        c.line("end")
        c.line()
        c.line("return Localization")
        return self.header("Localization.luau", "LocalizationTable mit allen Texten des Dokuments.") + "\n" + c.text()

    def gen_init(self, has_loc):
        m = self.module
        ext = [n for n in sorted(self.vars) if self.vars[n].get("source", "local") == "external"]
        required = [n for n in ext if self.vars[n].get("required")]
        popt = "" if required else "?"
        c = Code()
        c.line(f"local Packages = {self.packages}")
        c.line("local React = require(Packages.React)")
        c.line("local ReactRoblox = require(Packages.ReactRoblox)")
        c.line()
        c.line("local App = require(script.App)")
        c.line("local Styles = require(script.Styles)")
        c.line("local Contract = require(script.Contract)")
        c.line("local Assets = require(script.Assets)")
        if has_loc:
            c.line("local Localization = require(script.Localization)")
        c.line()
        c.line(f"local {m} = {{}}")
        c.line(f"{m}.App = App")
        c.line(f"{m}.Styles = Styles")
        c.line(f"{m}.Contract = Contract")
        c.line(f"{m}.Assets = Assets")
        c.line(f"{m}.name = {lstr(self.doc['meta']['name'])}")
        c.line(f"{m}.features = {{ {', '.join(lstr(f['id'] + ':' + f['status']) for f in self.doc.get('features', []))} }}")
        c.line()
        c.line("export type ExternalProps = App.ExternalProps")
        c.line("export type ExternalPatch = App.ExternalPatch")
        for sig in self.signals():
            c.line(f"export type {self.payload_types[sig]} = App.{self.payload_types[sig]}")
        c.line()
        c.line("export type Handle = {")
        c.indent()
        c.line("styles: Styles.Handle,")
        c.line(f"update: (props: ExternalProps{popt}) -> (),")
        c.line("patch: (changes: ExternalPatch) -> (),")
        c.line("setTheme: (themeId: string) -> (),")
        c.line("unmount: () -> (),")
        c.dedent()
        c.line("}")
        c.line()
        c.line("-- Pflichtwerte (required im Dokument): fehlt einer, warnt mount/update einmal pro Name.")
        c.line("local REQUIRED = { " + ", ".join(lstr(n) for n in required) + " }" if required else "local REQUIRED: { string } = {}")
        c.line("local warned: { [string]: boolean } = {}")
        c.line("local function checkRequired(values: { [string]: any })")
        c.indent()
        c.line("for _, name in REQUIRED do")
        c.indent()
        c.line("if values[name] == nil and not warned[name] then")
        c.indent()
        c.line("warned[name] = true")
        c.line(f"warn(string.format(\"[{m}] Pflichtwert '%s' fehlt, die UI zeigt den Vorgabewert\", name))")
        c.dedent()
        c.line("end")
        c.dedent()
        c.line("end")
        c.dedent()
        c.line("end")
        c.line()
        c.line("-- Laedt alle hochgeladenen Bilder der UI vor, damit sie beim ersten Oeffnen nicht nachtraeglich aufploppen.")
        c.line("-- Vor dem ersten mount aufrufen (blockiert, bis die Bilder da sind).")
        c.line(f"function {m}.preload()")
        c.indent()
        c.line("local list = {}")
        c.line("for _, uri in Assets do")
        c.indent()
        c.line("if string.sub(uri, 1, 13) == \"rbxassetid://\" then")
        c.indent()
        c.line("table.insert(list, uri)")
        c.dedent()
        c.line("end")
        c.dedent()
        c.line("end")
        c.line("if #list > 0 then")
        c.indent()
        c.line("game:GetService(\"ContentProvider\"):PreloadAsync(list)")
        c.dedent()
        c.line("end")
        c.dedent()
        c.line("end")
        c.line()
        c.line("-- Haengt die UI in target ein (im Spiel: PlayerGui). props = externe State-Werte und on<Signal>-Callbacks.")
        c.line("-- StyleSheets landen in styleParent (Standard: ReplicatedStorage), damit StyleLinks sie finden.")
        c.line(f"function {m}.mount(target: Instance, props: ExternalProps{popt}, styleParent: Instance?): Handle")
        c.indent()
        c.line("local styles = Styles.build(styleParent or game:GetService(\"ReplicatedStorage\"))")
        c.line("local localization = " + ("Localization.build()" if has_loc else "nil :: LocalizationTable?"))
        c.line("local root = ReactRoblox.createRoot(Instance.new(\"Folder\"))")
        c.line("local current: { [string]: any } = table.clone((props or {}) :: any)")
        c.line("local function render()")
        c.indent()
        c.line("checkRequired(current)")
        c.line("local appProps = table.clone(current)")
        c.line("appProps.styles = styles")
        c.line("appProps.localization = localization")
        c.line("root:render(ReactRoblox.createPortal(React.createElement(App, appProps), target))")
        c.dedent()
        c.line("end")
        c.line("render()")
        c.line("local handle = {} :: Handle")
        c.line("handle.styles = styles")
        c.line("-- Ersetzt alle Props.")
        c.line(f"function handle.update(newProps: ExternalProps{popt})")
        c.indent()
        c.line("current = table.clone((newProps or {}) :: any)")
        c.line("render()")
        c.dedent()
        c.line("end")
        c.line("-- Aendert nur die genannten Werte, alle anderen bleiben.")
        c.line("function handle.patch(changes: ExternalPatch)")
        c.indent()
        c.line("for key, value in changes :: any do")
        c.indent()
        c.line("current[key] = value")
        c.dedent()
        c.line("end")
        c.line("render()")
        c.dedent()
        c.line("end")
        c.line("function handle.setTheme(themeId: string)")
        c.indent()
        c.line("styles.setTheme(themeId)")
        c.dedent()
        c.line("end")
        c.line("function handle.unmount()")
        c.indent()
        c.line("root:unmount()")
        c.line("styles.destroy()")
        c.line("if localization then")
        c.indent()
        c.line("localization:Destroy()")
        c.dedent()
        c.line("end")
        c.dedent()
        c.line("end")
        c.line("return handle")
        c.dedent()
        c.line("end")
        c.line()
        c.line(f"return {m}")
        return self.header("init.luau", "Einstieg: mount(), App, Styles, Contract.") + "\n" + c.text()

    # ---------------------------------------------------------- Vertrag (Issue #11)
    def contract(self):
        """Vertrag der UI (Issue #11): externe Variablen, Signale, Beta-Features. Layout gehoert nicht dazu,
        deshalb aendert eine reine Layout-Aenderung den Vertrags-Hash nicht."""
        variables = {}
        for name in sorted(self.vars):
            v = self.vars[name]
            if v.get("source", "local") != "external":
                continue
            entry = {"type": v["type"], "required": bool(v.get("required"))}
            if v.get("itemShape"):
                entry["itemShape"] = dict(sorted(v["itemShape"].items()))
            if v.get("policy"):
                entry["policy"] = v["policy"]  # Wert kommt im Spiel aus PolicyService (Ausbaustufe 15)
            variables[name] = entry
        declared = self.doc.get("signals")
        signals = {}
        for sig in self.signals():
            fields = (declared or {}).get(sig, {}).get("fields") if declared is not None else None
            signals[sig] = None if fields is None else dict(sorted(fields.items()))
        features = sorted(f"{f['id']}:{f['status']}" for f in self.doc.get("features", []) if f["status"] != "release")
        body = {"variables": variables, "signals": signals, "features": features}
        # P7: Texteingaben, die andere Spieler sehen koennten, muss das Spiel serverseitig filtern
        filt = sorted(n["name"] for n in self.nodes.values() if n["className"] == "TextBox" and n.get("role") != "privateInput")
        if filt:
            body["filterText"] = filt
        return {"hash": canonical_hash(body), **body}

    def gen_contract(self):
        con = self.contract()
        c = Code()
        c.line("-- contract-json: " + json.dumps(con, sort_keys=True, ensure_ascii=False, separators=(",", ":")))
        c.line("return {")
        c.indent()
        c.line(f"hash = {lstr(con['hash'])},")
        c.line("variables = {")
        c.indent()
        for name, v in con["variables"].items():
            extra = ""
            if "itemShape" in v:
                extra = ", itemShape = { " + ", ".join(f"{lkey(k)} = {lstr(t)}" for k, t in v["itemShape"].items()) + " }"
            if "policy" in v:
                extra += f", policy = {lstr(v['policy'])}"
            c.line(f"{lkey(name)} = {{ type = {lstr(v['type'])}, required = {'true' if v['required'] else 'false'}{extra} }},")
        c.dedent()
        c.line("},")
        c.line("signals = {")
        c.indent()
        for sig, fields in con["signals"].items():
            if fields is None:
                c.line(f"{lkey(sig)} = false, -- nicht deklariert (untypisiert)")
            else:
                c.line(f"{lkey(sig)} = {{ " + ", ".join(f"{lkey(k)} = {lstr(t)}" for k, t in fields.items()) + " },")
        c.dedent()
        c.line("},")
        c.line("features = { " + ", ".join(lstr(f) for f in con["features"]) + " },")
        if con.get("filterText"):
            c.line("-- Diese TextBoxen: Text vor dem Anzeigen fuer andere serverseitig filtern (TextService:FilterStringAsync)")
            c.line("filterText = { " + ", ".join(lstr(f) for f in con["filterText"]) + " },")
        c.dedent()
        c.line("}")
        return self.header("Contract.luau", "Vertrag zwischen UI und Spiel: Variablen, Signale, Beta-Features.") + "\n" + c.text()

    def gen_runtime(self):
        """embedded: Kopie von runtime/Runtime.luau. package: Verweis auf das Wally-Paket SwissUIRuntime
        mit Versionspruefung (Ausbaustufe 8)."""
        if self.runtime == "embedded":
            with open(RUNTIME_FILE, encoding="utf-8") as f:
                return f.read().replace("\r\n", "\n")
        c = Code()
        c.line("-- Runtime kommt aus dem Wally-Paket roswiss/swissui-runtime (Packages.SwissUIRuntime).")
        c.line(f"local Packages = {self.packages}")
        c.line("local Runtime = require(Packages:WaitForChild(\"SwissUIRuntime\"))")
        c.line(f"Runtime.check({lstr(runtime_version())}, {lstr(self.doc['meta']['name'])})")
        c.line()
        c.line("export type Animation = Runtime.Animation")
        c.line()
        c.line("return Runtime")
        return self.header("Runtime.luau", "Verweis auf das Runtime-Paket mit Versionspruefung.") + "\n" + c.text()

    def gen_manifest(self, names):
        """Einzige Datei mit dem Hash des Dokuments (Issue #10): aendert sich nur das Dokument, nicht der
        Inhalt der anderen Dateien, bleiben diese byte-gleich und werden nicht neu geschrieben."""
        meta = self.doc["meta"]
        c = Code()
        c.line("return {")
        c.indent()
        c.line(f"document = {lstr(meta['name'])},")
        c.line(f"documentHash = {lstr(self.doc_hash)},")
        c.line(f"exporter = {lstr(EXPORTER_VERSION)},")
        c.line(f"robloxApi = {lstr(str(meta.get('apiVersion', 'unbekannt')))},")
        c.line(f"runtime = {{ mode = {lstr(self.runtime)}, min = {lstr(runtime_version())} }},")
        c.line("files = { " + ", ".join(lstr(n) for n in names) + " },")
        c.dedent()
        c.line("}")
        return self.header("Manifest.luau", "Herkunft des Exports (Dokument-Hash, Versionen, Dateien).") + "\n" + c.text()

    def export(self):
        self.doc_hash = canonical_hash(self.doc)
        files = {}
        files["Styles.luau"] = self.gen_styles()
        files["App.luau"] = self.gen_app()
        if self.fx:
            with open(os.path.join(HERE,"runtime","StudioFx.luau"), encoding="utf-8") as f:
                files["StudioFx.luau"] = f.read()
            payload = json.dumps(self.fx, ensure_ascii=False, allow_nan=False, separators=(",",":"))
            parts = []
            for offset in range(0,len(payload),80000):
                key = "StudioFxData" + str(len(parts)+1)
                parts.append(f"require(script.Parent.{key})")
                files[key+".luau"] = "return "+lstr(payload[offset:offset+80000])+"\n"
            files["StudioFxData.luau"] = ('return game:GetService("HttpService"):JSONDecode(table.concat({' +
                                          ",".join(parts)+"}))\n")
        if self.has_motion:
            with open(os.path.join(HERE,"runtime","CanvasMotion.luau"), encoding="utf-8") as f:
                files["CanvasMotion.luau"] = f.read()
        files["Assets.luau"] = self.gen_assets()
        files["Mock.luau"] = self.gen_mock()
        has_loc = bool(self.localized)
        if has_loc:
            files["Localization.luau"] = self.gen_localization()
            # RootLocalizationTable auf jeder ScreenGui (direkt, kollidiert mit keiner Regel)
        files["init.luau"] = self.gen_init(has_loc)
        files["Contract.luau"] = self.gen_contract()
        files["Runtime.luau"] = self.gen_runtime()
        files["Manifest.luau"] = self.gen_manifest(sorted(list(files) + ["Manifest.luau"]))
        for f in self.doc.get("features", []):
            if f["status"] != "release":
                self.warn(f"Feature {f['id']} ist {f['status']}: im Export enthalten, aber nicht produktionsreif")
        return dict(sorted(files.items()))


DESIGN_MODULE = "_Design"


def export_design(design, registry=None, packages=DEFAULT_PACKAGES, runtime="embedded"):
    """Gemeinsames Modul _Design (Issue #13): baut die StyleSheets der Design-Datei genau einmal und
    schaltet das Theme fuer alle eingehaengten UIs. Gibt {datei: text} zurueck."""
    pseudo = {"schemaVersion": 2, "target": "roblox", "meta": {"name": design["name"]},
              "stylesheets": design.get("stylesheets", []), "root": {"id": "design-root", "className": "Folder"}}
    if design.get("themes"):
        pseudo["themes"] = design["themes"]
    ex = Exporter(pseudo, registry, packages=packages, runtime=runtime)
    ex.module = DESIGN_MODULE
    ex.doc_hash = canonical_hash({k: v for k, v in design.items() if k != "$schema"})
    themes = design.get("themes")
    c = Code()
    c.line("local Runtime = require(script.Runtime)")
    c.line()
    c.line("local Design = {}")
    c.line(f"Design.name = {lstr(design['name'])}")
    if themes:
        c.line("Design.themes = { " + ", ".join(lstr(t) for t in themes["available"]) + " }")
        c.line(f"Design.defaultTheme = {lstr(themes['default'])} :: string?")
    else:
        c.line("Design.themes = {} :: { string }")
        c.line("Design.defaultTheme = nil :: string?")
    c.line()
    c.line("export type Built = {")
    c.indent()
    c.line("folder: Folder,")
    c.line("sheets: { [string]: StyleSheet },")
    c.dedent()
    c.line("}")
    c.line()
    c.line("local built: Built? = nil")
    c.line("local activeTheme: string? = Design.defaultTheme")
    c.line("local activeDerives: { StyleDerive } = {}")
    c.line("local listeners: { [(string) -> ()]: boolean } = {}")
    c.line()
    c.line("-- Baut die gemeinsamen StyleSheets einmal (Ordner <name>_Design in parent, Standard ReplicatedStorage).")
    c.line("-- Jede UI ruft das beim mount auf; ab dem zweiten Aufruf kommt der vorhandene Ordner zurueck.")
    c.line("function Design.build(parent: Instance?): Built")
    c.indent()
    c.line("if built and built.folder.Parent then")
    c.indent()
    c.line("return built")
    c.dedent()
    c.line("end")
    c.line("local folder = Instance.new(\"Folder\")")
    c.line(f"folder.Name = {lstr(design['name'] + '_Design')}")
    c.line("local sheets: { [string]: StyleSheet } = {}")
    c.line("activeDerives = {}")
    ex.gen_sheet_blocks(c, design.get("stylesheets", []))
    dl = []
    for sh in design.get("stylesheets", []):
        for i, d in enumerate(sh.get("derives", []), 1):
            prio = lnum(d["priority"]) if "priority" in d else "nil"
            if d.get("activeTheme"):
                if not themes:
                    raise ExportError(f"Design-Datei, StyleSheet {sh['id']}: activeTheme ohne themes")
                dl.append(f"table.insert(activeDerives, Runtime.derive(sheets[{lstr(sh['id'])}], \"ActiveTheme\", sheets[activeTheme :: string], {prio}))")
            else:
                dl.append(f"Runtime.derive(sheets[{lstr(sh['id'])}], \"Derive{i}\", sheets[{lstr(d['stylesheet'])}], {prio})")
    if dl:
        c.line()
        for ln in dl:
            c.line(ln)
    c.line("folder.Parent = parent or game:GetService(\"ReplicatedStorage\")")
    c.line("built = { folder = folder, sheets = sheets }")
    c.line("return built :: Built")
    c.dedent()
    c.line("end")
    c.line()
    c.line("-- Schaltet das Theme fuer alle eingehaengten UIs dieses Spiels um.")
    c.line("function Design.setTheme(themeId: string)")
    c.indent()
    c.line("assert(table.find(Design.themes, themeId), \"Unbekanntes Theme: \" .. themeId)")
    c.line("activeTheme = themeId")
    c.line("if built then")
    c.indent()
    c.line("for _, derive in activeDerives do")
    c.indent()
    c.line("derive.StyleSheet = built.sheets[themeId]")
    c.dedent()
    c.line("end")
    c.dedent()
    c.line("end")
    c.line("for listener in listeners do")
    c.indent()
    c.line("listener(themeId)")
    c.dedent()
    c.line("end")
    c.dedent()
    c.line("end")
    c.line()
    c.line("function Design.getTheme(): string?")
    c.indent()
    c.line("return activeTheme")
    c.dedent()
    c.line("end")
    c.line()
    c.line("-- Meldet jeden Theme-Wechsel; gibt eine Funktion zum Abmelden zurueck (die UIs nutzen das).")
    c.line("function Design.onTheme(listener: (string) -> ()): () -> ()")
    c.indent()
    c.line("listeners[listener] = true")
    c.line("return function()")
    c.indent()
    c.line("listeners[listener] = nil")
    c.dedent()
    c.line("end")
    c.dedent()
    c.line("end")
    c.line()
    c.line("function Design.selectorErrors(): { string }")
    c.indent()
    c.line("return if built then Runtime.selectorErrors(built.folder) else {}")
    c.dedent()
    c.line("end")
    c.line()
    c.line("return Design")
    text = c.text()
    if "Assets[" in text:
        raise ExportError("Design-Datei: Tokens mit Asset-Verweisen werden noch nicht unterstuetzt")
    head = "\n".join([
        f"-- {DESIGN_MODULE}/init.luau: gemeinsame Tokens, Themes und Library-StyleSheets aller UIs des Spiels.",
        f"-- Erzeugt von swissui-studio React-Luau-Export {EXPORTER_VERSION}.",
        f"-- Quelle: Design-Datei {lstr(design['name'])}. Hash: Manifest.luau.",
        "-- Nicht von Hand aendern: die Design-Datei bearbeiten und eine UI neu exportieren.",
    ]) + "\n"
    comps = design.get("components", {})
    if comps:
        text = text.replace("\nreturn Design", "\n-- Komponenten (je eine React-Komponente, die UIs rufen sie auf)\nDesign.Components = {\n"
                            + "".join(f"\t{n} = require(script.{n}),\n" for n in sorted(comps)) + "}\n\nreturn Design")
    files = {"init.luau": head + "\n" + text,
             "Runtime.luau": ex.gen_runtime()}
    for cname, comp in comps.items():
        files[cname + ".luau"] = gen_component_module(cname, comp, design, registry, packages, runtime)
    files["Manifest.luau"] = ex.gen_manifest(sorted(list(files) + ["Manifest.luau"]))
    return dict(sorted(files.items())), ex.warnings


LUAU_INPUT_TYPES = {"string": "string", "number": "number", "boolean": "boolean", "Content": "string",
                    "Color3": "Color3", "event": "() -> ()"}


def gen_component_module(cname, comp, design, registry, packages, runtime):
    root = json.loads(json.dumps(comp["root"]))
    root.setdefault("name", cname)
    pseudo = {"schemaVersion": 2, "target": "roblox", "meta": {"name": cname}, "root": root}
    ex = Exporter(pseudo, registry, packages=packages, runtime=runtime)
    ex.module = DESIGN_MODULE
    inputs = comp.get("inputs", {})
    ex.input_local = {}
    for iname in sorted(inputs):
        ex.input_local[iname] = (iname if inputs[iname]["type"] != "event" else f"props.{iname}", inputs[iname]["type"])
        ex.used_names.add(iname)
    # Wurzel: Tags aus Definition + Variante + Aufrufer
    static_tags = [t for t in root.get("tags", []) if isinstance(t, str)]
    root["tags"] = static_tags + [{"$expr": "VARIANT_TAGS[props.variant or \"\"]"}, {"$expr": "props.tags"}]
    body = Code()
    body.level = 1
    ex.gen_host(body, root, {}, "props.name", False, "", lead="return ")
    lines = body.lines
    # Name und rootProps (Groesse, Position, LayoutOrder ... des Aufrufers) an der Wurzel
    first = lines[0]
    lines[0] = first.replace(f'e({lstr(root["className"])}, {{', f'e({lstr(root["className"])}, merge({{', 1)
    lines.insert(1, "\t\tName = props.name,")
    indent = first[:len(first) - len(first.lstrip())]
    for i in range(2, len(lines)):
        ln = lines[i]
        if ln.startswith(indent + "}") and not ln.startswith(indent + "\t"):
            lines[i] = indent + "}, props.rootProps)" + ln[len(indent) + 1:]
            break
    c = Code()
    c.line(f"local Packages = {packages}")
    c.line("local React = require(Packages.React)")
    c.line()
    c.line("local Runtime = require(script.Parent.Runtime)")
    c.line()
    c.line("local e = React.createElement")
    c.line()
    c.line("export type Props = {")
    c.indent()
    c.line("name: string?,")
    c.line("variant: string?,")
    c.line("tags: { string }?,")
    c.line("rootProps: { [any]: any }?,")
    for iname in sorted(inputs):
        c.line(f"{iname}: ({LUAU_INPUT_TYPES[inputs[iname]['type']]})?,")
    c.dedent()
    c.line("}")
    c.line()
    variants = comp.get("variants", {})
    if variants:
        c.line("local VARIANT_TAGS: { [string]: { string } } = {")
        c.indent()
        for vname in sorted(variants):
            c.line(f"[{lstr(vname)}] = {{ " + ", ".join(lstr(t) for t in variants[vname].get("tags", [])) + " },")
        c.dedent()
        c.line("}")
    else:
        c.line("local VARIANT_TAGS: { [string]: { string } } = {}")
    c.line()
    c.line("local function merge(a: { [any]: any }, b: { [any]: any }?): { [any]: any }")
    c.indent()
    c.line("if not b then")
    c.indent()
    c.line("return a")
    c.dedent()
    c.line("end")
    c.line("local out = table.clone(a)")
    c.line("for k, v in b do")
    c.indent()
    c.line("out[k] = v")
    c.dedent()
    c.line("end")
    c.line("return out")
    c.dedent()
    c.line("end")
    c.line()
    for name in sorted(ex.init_fns):
        c.lines.extend(ex.init_fns[name])
        c.line()
    c.line(f"local function {cname}(props: Props)")
    c.indent()
    for iname in sorted(inputs):
        spec = inputs[iname]
        if spec["type"] == "event":
            continue
        default = ex.static(spec["default"], LuauPinfo.get(spec["type"])) if "default" in spec else "nil"
        c.line(f"local {iname} = if props.{iname} ~= nil then props.{iname} else {default}")
    c.dedent()
    c.lines.extend(lines)
    c.line("end")
    c.line()
    c.line(f"return {cname}")
    head = "\n".join([
        f"-- {DESIGN_MODULE}/{cname}.luau: Komponente {cname} aus der Design-Datei {lstr(design['name'])}.",
        f"-- Erzeugt von swissui-studio React-Luau-Export {EXPORTER_VERSION} (jsdotlua/react 17).",
        "-- Nicht von Hand aendern: die Design-Datei bearbeiten und eine UI neu exportieren.",
    ]) + "\n"
    text = c.text()
    if "Assets[" in text:
        raise ExportError(f"Komponente {cname}: Asset-Verweise in Komponenten werden noch nicht unterstuetzt (ueber eine Content-Eingabe uebergeben)")
    return head + "\n" + text


LuauPinfo = {"string": {"type": "string"}, "number": {"type": "float"}, "boolean": {"type": "bool"},
             "Content": {"type": "Content"}, "Color3": {"type": "Color3"}}


def resolve_design(doc, doc_path=None, expand=True):
    """Bindet imports ein. Gibt (doc, design_oder_None) zurueck; wirft ExportError bei Fehlern."""
    if not doc.get("imports"):
        return doc, None
    dm = load_validator().load_design_module()
    merged, errs = dm.resolve(doc, doc_path, expand_components=expand)
    if errs:
        raise ExportError("Design-Datei laesst sich nicht einbinden:\n  " + "\n  ".join(errs))
    return merged, dm.load_design(dm.info_of(merged)["path"])


def write_atomic(path, text):
    """Erst in eine versteckte Nachbardatei schreiben, dann umbenennen: ein Beobachter wie Rojo sieht nie
    eine halb geschriebene Datei. Unbekannte Endungen (.tmp) synchronisiert Rojo nicht."""
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, "." + os.path.basename(path) + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def write_export(target, files):
    """Schreibt einen Export in target (Issue #10). Gemeinsamer Schreibweg fuer CLI, rui und MCP.
    - nur Dateien mit geaendertem Inhalt werden geschrieben (Rojo sieht nur echte Aenderungen)
    - .luau-Dateien, die es im neuen Export nicht mehr gibt, werden einzeln entfernt
    - der Ordner selbst wird nie geloescht
    Gibt {"written": [...], "unchanged": [...], "removed": [...]} zurueck."""
    os.makedirs(target, exist_ok=True)
    out = {"written": [], "unchanged": [], "removed": []}
    for name in sorted(os.listdir(target)):
        if name.endswith(".luau") and name not in files:
            os.remove(os.path.join(target, name))
            out["removed"].append(name)
    for name, text in files.items():
        path = os.path.join(target, name)
        try:
            with open(path, encoding="utf-8", newline="") as f:
                same = f.read() == text
        except FileNotFoundError:
            same = False
        if same:
            out["unchanged"].append(name)
        else:
            write_atomic(path, text)
            out["written"].append(name)
    return out


def parse_contract(text):
    for line in text.splitlines():
        if line.startswith("-- contract-json: "):
            return json.loads(line[len("-- contract-json: "):])
    return None


def contract_diff(old, new):
    """Unterschiede zweier Vertraege: neue, entfernte, geaenderte und vermutlich umbenannte Variablen und Signale."""
    out = {"changed": old["hash"] != new["hash"], "oldHash": old["hash"], "newHash": new["hash"]}
    for part in ("variables", "signals"):
        a, b = old.get(part, {}), new.get(part, {})
        removed = sorted(set(a) - set(b))
        added = sorted(set(b) - set(a))
        changed = sorted(k for k in set(a) & set(b) if a[k] != b[k])
        renamed = []
        for r in list(removed):
            same = [x for x in added if b[x] == a[r]]
            if len(same) == 1:
                renamed.append({"from": r, "to": same[0]})
                removed.remove(r)
                added.remove(same[0])
        out[part] = {"added": added, "removed": removed, "changed": changed, "renamed": renamed}
    fa, fb = set(old.get("features", [])), set(new.get("features", []))
    out["features"] = {"added": sorted(fb - fa), "removed": sorted(fa - fb)}
    return out


def contract_changes(target, files):
    """Vergleicht den neuen Vertrag mit dem vorhandenen im Zielordner. None, wenn es noch keinen gibt."""
    path = os.path.join(target, "Contract.luau")
    if not os.path.exists(path) or "Contract.luau" not in files:
        return None
    with open(path, encoding="utf-8") as f:
        old = parse_contract(f.read())
    new = parse_contract(files["Contract.luau"])
    if old is None or new is None:
        return None
    return contract_diff(old, new)


def format_contract_changes(diff):
    lines = []
    for part, label in (("variables", "Variable"), ("signals", "Signal")):
        d = diff[part]
        lines += [f"{label} neu: {x}" for x in d["added"]]
        lines += [f"{label} entfernt: {x}" for x in d["removed"]]
        lines += [f"{label} geaendert: {x}" for x in d["changed"]]
        lines += [f"{label} umbenannt? {r['from']} -> {r['to']}" for r in d["renamed"]]
    lines += [f"Beta-Feature neu: {x}" for x in diff["features"]["added"]]
    lines += [f"Beta-Feature entfernt: {x}" for x in diff["features"]["removed"]]
    return lines


def remove_export(target):
    """Entfernt einen Export so, wie Rojo es vertraegt: erst die Dateien einzeln, zuletzt den leeren Ordner.
    Fremde Dateien bleiben liegen, dann bleibt auch der Ordner stehen."""
    out = {"removed": [], "kept": [], "folderRemoved": False}
    if not os.path.isdir(target):
        return out
    for name in sorted(os.listdir(target)):
        p = os.path.join(target, name)
        if os.path.isfile(p) and (name.endswith(".luau") or (name.startswith(".") and name.endswith(".tmp"))):
            os.remove(p)
            out["removed"].append(name)
        else:
            out["kept"].append(name)
    if not out["kept"]:
        os.rmdir(target)
        out["folderRemoved"] = True
    return out


def export_document(doc, registry=None, schema=None, **opts):
    """Validiert und exportiert. Gibt (dateien, warnungen) zurueck, wirft ExportError bei Fehlern."""
    vwarns = []
    doc_path = opts.pop("doc_path", None)
    if schema is not None or registry is not None:
        v = load_validator()
        errs = []
        if schema is not None:
            import jsonschema
            errs = [f"SCHEMA {list(e.absolute_path)}: {e.message[:200]}" for e in jsonschema.Draft202012Validator(schema).iter_errors(doc)]
        vdoc = doc
        if not errs:
            vdoc, _ = resolve_design(doc, doc_path)  # Komponenten eingesetzt: so prueft der Validator die echte Struktur
        if not errs:
            profile_path = v.default_profile()
            profile = json.load(open(profile_path, encoding="utf-8")) if profile_path else None
            ctx = v.Ctx(vdoc, registry, profile)
            v.semantic(ctx)
            errs = ctx.errors
            # Warnungen, die den Export betreffen (W7: Reihenfolge wiederholter Elemente)
            vwarns = [w for w in ctx.warnings if w.startswith("W7 ")]
        if errs:
            raise ExportError("Dokument ist nicht gueltig:\n  " + "\n  ".join(errs))
    components = {}
    if doc.get("imports") or '"component"' in json.dumps(doc.get("screens") or doc.get("root")):
        doc, design = resolve_design(doc, doc_path, expand=False)
        design = design or {}
        components = design.get("components", {})
    ex = Exporter(doc, registry, **opts)
    ex.components = components
    files = ex.export()
    return ex.module, files, vwarns + ex.warnings


def main(argv):
    args = {
        "schema": os.path.join(ROOT, "schema", "roblox-ui-document.schema.json"),
        "registry": os.path.join(ROOT, "api-registry", "ui-registry.json"),
        "out": None, "packages": DEFAULT_PACKAGES, "asset-map": None, "runtime": "embedded",
    }
    flags = {"debug-ids": False, "fail-on-contract-change": False}
    pos = []
    it = iter(argv)
    for a in it:
        if a.startswith("--") and a[2:] in args:
            args[a[2:]] = next(it)
        elif a.startswith("--") and a[2:] in flags:
            flags[a[2:]] = True
        else:
            pos.append(a)
    if len(pos) != 1 or not args["out"]:
        print(__doc__)
        return 2
    doc = json.load(open(pos[0], encoding="utf-8"))
    schema = json.load(open(args["schema"], encoding="utf-8"))
    registry = json.load(open(args["registry"], encoding="utf-8"))
    asset_map = json.load(open(args["asset-map"], encoding="utf-8")) if args["asset-map"] else None
    try:
        module, files, warnings = export_document(doc, registry, schema, packages=args["packages"],
                                                  asset_map=asset_map, debug_ids=flags["debug-ids"],
                                                  runtime=args["runtime"], doc_path=pos[0])
        _, design = resolve_design(doc, pos[0])
        if design:
            dfiles, dwarns = export_design(design, registry, packages=args["packages"], runtime=args["runtime"])
            warnings += dwarns
            dres = write_export(os.path.join(args["out"], DESIGN_MODULE), dfiles)
            print(f"OK {os.path.join(args['out'], DESIGN_MODULE)} ({len(dres['written'])} geschrieben)")
    except ExportError as e:
        print("FEHLER", e)
        return 1
    target = os.path.join(args["out"], module)
    diff = contract_changes(target, files)
    if diff and diff["changed"]:
        for ln in format_contract_changes(diff):
            print("VERTRAG", ln)
        if flags["fail-on-contract-change"]:
            print("FEHLER Vertrag geaendert (--fail-on-contract-change), nichts geschrieben")
            return 3
    res = write_export(target, files)
    for w in warnings:
        print("WARNUNG", w)
    print(f"OK {target} ({len(files)} Dateien: {len(res['written'])} geschrieben, {len(res['unchanged'])} unveraendert, "
          f"{len(res['removed'])} entfernt; {len(warnings)} Warnungen)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
