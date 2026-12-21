"""Gemeinsamer Kern fuer CLI (ai/rui.py) und MCP-Server (ai/rui_mcp.py).

Jede KI, egal welche, arbeitet ueber dieselben Funktionen:
  guide, documents, read, new, write, validate, render, lookup, export, live

Alle Pfade sind relativ zum Repository oder absolut, muessen aber im Repository liegen, oder in einem
Spielprojekt, das die Person einmal freigegeben hat (`rui project add <Pfad>`, Datei rui.project.json).
Ergebnisse sind JSON-faehige dicts, damit CLI und MCP dieselbe Ausgabe liefern.
"""
import base64
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCHEMA = os.path.join(ROOT, "schema", "roblox-ui-document.schema.json")
REGISTRY = os.path.join(ROOT, "api-registry", "ui-registry.json")
FEATURES = os.path.join(ROOT, "api-registry", "feature-status.json")
DOCS_DIR = os.path.join(ROOT, "documents")
OUT_DIR = os.path.join(ROOT, "out")
TEMPLATES_DIR = os.path.join(HERE, "templates")
LIVE_DIR = os.path.join(ROOT, ".rui-live")
STUDIO_DIR = os.path.join(ROOT, ".rui-studio")  # Befehle an das Studio-Plugin, siehe studio()

# Geraete wie in der Web-App und den E2E-Szenarien
DEVICES = {
    "desktop": {"w": 1920, "h": 1080},
    "laptop": {"w": 1280, "h": 720},
    "tablet": {"w": 1024, "h": 768, "input": "Touch"},
    "phone": {"w": 844, "h": 390, "input": "Touch"},
    "phone-small": {"w": 736, "h": 414, "input": "Touch"},
    "iphone16pro": {"w": 874, "h": 402, "input": "Touch"},
}

SKIP_DIRS = {".git", "node_modules", "out", "fixtures", "snapshots", ".venv", "__pycache__", ".rui-live", "v1"}


class RuiError(Exception):
    pass


# ---------------------------------------------------------------- Hilfen

def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _module(name, path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_cache = {}


def _validator():
    if "v" not in _cache:
        _cache["v"] = _module("rui_validate", os.path.join(ROOT, "schema", "validate.py"))
    return _cache["v"]


def _design():
    return _validator().load_design_module()


def load_resolved(path):
    """Dokument mit eingebundener Design-Datei (imports). (dok, fehler)."""
    p = resolve(path)
    return _design().resolve(_load_json(p), p)


def _exporter():
    if "x" not in _cache:
        _cache["x"] = _module("rui_export_react_luau", os.path.join(ROOT, "export", "react-luau", "export_react_luau.py"))
    return _cache["x"]


def _registry():
    if "r" not in _cache:
        _cache["r"] = _load_json(REGISTRY)
    return _cache["r"]


def _inside(p, base):
    try:
        return os.path.commonpath([p, base]) == base
    except ValueError:  # anderes Laufwerk unter Windows
        return False


def rel(path):
    if not _inside(os.path.realpath(path), os.path.realpath(ROOT)):
        return os.path.realpath(path).replace(os.sep, "/")
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def resolve(path, must_exist=True):
    """Pfad relativ zum Repo (oder absolut) aufloesen; muss im Repo oder in einem freigegebenen Spielprojekt liegen."""
    if not path:
        raise RuiError("Pfad fehlt")
    p = path if os.path.isabs(path) else os.path.join(ROOT, path)
    p = os.path.realpath(p)
    if not _inside(p, os.path.realpath(ROOT)) and not any(_inside(p, pr) for pr in approved_projects()):
        raise RuiError(f"Pfad liegt ausserhalb des Repositorys und ausserhalb freigegebener Spielprojekte: {path}. "
                       "Ein Spielprojekt gibt die Person einmal frei: python ai/rui.py project add <Pfad>")
    if must_exist and not os.path.exists(p):
        raise RuiError(f"Datei nicht gefunden: {path}")
    return p


def slug(text, fallback="ui"):
    s = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:60]
    return s or fallback


def _write_atomic(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def _is_document(path):
    try:
        with open(path, encoding="utf-8") as f:
            head = f.read(4096)
        if '"target"' not in head:
            return None
        d = _load_json(path)
        if isinstance(d, dict) and d.get("target") == "roblox" and "schemaVersion" in d:
            return d
    except Exception:
        return None
    return None


# ---------------------------------------------------------------- guide

def guide():
    with open(os.path.join(HERE, "GUIDE.md"), encoding="utf-8") as f:
        return {"guide": f.read()}


# ---------------------------------------------------------------- Dokumente

def documents():
    found = []
    for base in (DOCS_DIR, os.path.join(ROOT, "schema", "examples")):
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fn in sorted(filenames):
                if not fn.endswith(".json"):
                    continue
                p = os.path.join(dirpath, fn)
                d = _is_document(p)
                if d:
                    m = d.get("meta", {})
                    found.append({"path": rel(p), "name": m.get("name"), "description": m.get("description"),
                                  "example": base != DOCS_DIR})
    templates = sorted(fn[:-5] for fn in os.listdir(TEMPLATES_DIR) if fn.endswith(".json"))
    return {"documents": found, "templates": templates + ["<pfad eines Beispiels>"]}


def read(path):
    p = resolve(path)
    return {"path": rel(p), "document": _load_json(p)}


def new(name, template="blank", path=None):
    if template.endswith(".json") or "/" in template:
        src = resolve(template)
    else:
        src = os.path.join(TEMPLATES_DIR, template + ".json")
        if not os.path.exists(src):
            raise RuiError(f"Vorlage '{template}' gibt es nicht. Vorhanden: {documents()['templates']}")
    doc = _load_json(src)
    doc.setdefault("meta", {})["name"] = re.sub(r"[^A-Za-z0-9_]", "", name.title().replace(" ", "")) or "NewUI"
    doc.pop("$schema", None)
    target = resolve(path, must_exist=False) if path else os.path.join(DOCS_DIR, slug(name) + ".json")
    if os.path.exists(target):
        raise RuiError(f"{rel(target)} gibt es schon. Anderen Namen waehlen oder rui_write verwenden.")
    doc = {"$schema": os.path.relpath(SCHEMA, os.path.dirname(target)).replace(os.sep, "/"), **doc}
    _write_atomic(target, json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    return {"path": rel(target), "template": template, **validate(rel(target))}


def write(path, document):
    """Ganzes Dokument schreiben (dict oder JSON-Text), danach automatisch pruefen."""
    if isinstance(document, str):
        try:
            document = json.loads(document)
        except json.JSONDecodeError as e:
            raise RuiError(f"Kein gueltiges JSON: {e}")
    if not isinstance(document, dict):
        raise RuiError("Dokument muss ein JSON-Objekt sein")
    p = resolve(path, must_exist=False)
    if not p.endswith(".json"):
        raise RuiError("Dokumente enden auf .json")
    _write_atomic(p, json.dumps(document, indent=2, ensure_ascii=False) + "\n")
    return {"path": rel(p), "written": True, **validate(rel(p))}


def validate(path, policy=False, into=None):
    p = resolve(path)
    try:
        doc = _load_json(p)
    except json.JSONDecodeError as e:
        return {"ok": False, "errors": [f"JSON {e}"], "warnings": []}
    return validate_document(doc, p, policy, into)


def validate_document(doc, p, policy=False, into=None):
    """Vor der ersten Schreiboperation prüfen. Relative Imports beziehen sich auf p."""
    import jsonschema
    v = _validator()
    schema = _load_json(SCHEMA)
    errs = [f"SCHEMA {'/'.join(str(x) for x in e.absolute_path) or '(root)'}: {e.message[:300]}"
            for e in jsonschema.Draft202012Validator(schema).iter_errors(doc)]
    warns = []
    stats = None
    policy_report = None
    if not errs:
        doc, errs = _design().resolve(doc, p)
    if not errs:
        prof = v.default_profile()
        ctx = v.Ctx(doc, _registry(), _load_json(prof) if prof else None)
        v.semantic(ctx)
        errs, warns = ctx.errors, ctx.warnings
        stats = ctx.stats or None
        if policy:
            disabled = {}
            if into:
                _, cfg = load_project(into)
                disabled = {d["rule"]: d["reason"] for d in cfg.get("policy", {}).get("disable", [])}
            v.policy_checks(ctx, disabled)
            policy_report = {"findings": ctx.policy, "disabled": ctx.policy_disabled,
                             "rules": v.POLICY_RULES,
                             "note": "Hinweise, keine Rechtspruefung: ersetzt nicht das Lesen der aktuellen Roblox-Regeln."}
    res = {"ok": not errs, "errors": errs, "warnings": warns, "instances": stats,
            "summary": ("OK" if not errs else f"{len(errs)} Fehler") + f", {len(warns)} Warnungen"}
    if policy and policy_report is not None:
        res["policy"] = policy_report
        res["summary"] += f", {len(policy_report['findings'])} Regel-Hinweise (P)"
    return res


# ---------------------------------------------------------------- Rendern

def _node():
    exe = shutil.which("node")
    if not exe:
        raise RuiError("Node.js fehlt (fuer die Vorschau-Bilder). https://nodejs.org")
    return exe


def render(path, devices=None, theme=None, play=False, zones=False, press=None, out_dir=None, measure=False, interaction=None, *, transparent=False, fx_time_ms=None):
    """PNG pro Geraet. devices: Namen aus DEVICES oder 'WxH' (Zusatz '-touch' fuer Touch)."""
    p = resolve(path)
    doc = _load_json(p)
    if doc.get("imports"):
        doc, errs = _design().resolve(doc, p)
        if errs:
            raise RuiError("Design-Datei laesst sich nicht einbinden:\n  " + "\n  ".join(errs))
        os.makedirs(os.path.join(OUT_DIR, "tmp"), exist_ok=True)
        fd, merged_path = tempfile.mkstemp(prefix="resolved-", suffix=".json", dir=os.path.join(OUT_DIR, "tmp"))
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)
        try:
            res = render(merged_path, devices, theme, play, zones, press,
                           out_dir or os.path.join(OUT_DIR, "render", slug(doc.get("meta", {}).get("name") or os.path.basename(p)[:-5])), measure, interaction, transparent=transparent, fx_time_ms=fx_time_ms)
        finally:
            os.unlink(merged_path)
        return res
    devices = devices or ["desktop", "phone"]
    if isinstance(devices, str):
        devices = [d.strip() for d in devices.split(",") if d.strip()]
    name = slug(doc.get("meta", {}).get("name") or os.path.basename(p)[:-5])
    out = resolve(out_dir, must_exist=False) if out_dir else os.path.join(OUT_DIR, "render", name)
    shots = []
    for d in devices:
        if d in DEVICES:
            s = dict(DEVICES[d])
        else:
            m = re.fullmatch(r"(\d+)x(\d+)(-touch)?", d)
            if not m:
                raise RuiError(f"Unbekanntes Geraet '{d}'. Bekannt: {', '.join(DEVICES)} oder z. B. 1366x768, 800x360-touch")
            s = {"w": int(m.group(1)), "h": int(m.group(2))}
            if m.group(3):
                s["input"] = "Touch"
        s.update({"device": d, "theme": theme, "play": play, "zones": zones, "press": press, "measure": measure})
        if transparent:
            s["transparent"] = True
        s["out"] = os.path.join(out, f"{d}{'-' + theme if theme else ''}.png")
        if fx_time_ms is not None:
            s["fxTimeMs"] = fx_time_ms
        if interaction:
            s["interaction"] = interaction
        shots.append(s)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(shots, f)
        shots_file = f.name
    try:
        r = subprocess.run([_node(), os.path.join(HERE, "render.js"), p, shots_file], capture_output=True,
                           text=True, encoding="utf-8", timeout=180, cwd=ROOT)
    finally:
        os.unlink(shots_file)
    if r.returncode != 0:
        raise RuiError("Rendern fehlgeschlagen:\n" + (r.stderr or r.stdout)[-2000:])
    results = json.loads(r.stdout)
    for s, res in zip(shots, results):
        res["device"] = s["device"]
        res["out"] = rel(res["out"])
        res["log"] = res.get("log", [])[-30:]
    return {"images": results}


def image_b64(path):
    with open(resolve(path), "rb") as f:
        return base64.b64encode(f.read()).decode()


# ---------------------------------------------------------------- Registry

def lookup(name, filter=None):
    """Klasse (mit geerbten Properties) oder Enum aus der API Registry."""
    reg = _registry()
    classes, enums = reg["classes"], reg["enums"]
    if name in classes:
        c = classes[name]
        props = []
        for cname in [name] + [x for x in c.get("inherits", []) if x in classes]:
            for pr in classes[cname].get("properties", []):
                if pr.get("deprecated") or pr.get("readOnly") or not pr.get("scriptable", True):
                    continue
                if filter and filter.lower() not in pr["name"].lower():
                    continue
                props.append({"name": pr["name"], "type": pr["type"], "category": pr.get("typeCategory"),
                              "default": pr.get("default"), "from": cname})
        feat = [fid for fid, f in reg.get("features", {}).items() if name in f.get("classes", [])]
        return {"kind": "class", "name": name, "creatable": c.get("creatable"), "role": c.get("role"),
                "status": c.get("status"), "features": feat, "properties": props,
                "events": [e["name"] if isinstance(e, dict) else e for e in c.get("events", [])]}
    if name in enums:
        return {"kind": "enum", "name": name, "items": [i["name"] for i in enums[name]]}
    lname = name.lower()
    near = [k for k in list(classes) + list(enums) if lname in k.lower()][:20]
    return {"kind": "unknown", "name": name, "suggestions": near,
            "classes": sorted(k for k, v in classes.items() if v.get("creatable"))}


# ---------------------------------------------------------------- Spielprojekte (Issue #10)

PROJECT_FILE = "rui.project.json"
PROJECT_SCHEMA = os.path.join(ROOT, "schema", "rui.project.schema.json")
PROJECT_DEFAULTS = {"exportDir": "src/client/UI", "documents": []}


def projects_store():
    """User-approved projects for this standalone distribution. Store outside the repository."""
    if os.environ.get("SWISSUI_PROJECTS"):
        return os.environ["SWISSUI_PROJECTS"]
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "swissui-standalone", "projects.json")


def approved_projects():
    try:
        data = _load_json(projects_store())
    except (FileNotFoundError, json.JSONDecodeError):
        return []
    return [os.path.realpath(p) for p in data.get("projects", []) if isinstance(p, str)]


def _save_projects(paths):
    store = projects_store()
    os.makedirs(os.path.dirname(store), exist_ok=True)
    _write_atomic(store, json.dumps({"projects": sorted(set(paths))}, indent=2, ensure_ascii=False) + "\n")


def project_add(path, export_dir=None):
    """Spielprojekt freigeben. Legt rui.project.json mit Standardwerten an, falls sie fehlt."""
    root = os.path.realpath(os.path.expanduser(path))
    if not os.path.isdir(root):
        raise RuiError(f"Ordner nicht gefunden: {path}")
    if _inside(root, os.path.realpath(ROOT)) or _inside(os.path.realpath(ROOT), root):
        raise RuiError("Das Spielprojekt muss ausserhalb des Tool-Repositorys liegen (und darf es nicht enthalten)")
    cfg_path = os.path.join(root, PROJECT_FILE)
    created = False
    if not os.path.exists(cfg_path):
        cfg = dict(PROJECT_DEFAULTS)
        if export_dir:
            cfg["exportDir"] = export_dir
        _write_atomic(cfg_path, json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
        created = True
    _save_projects(approved_projects() + [root])
    _, cfg = load_project(root)
    return {"project": root.replace(os.sep, "/"), "config": cfg, "created": created, "store": projects_store()}


def project_remove(path):
    root = os.path.realpath(os.path.expanduser(path))
    before = approved_projects()
    _save_projects([p for p in before if p != root])
    return {"project": root.replace(os.sep, "/"), "removed": root in before}


def project_list():
    out = []
    for p in approved_projects():
        cfg_path = os.path.join(p, PROJECT_FILE)
        out.append({"project": p.replace(os.sep, "/"), "config": os.path.exists(cfg_path)})
    return {"projects": out, "store": projects_store()}


def load_project(path):
    """rui.project.json eines freigegebenen Projekts lesen und pruefen. Gibt (wurzel, config) zurueck."""
    import jsonschema
    root = os.path.realpath(os.path.expanduser(path))
    if os.path.basename(root) == PROJECT_FILE:
        root = os.path.dirname(root)
    if root not in approved_projects():
        raise RuiError(f"Spielprojekt {path} ist nicht freigegeben. Einmal freigeben: python ai/rui.py project add {path}")
    cfg_path = os.path.join(root, PROJECT_FILE)
    if not os.path.exists(cfg_path):
        raise RuiError(f"{PROJECT_FILE} fehlt in {path}")
    cfg = _load_json(cfg_path)
    errs = [f"{list(e.absolute_path)}: {e.message}" for e in jsonschema.Draft202012Validator(_load_json(PROJECT_SCHEMA)).iter_errors(cfg)]
    if errs:
        raise RuiError(f"{PROJECT_FILE} ungueltig:\n  " + "\n  ".join(errs))
    out = os.path.realpath(os.path.join(root, cfg["exportDir"]))
    if not _inside(out, root):
        raise RuiError(f"exportDir {cfg['exportDir']} liegt ausserhalb des Spielprojekts")
    return root, cfg


def _project_doc_paths(root, cfg):
    out = []
    for d in cfg.get("documents", []):
        p = d if os.path.isabs(d) else os.path.join(root, d)
        out.append(os.path.realpath(p))
    return out


# ---------------------------------------------------------------- Export

def export(path, format="react-luau", out_dir=None, into=None, packages=None, asset_map=None, debug_ids=None,
           fail_on_contract_change=False, runtime=None):
    """Export. into=<Spielprojekt> schreibt direkt in dessen exportDir (rui.project.json) und nimmt
    packages, assetMap und debugIds von dort, ausser sie werden hier angegeben."""
    p = resolve(path)
    doc = _load_json(p)
    name = doc.get("meta", {}).get("name") or os.path.basename(p)[:-5]
    cfg = {}
    if into:
        if out_dir:
            raise RuiError("Entweder into (Spielprojekt) oder out_dir angeben, nicht beides")
        root, cfg = load_project(into)
        out = os.path.join(root, cfg["exportDir"])
        if asset_map is None and cfg.get("assetMap"):
            asset_map = os.path.join(root, cfg["assetMap"])
    else:
        out = resolve(out_dir, must_exist=False) if out_dir else os.path.join(OUT_DIR, "export", slug(name))
    if format == "react-luau":
        x = _exporter()
        opts = {"packages": packages or cfg.get("packages") or x.DEFAULT_PACKAGES,
                "debug_ids": bool(cfg.get("debugIds")) if debug_ids is None else bool(debug_ids),
                "runtime": runtime or cfg.get("runtime") or "embedded"}
        if asset_map:
            if into:
                amp = os.path.realpath(asset_map if os.path.isabs(asset_map) else os.path.join(root, asset_map))
                if not os.path.exists(amp):
                    raise RuiError(f"assetMap nicht gefunden: {asset_map}")
            else:
                amp = resolve(asset_map)
            opts["asset_map"] = _load_json(amp)
        lock_warns = []
        if into:
            import rui_assets
            lock_map, lock_warns = rui_assets.asset_map(doc, root)
            opts["asset_map"] = {**lock_map, **opts.get("asset_map", {})}
        try:
            module, files, warns = x.export_document(doc, _registry(), _load_json(SCHEMA), doc_path=p, **opts)
            _, design = x.resolve_design(doc, p)
            design_files = None
            if design:
                design_files, dwarns = x.export_design(design, _registry(), packages=opts["packages"], runtime=opts["runtime"])
                warns = warns + dwarns
        except x.ExportError as e:
            raise RuiError(str(e))
        target = os.path.join(out, module)
        diff = x.contract_changes(target, files)
        contract = None
        if diff and diff["changed"]:
            contract = {"changed": True, "changes": x.format_contract_changes(diff), "diff": diff}
            if fail_on_contract_change:
                raise RuiError("Vertrag geaendert, nichts geschrieben:\n  " + "\n  ".join(contract["changes"]))
        res = x.write_export(target, files)
        res["instances"] = validate(rel(p)).get("instances")  # Exportbericht: Instanzzahl pro UI und Listeneintrag
        if design_files:
            dres = x.write_export(os.path.join(out, x.DESIGN_MODULE), design_files)
            res["design"] = {"out": rel(os.path.join(out, x.DESIGN_MODULE)), **dres}
        return {"format": format, "out": rel(target), "files": sorted(files), **res, "contract": contract, "warnings": warns + lock_warns,
                "hint": "Ordner als ModuleScript-Baum nach Roblox bringen (Rojo oder Studio). Braucht jsdotlua/react 17, siehe export/react-luau/README.md."
                        if not into else "Liegt im Spielprojekt; ein laufendes rojo serve uebernimmt nur die geaenderten Dateien."}
    if format == "instances":
        res = validate(rel(p))
        if not res["ok"]:
            raise RuiError("Dokument ist nicht gueltig:\n  " + "\n  ".join(res["errors"]))
        doc, _ = load_resolved(p)
        script = instances_script(doc, name)
        target = os.path.join(out, f"{slug(name)}-instances.luau")
        _write_atomic(target, script)
        return {"format": format, "out": rel(target), "bytes": len(script.encode()),
                "hint": "In Roblox Studio einmal ausfuehren (Befehlszeile, Script mit Run, oder per Roblox-Studio-MCP execute_luau). Legt ScreenGuis in StarterGui und StyleSheets in ReplicatedStorage an. Nur in einer Test-Place."}
    raise RuiError("format muss 'react-luau' oder 'instances' sein")


def remove(name, into):
    """Export aus einem Spielprojekt entfernen: erst die Dateien, zuletzt der leere Ordner (vertraegt Rojo)."""
    if not name or not re.match(r"^[A-Za-z0-9_]+$", name):
        raise RuiError("Name des Exports (Ordnername, z. B. ShopUI) fehlt oder enthaelt ungueltige Zeichen")
    root, cfg = load_project(into)
    target = os.path.join(root, cfg["exportDir"], name)
    if not os.path.isdir(target):
        raise RuiError(f"Kein Export {name} in {rel(os.path.join(root, cfg['exportDir']))}")
    res = _exporter().remove_export(target)
    return {"out": rel(target), **res}


DEFAULT_BINDING = """-- Anbindung von {{Module}} an das Spiel. Einmal erzeugt von SwissUI-Studio (rui binding),
-- danach gehoert die Datei dem Spiel und wird nie ueberschrieben.
local Players = game:GetService("Players")

local UI = require({{RequirePath}})

local Binding = {}

function Binding.start(): UI.Handle
	local playerGui = Players.LocalPlayer:WaitForChild("PlayerGui")
	local handle = UI.mount(playerGui, {
{{Props}}
{{Signals}}
	})
	return handle
end

return Binding
"""

LUAU_DEFAULTS = {"number": "0", "string": '""', "boolean": "false", "list": "{}", "record": "{}"}


def binding(path, into):
    """Geruest fuer die Anbindung einer UI an das Spiel (Issue #11, Schritt 8). Legt die Datei einmalig an."""
    root, cfg = load_project(into)
    p = resolve(path)
    doc = _load_json(p)
    x = _exporter()
    try:
        module, files, _ = x.export_document(doc, _registry(), _load_json(SCHEMA))
    except x.ExportError as e:
        raise RuiError(str(e))
    con = x.parse_contract(files["Contract.luau"])
    bdir = os.path.realpath(os.path.join(root, cfg.get("bindingDir") or cfg["exportDir"]))
    if not _inside(bdir, root):
        raise RuiError("bindingDir liegt ausserhalb des Spielprojekts")
    target = os.path.join(bdir, f"{module}Binding.luau")
    if os.path.exists(target):
        return {"out": rel(target), "created": False, "note": "Datei gibt es schon, sie wird nie ueberschrieben"}
    export_dir = os.path.realpath(os.path.join(root, cfg["exportDir"]))
    if bdir == export_dir:
        require_path = f"script.Parent.{module}"
    else:
        require_path = f"--[[ Pfad zu {module} anpassen ]] script.Parent.{module}"
    props = []
    for name, v in con["variables"].items():
        note = v["type"] + (" (Pflicht)" if v["required"] else "")
        if v.get("itemShape"):
            note += " mit " + ", ".join(f"{k}: {t}" for k, t in v["itemShape"].items())
        props.append(f"\t\t{name} = {LUAU_DEFAULTS[v['type']]}, -- TODO {note}")
    signals = []
    for sig, fields in con["signals"].items():
        ptype = f"UI.{x.pascal(sig)}Payload"
        signals.append(f"\t\ton{sig} = function(payload: {ptype})")
        detail = ", ".join(f"{k}: {t}" for k, t in fields.items()) if fields else "untypisiert"
        signals.append(f"\t\t\t-- TODO {sig} ({detail}), z. B. an ein RemoteEvent weitergeben")
        signals.append("\t\tend,")
    tpl = DEFAULT_BINDING
    if cfg.get("bindingTemplate"):
        tp = os.path.realpath(os.path.join(root, cfg["bindingTemplate"]))
        if not _inside(tp, root) or not os.path.exists(tp):
            raise RuiError(f"bindingTemplate nicht gefunden: {cfg['bindingTemplate']}")
        with open(tp, encoding="utf-8") as f:
            tpl = f.read()
    text = (tpl.replace("{{Module}}", module).replace("{{RequirePath}}", require_path)
            .replace("{{Props}}", "\n".join(props)).replace("{{Signals}}", "\n".join(signals)))
    text = re.sub(r"\n{3,}", "\n\n", text).replace("{\n\n", "{\n")
    _write_atomic(target, text)
    return {"out": rel(target), "created": True, "variables": list(con["variables"]), "signals": list(con["signals"])}


def watch_step(project, state):
    """Ein Durchlauf des Beobachtungsmodus. state merkt sich mtimes. Gibt Meldungen zurueck.
    Ein ungueltiges Dokument wird nicht exportiert: der letzte gueltige Export bleibt stehen."""
    root, cfg = load_project(project)
    events = []
    for p in _project_doc_paths(root, cfg):
        try:
            m = os.path.getmtime(p)
        except FileNotFoundError:
            if state.get(p) != "missing":
                events.append({"doc": rel(p), "ok": False, "error": "Datei nicht gefunden"})
            state[p] = "missing"
            continue
        if state.get(p) == m:
            continue
        state[p] = m
        try:
            v = validate(p)
        except RuiError as e:
            events.append({"doc": rel(p), "ok": False, "error": str(e)})
            continue
        if not v["ok"]:
            events.append({"doc": rel(p), "ok": False, "errors": v["errors"], "note": "letzter gueltiger Export bleibt stehen"})
            continue
        try:
            r = export(p, "react-luau", into=root)
        except RuiError as e:
            events.append({"doc": rel(p), "ok": False, "error": str(e)})
            continue
        events.append({"doc": rel(p), "ok": True, "out": r["out"], "written": r["written"], "removed": r["removed"],
                       "unchanged": len(r["unchanged"])})
    return events


def watch(project, interval=1.0, emit=print):
    import time
    state = {}
    load_project(project)
    emit(json.dumps({"watching": project, "stop": "Ctrl+C"}, ensure_ascii=False))
    try:
        while True:
            for ev in watch_step(project, state):
                emit(json.dumps(ev, ensure_ascii=False))
            time.sleep(interval)
    except KeyboardInterrupt:
        return {"stopped": True}


def instances_script(doc, name):
    """Luau-Script, das das Dokument in Studio als native Instances anlegt (wie die Web-App)."""
    with open(os.path.join(ROOT, "e2e", "studio", "importer.luau"), encoding="utf-8") as f:
        importer = re.sub(r"^--!strict\s*", "", f.read())
    if doc.get("extensions",{}).get("swissui.canvas",{}).get("fx"):
        with open(os.path.join(ROOT,"export","react-luau","runtime","StudioFx.luau"), encoding="utf8") as fp:
            importer = importer.replace('"" -- @SWISSUI_FX@', '[====['+fp.read()+']====]')
    js = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    eq = "="
    while ("]" + eq + "]") in js:
        eq += "="
    return "\n".join([
        f"-- {name}: native Instances aus dem Roblox UI Document",
        "-- Erzeugt von SwissUI-Studio. In Roblox Studio im Bearbeitungsmodus einmal ueber die Befehlszeile ausfuehren.",
        "-- Legt die ScreenGui(s) in StarterGui und die StyleSheets in ReplicatedStorage an.",
        'local HttpService = game:GetService("HttpService")',
        "local Importer = (function()",
        importer,
        "end)()",
        f"local doc = HttpService:JSONDecode([{eq}[{js}]{eq}])",
        'local log = Importer.import(doc, game:GetService("StarterGui"), game:GetService("ReplicatedStorage"))',
        'for _, line in log do print("[RUI]", line) end',
        f'print("[RUI] {name} importiert")',
        "",
    ])


# ---------------------------------------------------------------- Live

def live(thread, path=None, focus=None, note=None, done=False):
    """Heartbeat fuer die Web-App (http://127.0.0.1:5178): zeigt der Person, woran die KI arbeitet.
    Gleiches Format wie tools/rui-live.mjs: <repo>/.rui-live/<thread>.json"""
    if not thread:
        raise RuiError("thread fehlt (z. B. Name der KI und Aufgabe)")
    f = os.path.join(LIVE_DIR, slug(thread, "thread") + ".json")
    prev = {}
    try:
        prev = _load_json(f)
    except Exception:
        pass
    doc = resolve(path) if path else prev.get("doc")
    if not doc and not done:
        raise RuiError("path fehlt (Dokument, an dem du arbeitest)")
    hb = {
        "thread": thread,
        "doc": doc,
        "focus": focus if focus is not None else (prev.get("focus") if not path or doc == prev.get("doc") else None),
        "note": note,
        "status": "done" if done else "working",
        "updatedAt": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        "docArg": rel(doc) if doc else prev.get("docArg"),
    }
    _write_atomic(f, json.dumps(hb, indent=2, ensure_ascii=False))
    return {"live": hb["status"], "thread": thread, "doc": hb["docArg"], "focus": hb["focus"],
            "hint": "Die Web-App zeigt das jetzt unter 'KI arbeitet'. Spaetestens alle 60 s erneut melden, am Ende done."}


# ---------------------------------------------------------------- Studio-Plugin

STUDIO_ACTIONS = ("status", "import", "push", "measure", "select", "remove")
STUDIO_ONLINE_S = 10


def studio_status():
    try:
        st = _load_json(os.path.join(STUDIO_DIR, "status.json"))
    except Exception:
        st = None
    import time
    age = (time.time() * 1000 - st.get("seenAtMs", 0)) / 1000 if st else None
    online = bool(st) and age is not None and age < STUDIO_ONLINE_S
    return {"online": online, "lastSeenSecondsAgo": round(age, 1) if age is not None else None, "plugin": st}


def studio(action, path=None, target=None, timeout=30, *, expected_revision=None, session=None):
    """Roblox Studio ueber das Studio-Plugin steuern (Weg: Datei in .rui-studio/commands -> Web-App -> Plugin).

    action:
      status   Ist das Plugin verbunden? Welche Place, darf die KI sie aendern, was ist importiert?
      import   Dokument (path) in Studio als native Instances aufbauen (StarterGui + StyleSheets). Live-Sync haelt es aktuell.
      push     Aenderungen, die die Person in Studio gemacht hat, ins Dokument zurueckschreiben (Diff -> Patch, Validator).
      measure  Geometrie, Farben und TextBounds der importierten UI in Studio (AbsolutePosition/Size je rui_id).
      select   Objekt mit rui_id = target im Explorer auswaehlen.
      remove   Importierte UI aus der Place entfernen.
    import/remove nur in ungespeicherten Places oder wenn die Person die Place im Plugin freigegeben hat.
    Voraussetzungen: Web-App laeuft (start.cmd / start.sh), Plugin installiert (python studio-plugin/build.py --install).
    """
    import time
    import uuid
    if action not in STUDIO_ACTIONS:
        raise RuiError(f"action muss eine von {list(STUDIO_ACTIONS)} sein")
    st = studio_status()
    if action == "status":
        hint = ("Plugin connected." if st["online"] else
                "Plugin disconnected. Start the editor (start.cmd or ./start.sh on http://127.0.0.1:5178), open Studio, "
                "install the plugin (python studio-plugin/build.py --install) and allow HTTP access to 127.0.0.1.")
        return {**st, "hint": hint}
    if not st["online"]:
        raise RuiError("Studio plugin disconnected. Check rui_studio status and open Studio with the local app running.")
    cmd = {"action": action}
    if session:
        if st["plugin"].get("session") != session:
            raise RuiError("Die Studio-Sitzung hat gewechselt. Bitte erneut prüfen.")
        cmd["session"] = session
    if expected_revision is not None:
        cmd["expectedRevision"] = expected_revision
        cmd["testPlaceOnly"] = True
    if action == "import":
        cmd["doc"] = resolve(path)
        cmd["label"] = rel(cmd["doc"])
    elif action == "select":
        if not target:
            raise RuiError("target (rui_id) fehlt")
        cmd["target"] = target
    cid = time.strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:8]
    cmd["id"] = cid
    cmd_file = os.path.join(STUDIO_DIR, "commands", cid + ".json")
    res_file = os.path.join(STUDIO_DIR, "results", cid + ".json")
    _write_atomic(cmd_file, json.dumps(cmd, ensure_ascii=False))
    end = time.time() + timeout
    while time.time() < end:
        if os.path.exists(res_file):
            try:
                r = _load_json(res_file)
            except Exception:
                time.sleep(0.1)
                continue
            os.remove(res_file)
            if isinstance(r, dict) and r.get("ok") is False:
                raise RuiError(f"Studio: {r.get('error')}")
            return {"action": action, **(r if isinstance(r, dict) else {"result": r})}
        time.sleep(0.2)
    if os.path.exists(cmd_file):
        os.remove(cmd_file)
        raise RuiError("Studio hat den Befehl nicht abgeholt (Plugin-Fenster/Place pruefen). Nichts geaendert.")
    raise RuiError("Studio hat nicht rechtzeitig geantwortet; der Befehl laeuft eventuell noch. rui_studio status pruefen.")


# ---------------------------------------------------------------- Patch

def _find_by_id(obj, target, parent=None, key=None):
    """Sucht ein Objekt mit "id" == target. Gibt (obj, container, schluessel) zurueck."""
    if isinstance(obj, dict):
        if obj.get("id") == target:
            return obj, parent, key
        for k, v in obj.items():
            if k in ("properties", "tokens", "mock"):
                continue
            r = _find_by_id(v, target, obj, k)
            if r:
                return r
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            r = _find_by_id(v, target, obj, i)
            if r:
                return r
    return None


def _pointer(doc, pointer, create=False):
    parts = [p.replace("~1", "/").replace("~0", "~") for p in pointer.lstrip("/").split("/")] if pointer.strip("/") else []
    cur = doc
    for p in parts[:-1]:
        if isinstance(cur, list):
            cur = cur[int(p)]
        else:
            if p not in cur and create:
                cur[p] = {}
            cur = cur[p]
    return cur, (parts[-1] if parts else None)


ATTR_KEYS = {"name", "className", "styleLink", "selector", "priority"}


def patch(path, ops):
    """Kleine Aenderungen ohne das ganze Dokument neu zu schreiben, danach automatisch pruefen.

    ops (Liste, der Reihe nach):
      {"op":"set",    "id":"<id>", "property":"Text", "value":"Kaufen"}   Property auf Knoten/Regel setzen
                       (Feld "field":"tokens" fuer Tokens eines StyleSheets)
      {"op":"unset",  "id":"<id>", "property":"Size"}
      {"op":"attr",   "id":"<id>", "key":"name", "value":"Titel"}          Feld des Knotens selbst (name, className, styleLink)
      {"op":"add",    "parent":"<id>", "node":{...}, "index":0}          Kindknoten (oder Regel unter "rules") anfuegen
      {"op":"remove", "id":"<id>"}
      {"op":"replace","id":"<id>", "node":{...}}
      {"op":"json",   "pointer":"/themes/default", "value":...}          beliebige Stelle (RFC 6901), value null loescht
    """
    p = resolve(path)
    doc = _load_json(p)
    if isinstance(ops, str):
        ops = json.loads(ops)
    if isinstance(ops, dict):
        ops = [ops]
    done = []
    for i, op in enumerate(ops):
        kind = op.get("op")
        try:
            if kind in ("set", "unset", "remove", "replace", "attr"):
                hit = _find_by_id(doc, op.get("id"))
                if not hit:
                    raise RuiError(f"id '{op.get('id')}' nicht gefunden")
                obj, container, key = hit
                if kind == "set":
                    obj.setdefault(op.get("field", "properties"), {})[op["property"]] = op["value"]
                elif kind == "unset":
                    obj.get(op.get("field", "properties"), {}).pop(op["property"], None)
                elif kind == "attr":
                    if op["key"] not in ATTR_KEYS:
                        raise RuiError(f"key '{op['key']}' nicht erlaubt, nur {sorted(ATTR_KEYS)}")
                    if op.get("value") is None:
                        obj.pop(op["key"], None)
                    else:
                        obj[op["key"]] = op["value"]
                elif kind == "remove":
                    del container[key]
                else:
                    container[key] = op["node"]
            elif kind == "add":
                hit = _find_by_id(doc, op.get("parent"))
                if not hit:
                    raise RuiError(f"parent '{op.get('parent')}' nicht gefunden")
                obj = hit[0]
                field = op.get("field") or ("rules" if "selector" in op["node"] else "children")
                lst = obj.setdefault(field, [])
                idx = op.get("index")
                lst.insert(len(lst) if idx is None else idx, op["node"])
            elif kind == "json":
                cont, last = _pointer(doc, op["pointer"], create=True)
                if last is None:
                    raise RuiError("pointer darf nicht leer sein")
                if isinstance(cont, list):
                    if last == "-":
                        cont.append(op["value"])
                    elif op.get("value") is None:
                        del cont[int(last)]
                    else:
                        cont[int(last)] = op["value"]
                elif op.get("value") is None:
                    cont.pop(last, None)
                else:
                    cont[last] = op["value"]
            else:
                raise RuiError(f"unbekannte op '{kind}'")
        except (KeyError, IndexError, ValueError, TypeError) as e:
            raise RuiError(f"op {i} ({kind}): {e!r}. Nichts gespeichert.")
        except RuiError as e:
            raise RuiError(f"op {i} ({kind}): {e}. Nichts gespeichert.")
        done.append(kind)
    _write_atomic(p, json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    return {"path": rel(p), "applied": done, **validate(rel(p))}
