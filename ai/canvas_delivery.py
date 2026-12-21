"""Deliver one saved SwissUI page through the same projection for web and MCP."""
import base64
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED

import canvas_workbook as book
import rui_canvas as canvas
import rui_core as core

TOOLS = [canvas.tool("deploy", "Canvas-Seite prüfen, als ZIP mit Instanzen und React Luau exportieren, in einer leeren Studio-Test-Place anzeigen und messen. Zuerst check, dann revision und studio.session als session mitsenden. assetPlan prüft vorhandene IDs ohne Upload. Nur nach ausdrücklicher Freigabe des Kontos und der Bilder mit upload, plan und confirmUpload dauerhaft hochladen. Lokale Testbilder mit localPreview.",
                     {"path": canvas.S, "pageId": canvas.S, "revision": canvas.S,
                      "action": {"enum": ["check", "export", "import", "compare", "assetPlan", "upload"]},
                      "plan": {"type":"string","description":"Unveränderter Prüfschlüssel aus upload.plan von assetPlan."},
                      "confirmUpload": {"type":"boolean","description":"Nur nach ausdrücklicher Zustimmung zum dauerhaften Upload auf das angezeigte Studio-Konto."},
                      "mode": {"enum": ["native", "hybrid"]},
                      "previewState": {"type":"object", "description":"Nur für Tests. Lokale Zustände aus stateOptions von check wählen, etwa ein Untermenü. Die Quelldatei bleibt unverändert."},
                      "studioCapture": {"type":"string", "description":"Optional bei compare. Pfad zum aktuellen Studio-Viewport als PNG oder JPEG für den separaten Pixelvergleich."},
                      "localPreview": {"type":"boolean","description":"Nur zur Sichtprüfung in einer leeren Test-Place. Fehlende IDs durch flüchtige Studio-Bilder ersetzen. Kein Upload, keine Veröffentlichung."},
                      "session": {"type":"string","description":"Studio-Sitzung aus check übernehmen, um bei einem Fensterwechsel abzubrechen."},
                      "verify": {"type":"boolean","description":"Nach erfolgreichem Import sofort Messwerte mit der lokalen Vorschau vergleichen."},
                      "scale": {"type": "integer", "minimum": 1, "maximum": 4},
                      "assetMap": {"type": "object", "additionalProperties": canvas.S},
                      "into": {"type":"string","description":"Optional freigegebenes Spielprojekt. Nur bestehende Bild-IDs aus dessen rui.assets.lock.json lesen."}},
                     ["path", "action"])]


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2).encode()


def _validate(doc, path):
    report = core.validate_document(doc, str(path))
    canvas.require(report["ok"], " · ".join(map(str, report["errors"][:4])))
    return report


def _safe_image(file):
    path = Path(core.ROOT) / file
    canvas.require(not Path(file).anchor and ".." not in Path(file).parts
                   and path.resolve().is_relative_to(Path(core.ROOT).resolve())
                   and path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif"),
                   "Nur lokale Bilddateien aus dem Projekt sind zulässig.")
    return path


def _references(value):
    if isinstance(value, list):
        for item in value:
            yield from _references(item)
    if isinstance(value, dict):
        if value.get("$type") == "Content" and "asset" in value:
            yield value["asset"]
        for item in value.values():
            yield from _references(item)


def _assets(doc, mapping, lock, saved=None):
    import rui_assets
    canvas.require(isinstance(mapping, dict), "Asset-Zuordnung als Objekt angeben.")
    required = set(_references(doc))
    items, total = [], 0
    for asset in doc.get("assets", []):
        key, source = asset["id"], asset["source"]
        if "file" not in source or key not in required:
            continue
        file = source["file"]
        image = _safe_image(file)
        digest = None
        if image.is_file():
            total += image.stat().st_size
            canvas.require(total <= 96 * 1024 * 1024, "Bilder im Paket überschreiten 96 MiB.")
            digest = rui_assets.sha256_file(image)
        locked = lock.get(digest, {})
        uri = ""
        value = mapping.get(key, locked.get("uri", "") if locked.get("moderation") == "Approved"
                            else (saved or {}).get(digest, ""))
        if value != "":
            canvas.require(isinstance(value, str) and re.fullmatch(r"(?:rbxassetid://)?[1-9][0-9]{0,19}", value),
                           f"Ungültige Roblox-ID für {key}")
            uri = "rbxassetid://" + value.split("/")[-1]
            asset["source"] = {"uri": uri}
        items.append({"id": key, "file": file, "exists": digest is not None, "sha256":digest, "uri": uri})
    canvas.require(not set(mapping).difference(x["id"] for x in items), "Unbekannte oder unbenutzte Asset-ID.")
    return items


def _studio(target):
    status = core.studio_status()
    plugin = status["plugin"] if status["online"] else {}
    imported = plugin.get("imported") or {}
    match = bool(imported.get("id")) and Path(imported["id"]) == target
    capabilities = plugin.get("capabilities") or {}
    reason = ""
    if not status["online"]:
        reason = "Studio mit dem SwissUI-Plugin öffnen und die lokale Verbindung erlauben."
    elif plugin.get("playing") is not False:
        reason = "Den Play-Modus in Studio beenden."
    elif plugin.get("placeId") != 0 or plugin.get("aiAllowed") is not True:
        reason = "Für den Direktimport eine leere, ungespeicherte Test-Place öffnen."
    elif not all(capabilities.get(k) for k in ("incrementalImport","localEditProtection","pageSnapshots","versionedImport")):
        reason = "Das SwissUI-Plugin für inkrementelle Updates aktualisieren."
    return {"online": bool(status["online"]), "place": plugin.get("placeName"), "version": plugin.get("version"),
            "session":plugin.get("session"), "localImages":capabilities.get("localImages") is True,
            "stateDeltas":capabilities.get("stateDeltas") is True,"studioFx":capabilities.get("studioFx") is True,
            "modelPbr":capabilities.get("modelPbr") is True,
            "modelRig":capabilities.get("modelRig") is True,
            "sameTarget": match, "revision": imported.get("revision") if match else None,
            "lastUpdate": imported.get("lastUpdate") if match else None,
            "liveSync": bool(plugin.get("liveSync")), "reason": reason}


def _package(doc, path, report):
    # React also needs the canvas stacking default. The shared Luau importer
    # applies it to the live view, but React mounts its own ScreenGuis.
    doc = deepcopy(doc)
    for screen in doc.get("screens") or [doc["root"]]:
        if screen.get("className") == "ScreenGui":
            screen.setdefault("properties", {}).setdefault(
                "ZIndexBehavior", {"$type": "Enum", "enum": "ZIndexBehavior", "value": "Sibling"})
    data = BytesIO()
    name = core.slug(doc.get("meta", {}).get("name") or path.stem)
    package = name + "-" + report["pageId"] + ".zip"
    exporter = core._exporter()
    try:
        module, files, warnings = exporter.export_document(doc, core._registry(), core._load_json(core.SCHEMA),
                                                           doc_path=str(path), debug_ids=True)
    except exporter.ExportError as error:
        report["warnings"].append("React Luau nicht verfügbar. " + str(error))
        files, warnings, module = {}, [], None
    report["warnings"].extend(warnings)
    report["reactModule"] = module
    script = core.instances_script(doc, name)
    with ZipFile(data, "w", compression=ZIP_DEFLATED) as z:
        z.writestr("instances.luau", script)
        z.writestr("document.json", _json(doc))
        z.writestr("asset-map.json", _json({i["id"]: i["uri"] for i in report["assets"]}))
        for file, body in files.items():
            canvas.require(not Path(file).anchor and ".." not in Path(file).parts, "Ungültiger Modulpfad")
            z.writestr("react-luau/" + module + "/" + file.replace("\\", "/"), body)
        for file, digest in sorted({i["file"]:i["sha256"] for i in report["assets"] if i["exists"]}.items()):
            image = _safe_image(file)
            pixels = image.read_bytes()
            canvas.require(sha256(pixels).hexdigest() == digest, "Bild während des Exports geändert.")
            z.writestr(Path(file).as_posix(), pixels)
        z.writestr("report.json", _json({k: v for k, v in report.items() if k != "studio"}))
        notes = ["instances.luau in der Befehlszeile einer leeren Roblox Studio Test-Place ausführen. FX starten im Play-Modus. Für die Navigation den React-Export nutzen."]
        if report.get("missing"):
            notes.append("Für folgende Bilder fehlen Roblox-IDs und die Flächen bleiben leer. "
                         + ", ".join(report["missing"]) + "\nIm Canvas unter Roblox die IDs prüfen, "
                         "fehlende Bilder zuordnen und erneut exportieren.")
        elif report["assets"]:
            notes.append("Alle Bild-IDs sind eingetragen. Die Zuordnungen stehen in asset-map.json.")
        if module and files:
            notes.append(f"Für die interaktive Ansicht das Modul react-luau/{module} mit seinen Kindern "
                         "in ReplicatedStorage einbinden. React und ReactRoblox unter ReplicatedStorage.Packages "
                         "bereitstellen. In einem LocalScript in StarterPlayerScripts aufrufen\n\n"
                         f'local ui = require(game:GetService("ReplicatedStorage"):WaitForChild("{module}"))\n'
                         'ui.preload()\n'
                         'local handle = ui.mount(game:GetService("Players").LocalPlayer:WaitForChild("PlayerGui"))\n\n'
                         "Keine statische Kopie gleichzeitig anzeigen. Externe Daten und Spielaktionen separat anbinden.")
        notes.append("report.json enthält die Exporthinweise.")
        z.writestr("LIESMICH.txt", "\n\n".join(notes) + "\n")
    return package, data.getvalue(), {"script":script, "react":{"ok":bool(files), "module":module, "files":files,
                                                                "log":"\n".join(map(str,report["warnings"]))}}


def _preview_state(doc, selected):
    """Restrict previews to local primitive values already declared by the design."""
    variables = doc.get("state", {}).get("variables", {})
    choices = {}
    for act in doc.get("actions", []):
        name = act.get("variable")
        var = variables.get(name, {})
        if var.get("source", "local") != "local" or act.get("kind") not in ("setState", "toggleState"):
            continue
        default = var.get("mock", var.get("default"))
        value = act.get("value") if act["kind"] == "setState" else not default
        if type(default) not in (bool, str, int, float) or type(value) is not type(default):
            continue
        values = choices.setdefault(name, [default])
        if value not in values:
            values.append(value)
    canvas.require(isinstance(selected, dict), "Lokale Vorschauwerte als Objekt angeben.")
    for name, value in selected.items():
        canvas.require(name in choices and type(value) is type(choices[name][0]) and value in choices[name],
                       f"Ungültiger Vorschauwert für {name}. Zuerst stateOptions prüfen.")
        variables[name].pop("mock", None)
        variables[name]["default"] = value
    return {k: v for k, v in choices.items() if len(v) > 1}


def deliver(args, *, web=False):
    action, mode = args["action"], args.get("mode", "native")
    canvas.require(not args.get("studioCapture") or action == "compare" and not web,
                   "Studio-Aufnahme nur beim MCP-Vergleich angeben.")
    canvas.require(action in ("check", "export", "import", "compare", "assetPlan", "upload") and mode in ("native", "hybrid"),
                   "Ungültige Studio-Aktion oder Ausgabeart.")
    path = Path(core.resolve(args["path"]))
    raw = path.read_bytes()
    revision = canvas.digest(raw)
    canvas.require(args.get("revision", revision if action == "check" else None) == revision,
                   "Die Revision hat sich geändert. Bitte zuerst die aktuelle Seite prüfen.")
    project = json.loads(raw)
    page_id = book.key(args.get("pageId", "main"))
    source = book.standalone(project, page_id)
    for imp in source.get("imports", []):
        canvas.require(imp.endswith(".design.json") and not Path(imp).anchor
                       and (path.parent / imp).resolve().is_relative_to(Path(core.ROOT).resolve()),
                       "Design-Import ausserhalb des Projekts.")
    _validate(source, path)
    doc, errors = core._design().resolve(deepcopy(source), str(path))
    canvas.require(not errors, str(errors))
    doc.pop("imports", None)
    doc.get("extensions",{}).pop("swissui.localPreview",None)
    selected = args.get("previewState", {})
    canvas.require(not selected or action != "export", "Vorschauwerte gehören nicht ins Exportpaket.")
    choices = _preview_state(doc, selected)
    key = sha256((os.path.normcase(str(path)) + "\0" + page_id).encode()).hexdigest()[:24]
    folder = Path(core.OUT_DIR) / "studio" / key
    baking = {"baked": [], "skipped": [], "files": [], "warnings": []}
    if mode == "hybrid":
        from canvas_bake import bake
        doc, baking = bake(doc, folder / "assets", scale=args.get("scale", 1))
    reasons = {k: v.get("nativeReasons") or ["Verlauf vereinfacht"] for k, v in
               canvas.canvas_meta(doc, "paints").items() if v.get("nativeApproximation")}
    reasons.update(canvas.canvas_paints.approximations(doc, reasons))
    # Preview exactly the native paint properties, with local images as stand-ins for their uploaded IDs.
    for prop in ("stacks", "paints"):
        doc.get("extensions", {}).get(canvas.CANVAS, {}).pop(prop, None)
    preview = deepcopy(doc)
    mapping = args.get("assetMap", {})
    lock = {}
    if args.get("into") and not web:
        import rui_assets
        root, _ = core.load_project(args["into"])
        lock = rui_assets.load_lock(root)["assets"]
    import studio_assets
    upload = None
    if action in ("assetPlan","upload"):
        canvas.require(not args.get("into"), "Für das angemeldete Studio-Konto keinen Spielprojektpfad angeben.")
        canvas.require(not selected and not args.get("localPreview"), "Upload nur für die unveränderte Startansicht.")
        canvas.require(path.read_bytes() == raw, "Seite vor dem Upload geändert.")
        items = _assets(deepcopy(doc),mapping,lock)
        upload = studio_assets.process(args,revision,key,items,_safe_image)
    assets = _assets(doc, mapping, lock, {} if args.get("into") else studio_assets.saved(key))
    missing = [a["id"] for a in assets if not a["uri"]]
    check = _validate(doc, path)
    local = args.get("localPreview") is True and bool(missing)
    manifest, hints = {}, []
    if local:
        canvas.require(action != "export","Für das ZIP localPreview ausschalten. Lokale Studio-Bilder sind flüchtig.")
        import studio_preview
        manifest,hints=studio_preview.prepare(doc,assets,_safe_image,write=action=="import")
    derived = (local or (bool(choices) and "previewState" in args) or source is not project
               or any(a["uri"] for a in assets) or bool(baking["baked"]))
    target = Path(core.STUDIO_DIR) / "pages" / (key + ".json") if derived else path
    data = _json(doc) if derived else raw
    target_revision = canvas.digest(data)
    studio = _studio(target)
    if args.get("session") and action in ("import","compare"):
        canvas.require(studio["session"]==args["session"],"Andere Studio-Sitzung. Erneut prüfen.")
    pin = {"session":studio["session"]} if studio["session"] else {}
    if local and not studio["reason"] and not studio["localImages"]:
        studio["reason"] = "Für lokale Bilder SwissUI-Plugin 0.2.1 oder neuer verwenden."
    if canvas.canvas_meta(source, "fx"):
        if not studio["reason"] and not studio["studioFx"]:
            studio["reason"] = "Für Studio-FX das SwissUI-Plugin 0.2.3 oder neuer laden."
        meshes=[fx["model"]["mesh"] for fx in canvas.canvas_meta(source,"fx").values() if fx.get("model",{}).get("mesh")]
        if any(fx.get("model",{}).get("animationId") for fx in canvas.canvas_meta(source,"fx").values()):
            if not studio["reason"] and not studio["modelPbr"]:
                studio["reason"]="Für AnimationId das SwissUI-Plugin 0.2.5 oder neuer laden."
            hints.append("Der Roblox Animator benötigt Zugriff auf die Animation. Eingebettete Posen bleiben als Ersatz verfügbar.")
        if any("pbr" in m for m in meshes):
            if not studio["reason"] and not studio["modelPbr"]:
                studio["reason"]="Für PBR das SwissUI-Plugin 0.2.5 oder neuer laden."
            hints.append("PBR verwendet SurfaceAppearance und lokale EditableImages. AO wird in die Farbkarte eingerechnet.")
        if any("rig" in m or "texture" in m for m in meshes):
            if not studio["reason"] and not studio["modelRig"]:
                studio["reason"]="Für animierte oder texturierte Modelle das SwissUI-Plugin 0.2.4 oder neuer laden."
            hints.append("Rig-Animationen und UV-Texturen benötigen EditableMesh und für Bilder zusätzlich EditableImage. Die Ersatzgeometrie ist statisch.")
        hints.append("Studio-FX laufen auf dem Client. Glas nutzt Lichtverläufe statt Hintergrundunschärfe. Für eigene Meshes und prozedurale Texturen die Roblox-Mesh- und Bild-APIs prüfen.")
    usable = bool(not studio["reason"] and (not missing or local))
    report = {"ok": True, "action": action, "mode": mode, "pageId": page_id, "revision": revision,
              "name": doc.get("meta", {}).get("name", path.stem), "assets": assets, "missing": missing,
              "approximations": reasons, "baked": baking["baked"], "skipped": baking["skipped"],
              "warnings": check["warnings"] + baking["warnings"] + hints, "studio": studio, "snapshot": derived,
              "stateOptions": choices, "previewState": selected,
              "upload": upload,
              "localPreview":local,"localImages":manifest, "canImport": usable,
              "canCompare": usable and studio["revision"] == target_revision}
    canvas.require(path.read_bytes() == raw, "Seite während der Prüfung geändert. Erneut prüfen.")
    if action == "export":
        filename, data, bundle = _package(doc, path, report)
        report.update(filename=filename, bytes=len(data))
        if web:
            report.update(zip=base64.b64encode(data).decode(), bundle=bundle)
        else:
            destination = folder / sha256(data).hexdigest()[:16] / filename
            canvas.atomic(destination, data)
            report["file"] = core.rel(str(destination))
    elif action in ("import", "compare"):
        canvas.require(not missing or local, "Roblox-IDs fehlen für " + ", ".join(missing))
        canvas.require(not studio["reason"], studio["reason"])
        if action == "import":
            if derived:
                canvas.require(len(data) <= 8 * 1024 * 1024, "Studio-Seite zu gross.")
                if not target.exists() or target.read_bytes() != data:
                    canvas.atomic(target, data)
            report["result"] = core.studio("import", str(target), expected_revision=target_revision, **pin)
            report["canCompare"] = True
            studio.update(sameTarget=True, revision=target_revision, lastUpdate=report["result"].get("update"))
        if action == "compare":
            canvas.require(studio["sameTarget"], "Die ausgewählte Seite ist nicht in Studio geöffnet.")
            canvas.require(report["canCompare"] and target.is_file() and target.read_bytes() == data,
                           "Die Studio-Ausgabe ist veraltet. Seite mit den aktuellen Einstellungen senden.")
        if action == "compare" or args.get("verify") is True:
            from canvas_parity import compare
            try:
                measurement = core.studio("measure", expected_revision=target_revision, **pin)
                canvas.require(measurement.get("revision") == target_revision, "Messung gehört zu einer anderen Revision.")
                comparison = compare(preview, {**measurement, "expectedTargetId": str(target)})
            except (core.RuiError, OSError) as error:
                if action == "compare":
                    raise
                comparison = {"ok":False,"status":"unavailable","reason":str(error),
                              "compared":0,"differenceCount":0,"differences":[]}
            report["comparison"] = comparison
            if args.get("studioCapture"):
                from canvas_parity import pixel_report
                canvas.require(comparison.get("image"), "Browser-Vergleichsbild fehlt.")
                report["pixels"] = pixel_report(comparison["image"], args["studioCapture"])
            if web and comparison.get("image"):
                image = Path(core.resolve(comparison["image"]))
                report["comparisonImage"] = "data:image/png;base64," + base64.b64encode(image.read_bytes()).decode()
    if web:
        report["preview"] = preview
    return report


def dispatch(name, args):
    return deliver(args)
