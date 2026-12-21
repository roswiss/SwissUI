"""Lokale, versionsgebundene Prüfläufe. Der Index verweist nur auf eigene PNGs."""
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path

import rui_canvas as canvas
import rui_core as core
from rui_canvas import require, tool, S, B


TOOLS = [tool("evidence", "Prüfläufe von Audit, Vergleich, Korrektur, Menütest und Breitentest. "
              "list zeigt letzte Läufe, open die Messwerte und Übersicht, validate prüft Daten und Bilder. "
              "Optional image als nullbasierter Index der PNG-Datei für ein Original.",
              {"action":{"enum":["list","open","validate"],"type":"string"}, "runId":S,
               "path":S, "images":B, "image":{"type":"integer","minimum":0}}, ["action"])]


def root():
    return Path(core.resolve(os.path.join(core.OUT_DIR,"evidence"),False))


def checksum(p):
    path = Path(core.resolve(str(p), False))
    if not path.is_file():
        return None
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for chunk in iter(lambda:stream.read(256*1024),b""):
            digest.update(chunk)
        return digest.hexdigest()


def dependencies(doc, path, refs):
    files = [Path(path).parent/j for j in doc.get("imports",[])]
    for file in files:
        core.resolve(str(file))
    resolved, errors = core._design().resolve(doc, str(path))
    require(not errors,str(errors))
    for item in resolved.get("assets",[]):
        file = item.get("source",{}).get("file")
        if file:
            files.append(Path(file))
    files.extend(Path(file) for file in refs)
    return {core.rel(core.resolve(str(p),False)):checksum(p) for p in files}


def changed(deps):
    return [file for file,sha in deps.items() if checksum(file)!=sha]


def overview(folder, entries):
    from PIL import Image, ImageDraw
    from rui_visual import _font
    # Feste Zellen halten den Speicherbedarf auch bei schmalen Hochformaten klein.
    cols = min(3,len(entries))
    thumb = Image.new("RGB",(cols*352+16,((len(entries)+cols-1)//cols)*250+20),"#0a1423")
    draw = ImageDraw.Draw(thumb)
    font = _font(14)
    for i,item in enumerate(entries):
        x,y = 16+(i%cols)*352,16+(i//cols)*250
        draw.text((x,y),f"{i:02d}  {item['label'][:37]}", fill="#e8f0ff",font=font)
        with Image.open(folder/item["name"]) as img:
            img.thumbnail((336,208))
            thumb.paste(img,(x+(336-img.width)//2,y+26+(208-img.height)//2))
    file = folder/"Uebersicht.png"
    thumb.save(file)
    return file


def as_image(path):
    return {"type":"image", "mimeType":"image/png","data":core.image_b64(str(path))}


class Run:
    def __init__(self, name, path, page, revision, deps):
        self.id = uuid.uuid4().hex
        self.folder = root()/self.id
        self.folder.mkdir(parents=True,exist_ok=False)
        self.header = {"runId":self.id, "tool":name,"path":core.rel(str(path)),"pageId":page,
                       "revision":revision,"created":int(time.time()*1000)}
        self.deps = deps
        self.entries = []

    def add(self, path, label):
        file = Path(core.resolve(str(path)))
        require(file.is_relative_to(self.folder) and file.suffix==".png","Ungültige Prüfdatei")
        self.entries.append({"label":label, "name":file.relative_to(self.folder).as_posix(),
                             "sha256":checksum(file)})

    def finish(self, result, images=True):
        summary = overview(self.folder,self.entries) if self.entries else None
        report = {**self.header, **result, "files":self.entries,
                  "directory":core.rel(str(self.folder)),"inputs":self.deps,
                  "overview":core.rel(str(summary)) if summary else None}
        if summary:
            report["overviewHash"] = checksum(summary)
        canvas.atomic(self.folder/"report.json",json.dumps(report,ensure_ascii=False,allow_nan=False,indent=1).encode())
        return report,[as_image(summary)] if images and summary else []


def open_run(a):
    action = a["action"]
    if action=="list":
        path = core.rel(core.resolve(a["path"])) if a.get("path") else None
        entries=[]
        for p in sorted(root().glob("*/report.json"),key=lambda f:f.stat().st_mtime,reverse=True):
            if p.parent.is_symlink() or p.is_symlink() or not re.fullmatch(r"[a-f0-9]{32}",p.parent.name):
                continue
            try:
                r=json.loads(p.read_bytes())
                if path and r["path"]!=path:
                    continue
                entries.append({k:r[k] for k in ["runId","path","tool","revision","pageId","created","ok"]})
            except (ValueError,KeyError,TypeError,OSError):
                continue
            if len(entries)>=40:
                break
        return {"runs":entries},[]
    key = a.get("runId")
    require(action in ("open","validate") and isinstance(key,str) and re.fullmatch(r"[0-9a-f]{32}",key),
            "Gültige runId für open oder validate angeben")
    folder=root()/key
    file=folder/"report.json"
    require(file.is_file() and not file.is_symlink() and not folder.is_symlink(),"Prüfbericht fehlt")
    report=json.loads(file.read_bytes())
    def safe(name):
        p=(folder/name).resolve()
        require(p.is_relative_to(folder) and p.suffix==".png","Prüfdatei liegt ausserhalb des Laufs")
        return p
    diffs=changed(report["inputs"])
    stale=checksum(report["path"])!=report.get("savedRevision",report["revision"]) or bool(diffs)
    status={"stale":stale,"changedInputs":diffs}
    if action=="validate":
        broken=[entry["name"] for entry in report["files"] if checksum(safe(entry["name"]))!=entry["sha256"]]
        if report.get("overviewHash") and checksum(safe("Uebersicht.png"))!=report["overviewHash"]:
            broken.append("Uebersicht.png")
        return {"ok":not stale and not broken,**status,"damagedFiles":broken},[]
    media=[]
    if a.get("images",True) and report["files"]:
        idx=a.get("image")
        if idx is None:
            entry={"name":"Uebersicht.png","sha256":report["overviewHash"]}
        else:
            require(type(idx) is int and 0<=idx<len(report["files"]),"Bildindex ausserhalb des Laufs")
            entry=report["files"][idx]
        path=safe(entry["name"])
        require(checksum(path)==entry["sha256"],"Prüfbild fehlt oder wurde verändert")
        media.append(as_image(path))
    return {**report,**status},media
