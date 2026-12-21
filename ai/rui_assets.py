"""Asset-Pipeline (Issue #12): vom Prompt oder der Datei bis zur geladenen rbxassetid.

  status(dok[, into])          Tabelle je Asset: Datei, Hash, hochgeladen, Pruefstatus, Groesse
  generate(dok, yes=False)     Bilder fuer Assets mit prompt und ohne Datei erzeugen (ohne yes nur Plan + Kosten)
  postprocess(png)             transparenten Rand weg, hoechstens 1024 px, Groesse zurueck
  suggest_slice(png)           9-Slice-Vorschlag: gleichfoermigen Mittelteil suchen
  upload(dok, into)            Open Cloud Upload, Sperrdatei rui.assets.lock.json im Spielprojekt
  refresh_moderation(into)     Pruefstatus bei Roblox abfragen und in die Sperrdatei schreiben
  asset_map(dok, root)         Asset-ID -> URI aus der Sperrdatei (fuer den Export)

Schluessel nur aus Umgebung oder .env.local (OPENAI_API_KEY, ROBLOX_API_KEY), nie im Dokument oder in der
Sperrdatei. Bild-Backend wie assets/tools/generate.py (SWISSUI_IMAGE_BACKEND: openai, local, manual).
"""
import datetime
import hashlib
import json
import mimetypes
import os
import sys
import time
import urllib.request
import uuid

import rui_core as core

TOOLS = os.path.join(core.ROOT, "assets", "tools")
LOCK_FILE = "rui.assets.lock.json"
GENERATED_DIR = os.path.join("assets", "generated")
MAX_SIDE = 1024
SAFE_SUFFIX = ("Game UI asset for Roblox, centered, transparent background, no text, no logos, "
               "no known characters or brands.")
OPEN_CLOUD = "https://apis.roblox.com/assets/v1"


def _tools():
    if TOOLS not in sys.path:
        sys.path.insert(0, TOOLS)
    import openai_images
    return openai_images


def setting(name):
    return _tools().read_setting(name)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _file_path(asset):
    f = (asset.get("source") or {}).get("file")
    if not f:
        return None
    return f if os.path.isabs(f) else os.path.join(core.ROOT, f)


# ---------------------------------------------------------------- Sperrdatei

def load_lock(root):
    p = os.path.join(root, LOCK_FILE)
    if not os.path.exists(p):
        return {"version": 1, "assets": {}}
    return core._load_json(p)


def save_lock(root, lock):
    lock["assets"] = dict(sorted(lock["assets"].items()))
    core._write_atomic(os.path.join(root, LOCK_FILE), json.dumps(lock, indent=2, ensure_ascii=False) + "\n")


def asset_map(doc, root):
    """Asset-ID -> URI ueber den Bild-Hash. Gibt (map, warnungen) zurueck."""
    lock = load_lock(root)["assets"]
    out, warns = {}, []
    for a in doc.get("assets", []):
        src = a.get("source") or {}
        if src.get("uri"):
            continue
        p = _file_path(a)
        sha = src.get("sha256") or (sha256_file(p) if p and os.path.exists(p) else None)
        e = lock.get(sha) if sha else None
        if not e:
            continue
        out[a["id"]] = e["uri"]
        state = e.get("moderation")
        if state == "Rejected":
            warns.append(f"W14 Asset {a['id']} ({e['uri']}) wurde von Roblox abgelehnt: bleibt im Spiel leer")
        elif state != "Approved":
            warns.append(f"W14 Asset {a['id']} ({e['uri']}) ist bei Roblox noch nicht geprueft ({state or 'unbekannt'}): "
                         "erscheint erst nach der Freigabe")
    return out, warns


# ---------------------------------------------------------------- Status

def status(path, into=None):
    p = core.resolve(path)
    doc = core._load_json(p)
    lock = load_lock(core.load_project(into)[0])["assets"] if into else {}
    rows = []
    for a in doc.get("assets", []):
        src = a.get("source") or {}
        fp = _file_path(a)
        row = {"id": a["id"], "kind": a["kind"], "uri": src.get("uri"), "file": src.get("file"),
               "prompt": bool(src.get("prompt")), "size": (a.get("size") or {}).get("value")}
        if fp:
            row["fileExists"] = os.path.exists(fp)
            if row["fileExists"]:
                sha = sha256_file(fp)
                row["hashOk"] = (src.get("sha256") == sha) if src.get("sha256") else None
                e = lock.get(sha)
                if e:
                    row["uploaded"] = e["uri"]
                    row["moderation"] = e.get("moderation")
        row["state"] = ("hochgeladen" if row.get("uri") or row.get("uploaded") else
                        "Datei bereit" if row.get("fileExists") else
                        "zu erzeugen" if row["prompt"] else "fehlt")
        rows.append(row)
    return {"path": core.rel(p), "assets": rows,
            "summary": {s: sum(1 for r in rows if r["state"] == s) for s in ("hochgeladen", "Datei bereit", "zu erzeugen", "fehlt")}}


# ---------------------------------------------------------------- Erzeugen

def _size_for(asset):
    v = (asset.get("size") or {}).get("value") or [1024, 1024]
    w, h = v
    if abs(w - h) < 0.2 * max(w, h):
        return "1024x1024"
    return "1536x1024" if w > h else "1024x1536"


def image_style(doc, path=None):
    """meta.imageStyle, sonst imageStyle der eingebundenen Design-Datei."""
    style = doc.get("meta", {}).get("imageStyle")
    if style or not doc.get("imports"):
        return style or ""
    merged, _ = core._design().resolve(doc, path)
    return (core._design().info_of(merged) or {}).get("imageStyle") or ""


def prompt_for(doc, asset, path=None):
    style = image_style(doc, path)
    subject = asset["source"]["prompt"]
    return " ".join(x for x in (style, f"Subject: {subject}.", SAFE_SUFFIX) if x)


def generate(path, yes=False, only=None, backend=None, max_usd=None):
    """Ohne yes: nur Plan mit Anzahl und Kostenschaetzung (jedes Bild kostet je nach Backend Geld)."""
    p = core.resolve(path)
    doc = core._load_json(p)
    todo = [a for a in doc.get("assets", [])
            if a["kind"] in ("image", "spritesheet") and (a.get("source") or {}).get("prompt")
            and not (_file_path(a) and os.path.exists(_file_path(a))) and not a["source"].get("uri")
            and (not only or a["id"] in only)]
    backend = backend or setting("SWISSUI_IMAGE_BACKEND") or "manual"
    oai = _tools()
    model = setting("OPENAI_IMAGE_MODEL") or oai.DEFAULT_MODEL
    plan = []
    for a in todo:
        size = _size_for(a)
        est = oai.estimate_usd(model, "high", size) if backend == "openai" else 0.0
        plan.append({"id": a["id"], "size": size, "prompt": prompt_for(doc, a, p), "usdEstimate": round(est, 3)})
    total = round(sum(x["usdEstimate"] for x in plan), 3)
    res = {"backend": backend, "count": len(plan), "usdEstimate": total, "plan": plan}
    if not plan:
        res["note"] = "Nichts zu erzeugen: jedes Asset mit Prompt hat schon eine Datei oder URI."
        return res
    if backend == "manual":
        res["note"] = ("Backend manual: Prompts oben in ChatGPT einfuegen und die Bilder unter den Dateinamen in "
                       "assets/generated/<dokument>/<id>.png ablegen, dann 'rui assets generate' erneut (setzt Hash und Groesse).")
        _adopt_manual(doc, p, todo)
        return res
    if not yes:
        res["note"] = f"{len(plan)} Bild(er), geschaetzt {total} USD. Zum Erzeugen mit --yes wiederholen."
        return res
    out_dir = os.path.join(core.ROOT, GENERATED_DIR, core.slug(doc["meta"]["name"]))
    os.makedirs(out_dir, exist_ok=True)
    budget = oai.Budget(float(max_usd or setting("OPENAI_MAX_USD") or 2))
    done = []
    for a, pl in zip(todo, plan):
        target = os.path.join(out_dir, a["id"] + ".png")
        if backend == "openai":
            raw, meta = oai.generate_image(pl["prompt"], model=model, size=pl["size"], quality="high",
                                           background="transparent", budget=budget, label=a["id"])
            by = f"openai:{model}"
        elif backend == "local":
            import local_images
            url, token = setting("SWISSUI_IMAGE_URL"), setting("SWISSUI_IMAGE_TOKEN")
            if not url or not token:
                raise core.RuiError("SWISSUI_IMAGE_URL und SWISSUI_IMAGE_TOKEN fehlen (image-server/README.md)")
            w, h = (int(x) for x in pl["size"].split("x"))
            raw, meta = local_images.request_local(url, token, {"prompt": local_images.local_prompt(pl["prompt"]),
                                                                 "model": "zimage", "width": w, "height": h, "remove_bg": True})
            by = "local"
        else:
            raise core.RuiError(f"Bild-Backend {backend} unbekannt (openai, local, manual)")
        with open(target, "wb") as f:
            f.write(raw)
        _finish(a, target, by)
        done.append(a["id"])
    core._write_atomic(p, json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    res.update({"generated": done, "note": f"{len(done)} Bild(er) erzeugt und im Dokument eingetragen."})
    return res


def _finish(asset, target, generated_by):
    info = postprocess(target)
    asset["source"] = {k: v for k, v in asset["source"].items() if k not in ("uri",)}
    asset["source"].update({"file": core.rel(target), "sha256": sha256_file(target), "generatedBy": generated_by})
    asset["size"] = {"$type": "Vector2", "value": [info["width"], info["height"]]}
    asset.setdefault("license", "Eigene Grafik, mit Bildgenerator erzeugt (" + generated_by + ")")
    if asset.get("kind") == "image" and "sliceCenter" not in asset and info.get("slice"):
        asset["sliceCenterSuggestion"] = info["slice"]


def _adopt_manual(doc, p, todo):
    """Uebernimmt von Hand abgelegte Bilder (Backend manual)."""
    out_dir = os.path.join(core.ROOT, GENERATED_DIR, core.slug(doc["meta"]["name"]))
    changed = False
    for a in todo:
        target = os.path.join(out_dir, a["id"] + ".png")
        if os.path.exists(target):
            _finish(a, target, "chatgpt-manuell")
            a.pop("sliceCenterSuggestion", None)
            changed = True
    if changed:
        core._write_atomic(p, json.dumps(doc, indent=2, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- Nachbearbeitung

def postprocess(path, max_side=MAX_SIDE):
    """Transparenten Rand abschneiden (2 px Luft), auf hoechstens max_side bringen. Schreibt die Datei neu."""
    from PIL import Image
    im = Image.open(path).convert("RGBA")
    box = im.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    if box and box != (0, 0, im.width, im.height):
        x0, y0, x1, y1 = box
        im = im.crop((max(0, x0 - 2), max(0, y0 - 2), min(im.width, x1 + 2), min(im.height, y1 + 2)))
    if max(im.size) > max_side:
        f = max_side / max(im.size)
        im = im.resize((max(1, round(im.width * f)), max(1, round(im.height * f))), Image.LANCZOS)
    im.save(path)
    return {"width": im.width, "height": im.height, "slice": suggest_slice(path)}


def suggest_slice(path, tol=6, min_inner=0.2):
    """9-Slice: groessten gleichfoermigen Mittelteil suchen. Zeilen/Spalten, die der mittleren Zeile/Spalte
    gleichen (Toleranz tol pro Kanal), bilden den streckbaren Bereich. Gibt Rect [x0, y0, x1, y1] oder None."""
    from PIL import Image
    im = Image.open(path).convert("RGBA")
    w, h = im.size
    if w < 12 or h < 12:
        return None
    px = im.load()

    def same_col(x, ref):
        return all(max(abs(a - b) for a, b in zip(px[x, y], px[ref, y])) <= tol for y in range(0, h, max(1, h // 64)))

    def same_row(y, ref):
        return all(max(abs(a - b) for a, b in zip(px[x, y], px[x, ref])) <= tol for x in range(0, w, max(1, w // 64)))

    def band(n, same):
        mid = n // 2
        lo = hi = mid
        while lo - 1 >= 0 and same(lo - 1, mid):
            lo -= 1
        while hi + 1 < n and same(hi + 1, mid):
            hi += 1
        return lo, hi

    x0, x1 = band(w, same_col)
    y0, y1 = band(h, same_row)
    if (x1 - x0 + 1) < min_inner * w or (y1 - y0 + 1) < min_inner * h:
        return None
    if x0 == 0 and y0 == 0 and x1 == w - 1 and y1 == h - 1:
        return None  # ganz gleichfoermig: kein Rahmen
    return {"$type": "Rect", "value": [x0, y0, x1 + 1, y1 + 1]}


# ---------------------------------------------------------------- Upload (Open Cloud)

def _multipart(fields, file_field, path):
    b = uuid.uuid4().hex
    parts = [f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode() for k, v in fields.items()]
    ctype = mimetypes.guess_type(path)[0] or "image/png"
    with open(path, "rb") as f:
        data = f.read()
    parts.append(f"--{b}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{os.path.basename(path)}\"\r\n"
                 f"Content-Type: {ctype}\r\n\r\n".encode() + data + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={b}"


def _creator():
    group = setting("ROBLOX_CREATOR_GROUP_ID")
    user = setting("ROBLOX_CREATOR_USER_ID")
    if group:
        return {"groupId": group}, f"group:{group}"
    if user:
        return {"userId": user}, f"user:{user}"
    raise core.RuiError("ROBLOX_CREATOR_USER_ID oder ROBLOX_CREATOR_GROUP_ID fehlt (Umgebung oder .env.local)")


def _key():
    key = setting("ROBLOX_API_KEY")
    if not key:
        raise core.RuiError("ROBLOX_API_KEY fehlt (Open-Cloud-Schluessel mit asset:read und asset:write, Umgebung oder .env.local)")
    return key


def upload_file(path, name, key=None, creator=None):
    """POST /assets/v1/assets (Decal), Operation abfragen bis die Asset-ID da ist. Gibt die Asset-ID zurueck."""
    key = key or _key()
    creator = creator or _creator()[0]
    req_json = {"assetType": "Decal", "displayName": name[:50], "description": "SwissUI-Studio",
                "creationContext": {"creator": creator}}
    body, ctype = _multipart({"request": json.dumps(req_json)}, "fileContent", path)
    req = urllib.request.Request(f"{OPEN_CLOUD}/assets", data=body, headers={"x-api-key": key, "Content-Type": ctype})
    with urllib.request.urlopen(req, timeout=120) as r:
        op = json.loads(r.read())
    op_path = op.get("path") or f"operations/{op.get('operationId')}"
    for _ in range(30):
        q = urllib.request.Request(f"{OPEN_CLOUD}/{op_path}", headers={"x-api-key": key})
        with urllib.request.urlopen(q, timeout=60) as r:
            st = json.loads(r.read())
        if st.get("done"):
            aid = (st.get("response") or {}).get("assetId")
            if not aid:
                raise core.RuiError(f"Upload ohne Asset-ID: {json.dumps(st)[:300]}")
            return str(aid)
        time.sleep(2)
    raise core.RuiError("Upload-Operation nicht fertig (Zeitlimit)")


def moderation_state(asset_id, key=None):
    """GET /assets/v1/assets/{id}: moderationResult.moderationState (Reviewing, Rejected, Approved)."""
    key = key or _key()
    q = urllib.request.Request(f"{OPEN_CLOUD}/assets/{asset_id}?readMask=moderationResult", headers={"x-api-key": key})
    with urllib.request.urlopen(q, timeout=60) as r:
        data = json.loads(r.read())
    return (data.get("moderationResult") or {}).get("moderationState") or "Unknown"


def upload(path, into, uploader=None, moderation=None):
    """Laedt jedes Bild mit Datei hoch, dessen Hash noch nicht in der Sperrdatei steht. Das Dokument bleibt
    unveraendert (zwischen Spielen uebertragbar); der Export liest die Sperrdatei als Asset-Zuordnung."""
    root, _ = core.load_project(into)
    p = core.resolve(path)
    doc = core._load_json(p)
    lock = load_lock(root)
    up = uploader or upload_file
    mod = moderation or moderation_state
    creator_label = None
    uploaded, skipped, missing = [], [], []
    for a in doc.get("assets", []):
        if a["kind"] not in ("image", "spritesheet") or (a.get("source") or {}).get("uri"):
            continue
        fp = _file_path(a)
        if not fp or not os.path.exists(fp):
            missing.append(a["id"])
            continue
        sha = sha256_file(fp)
        if sha in lock["assets"]:
            skipped.append(a["id"])
            continue
        if creator_label is None and uploader is None:
            creator, creator_label = _creator()
        aid = up(fp, f"{doc['meta']['name']}-{a['id']}")
        try:
            state = mod(aid)
        except Exception:
            state = "Unknown"
        lock["assets"][sha] = {"assetId": aid, "uri": f"rbxassetid://{aid}", "name": a["id"], "file": core.rel(fp),
                               "creator": creator_label or "test", "uploadedAt": datetime.date.today().isoformat(),
                               "moderation": state}
        uploaded.append(a["id"])
        save_lock(root, lock)  # nach jedem Bild, damit ein Abbruch nichts doppelt hochlaedt
    if not uploaded:
        save_lock(root, lock)
    return {"lock": core.rel(os.path.join(root, LOCK_FILE)), "uploaded": uploaded, "alreadyUploaded": skipped,
            "missingFile": missing}


def refresh_moderation(into, moderation=None):
    root, _ = core.load_project(into)
    lock = load_lock(root)
    mod = moderation or moderation_state
    changed = {}
    for sha, e in lock["assets"].items():
        if e.get("moderation") == "Approved":
            continue
        st = mod(e["assetId"])
        if st != e.get("moderation"):
            changed[e["name"]] = st
            e["moderation"] = st
    save_lock(root, lock)
    return {"changed": changed, "pending": [e["name"] for e in lock["assets"].values() if e.get("moderation") != "Approved"]}
