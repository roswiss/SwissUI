"""Bildstudio-Menüs in einen überprüfbaren Auftrag für den nativen Canvas übersetzen."""
from copy import deepcopy
import json
from pathlib import Path
import re
import tempfile

import rui_canvas as c
import rui_core as core
from rui_canvas import require, S, B

TOOLS=[c.tool("to_canvas","Bildstudio-Datei file (.swissui) als native editierbare Menüs für eine leere "
              "Canvas-Seite planen. Erst Vorschau, dann prepareAssets:true mit revision und sourceRevision. "
              "Das Ergebnis canvas an rui_canvas senden. Behält Bilder nur als getrennte PNG-Assets.",
              {"path":S,"file":S,"pageId":S,"revision":S,"sourceRevision":S,"prepareAssets":B},
              ["path","file"])]


def make_plan(source, root, register):
    menus=source["menus"]
    require(1<=len(menus)<=32,"1 bis 32 Menüs erwartet")
    names={m["id"]:f"view-{i+1}" for i,m in enumerate(menus)}
    ops=[{"op":"viewport","size":[menus[0]["width"],menus[0]["height"]]},
         {"op":"menu","id":root,"enabled":True},
         {"op":"state","id":"activeView","value":{"type":"string","source":"local","default":"main"}}]
    for key,target in names.items():
        ops.append({"op":"action","value":{"id":"open-"+target,"kind":"setState","variable":"activeView","value":key}})
    mapping=[]
    notes=["Geometrie aus der Originalansicht, proportional skaliert. Schrift und Zeilenumbrüche pro Gerät prüfen."]
    if source.get("adaptive"):
        notes.append("Automatische Umbrüche des Bildstudios werden nicht in StyleQueries übersetzt.")
    for layer,m in enumerate(menus,1):
        frame=names[m["id"]]
        visible={"$state":"activeView","map":{"cases":[{"when":m["id"],"value":True}],"default":False}}
        ops.append(dict(op="create",id=frame,parent=root,name=m["name"],type="frame",size=[1,0,1,0],z=layer,
                        fill=source["background"],properties={"Visible":visible}))
        if m.get("rest"):
            ops.append(dict(op="create",id=frame+"-rest",type="image",name="Restbild",parent=frame,
                            size=[1,0,1,0],z=1,image=register(m["rest"])))
        ids={b["id"]:frame+"-"+str(i+1) for i,b in enumerate(m["layers"])}
        rects={None:{"x":0,"y":0,"w":m["width"],"h":m["height"]}}
        for i,b in enumerate(m["layers"]):
            parent=b.get("parent")
            require(parent in rects,"Ungültige Ebenenreihenfolge im Bildstudio")
            rect=rects[parent]
            key=ids[b["id"]]
            kind=b["kind"]
            t={"panel":"frame","text":"text","label":"button","action":"button",
               "button":"imageButton","image":"image"}[kind]
            op=dict(op="create",parent=ids.get(parent,frame),id=key,name=b["name"],type=t,z=i+2,
                    position=[(b["x"]-rect["x"])/rect["w"],0,(b["y"]-rect["y"])/rect["h"],0],
                    size=[b["w"]/rect["w"],0,b["h"]/rect["h"],0])
            rects[b["id"]]=b
            if kind in ("action","label","panel"):
                op.update(fill=None if b.get("hollow") else b["color"],radius=b["radius"])
                if b.get("gradient") and op["fill"]:
                    g=b["gradient"]
                    op["gradient"]={"colors":[b["color"],g["end"]],"angle":90 if g["axis"]=="y" else 0}
                if b.get("outline"):
                    op["stroke"]={**b["outline"],"position":"Inner"}
            if kind in ("text","label"):
                op.update(text=b["name"],ink=b["ink"],align=b.get("align","center"),fontSize=b.get("fontSize",16),
                          weight={400:"Regular",600:"SemiBold",800:"ExtraBold"}[b.get("weight",600)])
            if kind=="action":
                op["text"]=""
            if "file" in b:
                op["image"]=register(b["file"])
            if b.get("opacity",100)!=100:
                alpha=b["opacity"]/100
                if not (kind=="panel" and b.get("hollow")):
                    op["opacity"]=alpha
                if kind=="label":
                    op["properties"]={"TextTransparency":1-alpha}
            if b.get("link"):
                target=b["link"]
                if target=="back":
                    target=m["back"]
                    notes.append("Zurück folgt dem kürzesten bekannten Elternpfad. Kein dynamischer Verlaufsstapel.")
                op["events"]={"Activated":["open-"+names[target]]}
            ops.append(op)
            mapping.append({"menu":m["id"],"source":b["id"],"id":key,"type":t,
                            **({"target":target} if b.get("link") else {})})
    return ops,mapping,list(dict.fromkeys(notes))


def dispatch(name,args):
    require(not (set(args)-set(TOOLS[0]["inputSchema"]["properties"])),"Unbekannte Option für rui_to_canvas")
    path=c.docpath(args["path"])
    src=Path(core.resolve(args["file"]))
    require(src.suffix.lower()==".swissui" and src.stat().st_size<=201*1024**2,"Bildstudio-Projekt erwartet")
    raw=path.read_bytes()
    page_id=args.get("pageId","main")
    doc=c.workbook.standalone(json.loads(raw),page_id)
    roots=c.base(doc)
    require(len(roots)==1 and not roots[0].get("children") and not any(doc.get(k) for k in
            ("actions","state","stylesheets","assets","imports","services","themes")),
            "Leere Seite aus rui_new mit template canvas erwartet")
    revision=c.digest(raw)
    content=src.read_bytes()
    source_revision=c.digest(content)
    prepare=args.get("prepareAssets",False)
    require(type(prepare) is bool,"prepareAssets muss true oder false sein")
    require(args.get("revision",None if prepare else revision)==revision and
            args.get("sourceRevision",None if prepare else source_revision)==source_revision,
            "revision und sourceRevision aus der aktuellen Vorschau erforderlich")
    output=Path(core.OUT_DIR) if path.is_relative_to(Path(core.OUT_DIR)) else Path(core.ROOT)
    asset_dir=output/"assets"/"bildstudio"
    assets={}
    with tempfile.TemporaryDirectory() as tmp:
        frozen=Path(tmp)/"input.swissui"
        frozen.write_bytes(content)
        source=json.loads(c.node_task("bildstudio_canvas.mjs",{},frozen,tmp))
        def register(file):
            require(re.fullmatch(r"[0-9]+\.png",file),"Ungültige Bildnummer")
            png=(Path(tmp)/file).read_bytes()
            sha=c.digest(png)
            key="slice-"+sha[:24]
            dest=asset_dir/(sha+".png")
            require(Path(core.resolve(str(dest),False))==dest,"Verknüpftes Ziel für Rasterdaten ist unzulässig")
            assets[key]=(dest,png)
            return key
        ops,mapping,notes=make_plan(source,roots[0]["id"],register)
    asset_ops=[{"op":"asset","value":{"id":key,"kind":"image","source":{"file":core.rel(str(dest))}}}
               for key,(dest,_) in assets.items()]
    payload={"path":core.rel(str(path)),"pageId":page_id,"revision":revision,"ops":asset_ops+ops}
    valid=c.transaction({**deepcopy(payload),"dryRun":True})
    require(valid["ok"]," · ".join(valid["errors"][:4]))
    ready=True
    for dest,png in assets.values():
        if prepare and not dest.exists():
            dest.parent.mkdir(exist_ok=True,parents=True)
            try:
                with dest.open("xb") as f:
                    f.write(png)
            except FileExistsError:
                pass
        if dest.exists():
            require(dest.read_bytes()==png,"Bestehende Rasterdatei weicht ab")
        else:
            ready=False
    return {"ok":True,"revision":revision,"sourceRevision":source_revision,"written":False,
            "assetsReady":ready,"assets":len(assets),"mapping":mapping,"views":len(source["menus"]),
            "notes":notes,"validation":valid,**({"canvas":payload} if ready else {"ops":payload["ops"]})}
