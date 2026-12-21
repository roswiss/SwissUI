"""Lokale Web-Bridge für native Dokumente. Änderungen verwenden die MCP-Transaktionen."""
import base64
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai"))
import rui_canvas as canvas  # noqa: E402
import rui_core as core  # noqa: E402
import canvas_activity  # noqa: E402

LIMIT = 8 * 1024 * 1024


class RequestError(Exception):
    def __init__(self, message, status=400, errors=None):
        self.response = {"ok": False, "error": message, "status": status}
        if errors:
            self.response["errors"] = errors
        super().__init__(message)


def check(condition, message, status=400):
    if not condition:
        raise RequestError(message, status)


def local_file(value):
    """Die Dokumentliste prüft Vite. Hier zusätzlich Verzeichnisse und Links prüfen."""
    check(isinstance(value, str), "Dokument-ID fehlt.")
    p = Path(value)
    editable = p.is_relative_to(ROOT / "documents")
    check(p.suffix == ".json" and (editable or p.is_relative_to(ROOT / "schema/examples"))
          and ".." not in p.parts and p.resolve() == p, "Dokument liegt ausserhalb des Editors.", 403)
    check(p.is_file(), "Dokument nicht gefunden.", 404)
    check(p.stat().st_size <= LIMIT, "Dokument zu gross.", 413)
    return p, editable


def check_import(p, source):
    check(isinstance(source, str) and source.endswith(".design.json") and not Path(source).anchor
          and (p.parent / source).resolve().is_relative_to(ROOT), "Design-Datei muss im Projekt liegen.", 403)


def check_asset_path(source):
    if "file" in source:
        file = source["file"]
        check(isinstance(file, str) and not Path(file).anchor and ".." not in Path(file).parts
              and (ROOT / file).resolve().is_relative_to(ROOT), "Bilddatei muss im Projekt liegen.", 403)


def document(p, raw):
    doc = json.loads(raw)
    check(isinstance(doc, dict) and doc.get("target") == "roblox" and "schemaVersion" in doc,
          "Kein natives SwissUI-Dokument.")
    for source in doc.get("imports", []):
        check_import(p, source)
    return doc


def resolve(p, doc):
    resolved, errors = core._design().resolve(doc, str(p))
    if errors:
        raise RequestError("Komponenten konnten nicht aufgelöst werden.", errors=errors)
    return resolved


def publish(folder, stem, suffix, raw, *, unique):
    """Nur fertige Dateien veröffentlichen. Zwei gleichzeitige Kopien nie überschreiben."""
    check(folder.resolve() == folder, "Zielverzeichnis ungültig.", 403)
    folder.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=folder, prefix=".canvas-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        for i in range(1, 10001):
            target = folder / (stem + (f"-{i}" if i > 1 else "") + suffix)
            try:
                if os.name == "nt":
                    os.rename(temp, target)  # Windows lehnt vorhandene Ziele ab
                else:
                    os.link(temp, target)  # POSIX-rename würde das Ziel ersetzen
                return target
            except FileExistsError:
                if not unique:
                    check(target.resolve() == target and target.is_file() and target.read_bytes() == raw,
                          "Andere Datei unter demselben Bildnamen.", 409)
                    return target
        raise RequestError("Kein freier Dateiname.", 409)
    finally:
        Path(temp).unlink(missing_ok=True)


def create(doc, name):
    check(isinstance(name, str) and 0 < len(name.strip()) <= 120 and name.isprintable(), "Ungültiger Name.")
    name = name.strip()
    stem = core.slug(name)
    if re.fullmatch(r"con|prn|aux|nul|com\d|lpt\d", stem):
        stem = "ui-" + stem
    doc.pop("imports", None)
    extensions = doc.get("extensions", {})
    extensions.pop("rui.design", None)  # Kopien enthalten eigene Styles und Ebenen.
    if not extensions:
        doc.pop("extensions", None)
    doc["$schema"] = "../schema/roblox-ui-document.schema.json"
    doc.setdefault("meta", {})["name"] = name
    folder = ROOT / "documents"
    validation = core.validate_document(doc, str(folder / (stem + ".json")))
    if not validation["ok"]:
        raise RequestError("Ungültige Kopie.", errors=validation["errors"])
    raw = (json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    check(len(raw) <= LIMIT, "Dokument zu gross.", 413)
    p = publish(folder, stem, ".json", raw, unique=True)
    return result(p, raw, doc, True, validation)


def image_asset(url):
    from PIL import Image
    check(isinstance(url, str), "Bild fehlt.")
    header, _, payload = url.partition(",")
    fmt = {"data:image/png;base64": "PNG", "data:image/jpeg;base64": "JPEG",
           "data:image/webp;base64": "WEBP"}.get(header)
    check(fmt, "Nur PNG, JPEG oder WebP ist möglich.")
    data = base64.b64decode(payload, validate=True)
    check(len(data) <= LIMIT, "Bild grösser als 8 MiB.", 413)
    try:
        with Image.open(io.BytesIO(data), formats=[fmt]) as image:
            w, h = image.size
            check(max(w, h) <= 8192 and w * h <= 24_000_000, "Zu viele Bildpixel.", 413)
            check(not getattr(image, "is_animated", False), "Nur einzelne Bilder sind möglich.")
            image.verify()
        with Image.open(io.BytesIO(data), formats=[fmt]) as image:
            image.load()
    except (OSError, Image.DecompressionBombError, SyntaxError) as e:
        raise RequestError("Ungültiges oder beschädigtes Bild.") from e
    digest = canvas.digest(data)
    file = publish(ROOT / "assets/canvas", digest, "." + fmt.lower(), data, unique=False)
    return {"ok": True, "asset": {"id": "image-" + digest[:24], "kind": "image",
                                  "size": {"$type": "Vector2", "value": [w, h]},
                                  "source": {"file": file.relative_to(ROOT).as_posix(), "sha256": digest}}}


def result(p, raw, doc, editable, report, page_id="main"):
    revision = canvas.digest(raw)
    check(report.get("revision", revision) == revision, "Dokument inzwischen geändert. Neu laden.", 409)
    pages = canvas.workbook.catalogue(doc)
    if page_id not in {v["id"] for v in pages}:
        page_id = "main"
    project_name = doc["meta"]["name"]
    doc = canvas.workbook.standalone(doc, page_id)
    for source in doc.get("imports", []):
        check_import(p, source)
    return {"ok": True, "id": str(p), "path": p.relative_to(ROOT).as_posix(), "editable": editable,
            "pageId": page_id, "pages": pages, "projectName": project_name,
            "activity": canvas_activity.read(p) if editable else [],
            "revision": revision, "document": doc, "resolved": resolve(p, doc),
            **{k: report[k] for k in ("warnings", "previous") if k in report}}


def export_png(request, doc):
    w, h = request.get("width"), request.get("height")
    check(all(type(n) is int and 1 <= n <= 4096 for n in (w, h)), "Bildgrösse muss 1–4096 px betragen.")
    theme = request.get("theme")
    check(theme is None or (isinstance(theme, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", theme)),
          "Ungültiges Theme.")
    device = f"{w}x{h}" + ("-touch" if request.get("touch") is True else "")
    # Übernehme exakt die geprüfte Revision. Kein nachträgliches Lesen des Live-Dokuments.
    for asset in doc.get("assets", []):
        source = asset.get("source", {})
        check_asset_path(source)
        if not re.match(r"^data:image/(png|jpeg|webp);base64,", source.get("preview", "")):
            source.pop("preview", None)
    folder = Path(core.OUT_DIR) / "tmp"
    check(folder.resolve() == folder, "Ungültiges Exportverzeichnis.", 403)
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix="canvas-") as temp:
        file = Path(temp) / "canvas.json"
        file.write_text(json.dumps(doc, allow_nan=False), encoding="utf8")
        shot = core.render(str(file), devices=[device], theme=theme, out_dir=temp, transparent=True)["images"][0]
        if shot.get("errors"):
            raise RequestError("PNG-Export fehlgeschlagen.", 503, shot["errors"])
        return {"ok": True, "dataUrl": "data:image/png;base64," + core.image_b64(shot["out"])}


def handle(request):
    action = request["action"]
    if action == "fig":
        import canvas_fig
        return canvas_fig.web(request)
    if action == "asset":
        return image_asset(request.get("dataUrl"))
    if action == "new":
        doc = json.loads((Path(core.TEMPLATES_DIR) / "canvas.json").read_bytes())
        return create(doc, request.get("name", "Canvas"))
    p, editable = local_file(request.get("id"))
    raw = p.read_bytes()
    doc = document(p, raw)
    page_id = request.get("pageId", "main")
    if action == "animation":
        import canvas_animation
        check(editable and request.get("revision")==canvas.digest(raw), "Aktuelle eigene Datei benötigt",409)
        args={k:request[k] for k in ("revision","name","clip","plan","confirmUpload") if k in request}
        args.update(path=str(p),id=request["layer"],pageId=page_id,action=request.get("operation","export"))
        return {"ok":True,"animation":canvas_animation.run(args,web=True)}
    if action == "model":
        import canvas_model
        check(editable and request.get("revision") == canvas.digest(raw), "Aktuelle eigene Datei benötigt", 409)
        if "mapRole" in request:
            patch=canvas_model.map_patch(request["mapRole"],request["name"],base64.b64decode(request["data"],validate=True))
            return {"ok":True,"materialMaps":patch}
        parts=[(f["name"],base64.b64decode(f["data"],validate=True)) for f in request.get("files",[])]
        value,stats=canvas_model.convert(request["name"],base64.b64decode(request["data"],validate=True),
                                         files=parts,texture=request.get("texture"),pbr=request.get("pbr"))
        return {"ok":True,"model":value,"stats":stats}
    if action == "critic":
        import rui_review
        check(request.get("revision") == canvas.digest(raw), "Seite geändert. Bitte erneut öffnen.", 409)
        report,_ = rui_review.dispatch("rui_critic", {"path": str(p), "pageId":page_id,
            "revision":request["revision"], "devices": ["desktop","phone","390x844-touch"],
            "images":False, "apply":False}, "Studio")
        return {"ok":report["ok"], "critic":report}
    if action == "deploy":
        import canvas_delivery
        check(request.get("revision") == canvas.digest(raw), "Seite geändert. Bitte erneut öffnen.", 409)
        operation = request.get("operation", "check")
        check(editable or operation not in ("import", "upload", "assetPlan"), "Beispiel zuerst kopieren.", 403)
        args = {k: request[k] for k in ("mode", "scale", "assetMap", "revision", "session", "localPreview", "previewState", "plan", "confirmUpload") if k in request}
        args.update(path=str(p), action=operation, pageId=page_id,
                    verify=operation=="import" and request.get("verify") is not False)
        return {"ok": True, "delivery": canvas_delivery.deliver(args, web=True)}
    if action == "project":
        return {"ok": True, "document": doc}
    if action == "history":
        check(editable, "Schreibgeschütztes Dokument.", 403)
        history = canvas.history({"path":str(p),"action":"list"})
        return {"ok": True, **history}
    if action == "open":
        return result(p, raw, doc, editable, {}, page_id)
    if action in ("copy","png"):
        doc = canvas.workbook.standalone(doc, page_id)
        for source in doc.get("imports", []):
            check_import(p, source)
    if action == "copy":
        name = request.get("name", doc.get("meta", {}).get("name", p.stem) + " Kopie")
        return create(resolve(p, doc), name)
    check(action in ("save", "restore", "png"), "Unbekannte Aktion.")
    check(editable or action == "png", "Beispiel zuerst kopieren.", 403)
    revision = request.get("revision")
    check(isinstance(revision, str) and revision, "Aktuelle Revision fehlt.")
    if action!="save" or not request.get("merge"):
        check(canvas.digest(raw) == revision, "Neuere Version vorhanden. Zuerst erneut laden.", 409)
    if action == "png":
        return export_png(request, resolve(p, doc))
    args = {"path": str(p), "revision": revision,"pageId":page_id}
    try:
        if action == "save":
            ops = request.get("ops")
            check(isinstance(ops, list), "Operationen fehlen.")
            for op in ops:
                if isinstance(op, dict) and op.get("op") == "import":
                    check_import(p, op.get("file"))
                if isinstance(op, dict) and op.get("op") == "asset":
                    source = op.get("value", {}).get("source", {})
                    check_asset_path(source)
                    check("preview" not in source or re.match(r"^data:image/(png|jpeg|webp);base64,", source["preview"]),
                          "Nur eingebettete Vorschaubilder erlaubt.", 403)
            updates = {**args, "ops": ops, "merge":request.get("merge") is True,
                       "dryRun":request.get("dryRun") is True}
            try:
                report = canvas.transaction(updates, max_bytes=LIMIT)
            except core.RuiError:
                if not updates["merge"] or not p.exists() or p.read_bytes()==raw:
                    raise
                # A second editor finished while validation ran. Retry once with the
                # original base revision. The transaction still checks every target.
                report = canvas.transaction(updates, max_bytes=LIMIT)
            if not report["ok"]:
                raise RequestError("Änderungen ungültig.", errors=report["errors"])
            if updates["dryRun"]:
                return report
        else:
            version = request.get("version")
            check(isinstance(version, str) and re.fullmatch("[0-9a-f]{64}", version), "Ungültige Versions-ID.")
            source = canvas.snapshots(p) / version
            check(source.is_file() and source.resolve() == source, "Version nicht gefunden.", 404)
            check(source.stat().st_size <= LIMIT, "Dokument zu gross.", 413)
            document(p, source.read_bytes())
            report = canvas.history({**args, "action": "restore", "version": version})
    except core.RuiError as error:
        if not p.exists() or p.read_bytes() != raw or canvas.digest(raw) != revision:
            raise RequestError("Neuere Version vorhanden. Zuerst erneut laden.", 409) from error
        raise
    raw = p.read_bytes()
    return result(p, raw, document(p, raw), True, report, report.get("pageId",page_id))


if __name__ == "__main__":
    try:
        response = handle(json.load(sys.stdin))
        print(json.dumps(response, ensure_ascii=False, allow_nan=False))
    except RequestError as error:
        print(json.dumps(error.response))
    except (core.RuiError, ValueError, TypeError, AttributeError, KeyError, IndexError, RecursionError) as error:
        print(json.dumps({"ok": False, "error": str(error)[:500], "status": 400}))
    except OSError:
        print(json.dumps({"ok": False, "error": "Lokaler Dateizugriff fehlgeschlagen.", "status": 503}))
