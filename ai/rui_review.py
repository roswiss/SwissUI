"""Geräteübergreifende Designprüfung, Kandidatenvergleich und begrenzte Autokorrektur."""
from collections import Counter, defaultdict
from copy import deepcopy
import json
import math
from pathlib import Path
import re
import tempfile

import rui_canvas as canvas
import rui_core as core
import rui_visual
import rui_evidence as evidence
from rui_canvas import S, B, L, OBJ, require, tool

COMMON = {"path":S, "pageId":S, "revision":S, "theme":S, "play":B, "images":B}
READ = {**COMMON, "devices":L}
REFS = {"references":{"type":"object","additionalProperties":S,
                     "description":"PNG je Gerätename in exakter Ausgabegrösse, z. B. phone → out/vorlage.png."},
        "threshold":{"type":"integer","minimum":0,"maximum":255,"default":0}}
CHECK = {**READ, **REFS, "apply":{"type":"boolean","default":False,
         "description":"Nur mit aktueller revision den besten streng verbesserten Versuch über rui_canvas übernehmen."},
         "thread":S,"agent":S,"taskId":S,"lease":S,"animate":B,"cursorColor":S}
TOOLS = [
    tool("critic","Visueller Designkritiker. Prüft Geräte, vergleicht Korrekturen und übernimmt bei apply:true nur messbare Verbesserungen. Prüft danach erneut, höchstens drei Reparaturrunden.",
         {**CHECK,"ids":L,"maxPasses":{"type":"integer","minimum":1,"maximum":3}},["path"]),
    tool("design_audit","Gerenderte Geräte auf Textüberlauf, Abstände zum Rand, Überlappung, "
         "Klickflächen, Kontrastwarnungen und Designwerte prüfen. Liefert Reparaturvorschläge und Prüfbilder.",
         READ,["path"]),
    tool("pixel_diff","PNG-Referenzen pixelweise mit dem Rendering vergleichen. Markiert Unterschiede "
         "und nennt überlappende Ebenen als Hinweise, ohne Bilder zu skalieren.", {**READ,**REFS},["path","references"]),
    tool("verify","Bis vier alternative Canvas-Stapel auf Kopien testen. Verwirft neue Probleme, "
         "fehlende Bedienelemente oder verschlechterte Referenztreue je Gerät. Standardmässig nur Vorschau.",
         {**CHECK,"candidates":{"type":"array","minItems":1,"maxItems":4,"items":{"type":"object",
             "required":["ops"],"properties":{"name":S,"ops":{"type":"array","items":OBJ,"minItems":1,"maxItems":100}}}}},
         ["path","candidates"]),
    tool("auto_fix","Kleine Klickziele, zu grosse Schrift, Positionen ausserhalb und einfache "
         "Kontrastprobleme erkennen, passende Korrekturen auf Kopien testen und optional übernehmen.",
         {**CHECK,"ids":L},["path"]),
    tool("sweep","Breiten in Pixeln prüfen. Ergänzt StyleQuery-Grenzen im Bereich und deren Nachbarpixel. "
         "Maximal 32 Kombinationen inklusive optionaler Pseudotexte.",
         {**COMMON, "widths":{"type":"array","items":{"type":"integer"},"minItems":1,"maxItems":32},
          "height":{"type":"integer","default":720},"aroundBreakpoints":B,"touch":B,"pseudo":B},["path","widths"]),
    tool("explore","Automatische Breitensuche mit Browser-Klicks und Touch-Eingaben. Lokale Activated-Aktionen "
         "simulieren, kürzeste Wege, blockierte Buttons und Rückwege prüfen. Keine externen Aktionen.",
         {**READ, "maxStates":{"type":"integer","minimum":1,"maximum":96,"default":8}},["path"]),
]

def devices_for(name, a, doc):
    if name=="rui_sweep":
        widths = set(a["widths"])
        if a.get("aroundBreakpoints",True):
            low,high = min(widths),max(widths)
            for n,_ in canvas.tree(canvas.base(doc)):
                if n.get("className")!="StyleQuery":
                    continue
                for key in ("MinSize","MaxSize"):
                    sizes=n.get("conditions",{}).get(key,{}).get("value")
                    if sizes:
                        w=int(sizes[0])
                        widths.update(v for v in (w-1,w,w+1) if low<=v<=high)
        suffix="-touch" if a.get("touch",True) else ""
        devices=[f"{w}x{a.get('height',720)}{suffix}" for w in sorted(widths)]
        require(len(devices)*(2 if a.get("pseudo") else 1)<=32,"Zu viele Varianten. Breitenbereich verkleinern.")
    else:
        devices=a.get("devices") or list(a.get("references",{})) or ["desktop","phone"]
        require(len(devices)<= (3 if name=="rui_explore" else 8) and len(set(devices))==len(devices),
                "Maximal acht verschiedene Geräte, bei explore drei")
    pixels=0
    for d in devices:
        if d in core.DEVICES:
            w,h=core.DEVICES[d]["w"],core.DEVICES[d]["h"]
        else:
            match=re.fullmatch(r"([1-9]\d{0,3})x([1-9]\d{0,3})(-touch)?",d)
            require(match,"Ungültiges Gerät "+d)
            w,h=int(match[1]),int(match[2])
        require(32<=min(w,h) and max(w,h)<=4096,"Gerätegrösse 32–4096 px")
        pixels+=w*h
    limit=a.get("maxStates",8) if name=="rui_explore" else (2 if a.get("pseudo") else 1)
    require(pixels*limit<=96_000_000,"Zu viele Bildpunkte. Weniger Geräte oder Zustände wählen.")
    require(set(a.get("references",{}))<=set(devices),"Für alle Referenzen das passende Gerät angeben")
    return devices


def pixel_check(reference, shot, out, threshold):
    """Pro Pixel zählt der grösste absolute Farbkanalfehler, ohne Resampling."""
    from PIL import Image, ImageChops
    with Image.open(core.resolve(reference)) as ref, Image.open(core.resolve(shot["out"])) as target:
        require(ref.size==target.size and ref.format=="PNG",
                f"{shot['device']}: PNG mit genau {target.width} × {target.height} px erwartet")
        require("A" not in ref.getbands() or ref.getchannel("A").getextrema()==(255,255),
                "Nur vollständig deckende Referenzen mit Hintergrund vergleichen")
        actual=target.convert("RGB")
        dr,dg,db=ImageChops.difference(ref.convert("RGB"),actual).split()
        mask=ImageChops.lighter(ImageChops.lighter(dr,dg),db).point(lambda v:255 if v>threshold else 0)
        count=mask.histogram()[255]
        suspects=[]
        if count:
            for b in shot["layout"]:
                left=max(0,math.floor(b["x"]))
                top=max(0,math.floor(b["y"]))
                right=min(actual.width,math.ceil(b["x"]+b["w"]))
                bottom=min(actual.height,math.ceil(b["y"]+b["h"]))
                area=(right-left)*(bottom-top)
                if left<right and top<bottom:
                    diff=mask.crop((left,top,right,bottom)).histogram()[255]
                    if diff:
                        suspects.append({"id":b["id"],"pixels":diff,"fraction":round(diff/area,5)})
            suspects.sort(key=lambda item:(-item["fraction"],-item["pixels"]))
        marked=Image.composite(Image.new("RGB",actual.size,"#ff3366"),actual,mask)
        marked.save(out)
        return {"changed":count,"ratio":round(count/(actual.width*actual.height),7),
                "bounds":mask.getbbox(),"overlappingLayers":suspects[:10]}


def suggestions(doc, shots, warnings, ids=None):
    nodes={n["id"]:n for n,_ in canvas.tree(canvas.base(doc))}
    parents={n["id"]:parent for n,parent in canvas.tree(canvas.base(doc))}
    locked=canvas.layer_locks(doc)
    updates=defaultdict(dict)
    candidates=defaultdict(list)
    for shot in shots:
        boxes={b["id"]:b for b in shot["layout"]}
        for key,issue,*_ in shot["issues"]:
            if key in boxes:
                candidates[key].append((issue,boxes[key],shot))
    for key,problems in candidates.items():
        node=nodes.get(key)
        if not node or key in locked:
            continue
        props=node.get("properties",{})
        for issue,b,s in problems:
            scale=b.get("scale",1) or 1
            sources=b.get("sources",{})
            if issue=="Klickfläche unter 44 px" and "Size" not in sources:
                size=props.get("Size",{}).get("value")
                if size and len(size)==4 and size[0]==size[2]==0:
                    old=updates[key].get("size",size)
                    low=math.ceil(44/scale)
                    updates[key]["size"]=[0,max(low,old[1]),0,max(low,old[3])]
            if issue=="Text grösser als Rahmen" and "TextSize" not in sources:
                # Prefer repairing compressed stacks of sibling labels over flattening type hierarchy.
                size=props.get("Size",{}).get("value")
                if (node.get("className")=="TextLabel" and "Size" not in sources and size and len(size)==4
                        and not props.get("AutomaticSize") and not props.get("TextScaled")
                        and b.get("tbH",0)>b["h"] and b.get("tbW",0)<=b["w"]
                        and (b["h"] < 12*scale or b["h"] < .65*b["tbH"])):
                    taller=size.copy()
                    taller[3]+=math.ceil((b["tbH"]-b["h"])/scale)
                    previous=updates[key].get("size",size)
                    taller[3]=max(previous[3],taller[3])
                    updates[key]["size"]=taller
                    continue
                old=props.get("TextSize")
                if type(old) in (int,float) and old>12 and not props.get("TextScaled"):
                    ratio=min(b["w"]/max(1,b.get("tbW",1)),b["h"]/max(1,b.get("tbH",1)))
                    updates[key]["fontSize"]=min(updates[key].get("fontSize",old), max(12,int(old*ratio)))
            if issue=="ausserhalb des Viewports" and "Position" not in sources:
                pos=props.get("Position",{}).get("value")
                if pos and b["w"]<=s["w"] and b["h"]<=s["h"]:
                    dx=max(-b["x"],min(0,s["w"]-b["x"]-b["w"]))
                    dy=max(-b["y"],min(0,s["h"]-b["y"]-b["h"]))
                    previous=updates[key].get("position",pos)
                    shifted=previous.copy()
                    for j,offset in [(1,dx),(3,dy)]:
                        if abs(offset/scale)>abs(previous[j]-pos[j]):
                            shifted[j]=pos[j]+math.copysign(math.ceil(abs(offset/scale)),offset)
                    updates[key]["position"]=shifted
    # Move only other affected labels in the same column. Keep auto-layout,
    # bound positions and anchors intact. try_plans checks the whole device set.
    for shot in shots:
        grown=[b for b in shot["layout"] if "size" in updates.get(b["id"],{})
               and nodes[b["id"]]["className"]=="TextLabel"]
        columns={}
        for b in sorted(grown,key=lambda box:box["y"]):
            key=b["id"]
            parent=parents[key]
            if not parent or any(c["className"] in canvas.LAYOUT for c in parent.get("children",[])):
                continue
            props=nodes[key].get("properties",{})
            pos=props.get("Position",{}).get("value")
            if not pos or "Position" in b.get("sources",{}) or props.get("AnchorPoint",{}).get("value",[0,0])[1]!=0:
                continue
            col=(parent["id"],round(b["x"]),round(b["w"]))
            scale=b.get("scale",1) or 1
            offset=max(0,math.ceil((columns.get(col,b["y"])-b["y"])/scale))
            if offset and offset<=64:
                new=updates[key].get("position",pos).copy()
                new[3]=max(new[3],pos[3]+offset)
                updates[key]["position"]=new
            columns[col]=b["y"]+offset*scale+b["tbH"]+6*scale
    for msg in warnings:
        match=re.fullmatch(r"W3 ([^:]+): Kontrast [\d.]+:1 \(#[0-9A-Fa-f]{6} auf (#[0-9A-Fa-f]{6})\) unter [\d.]+:1",msg)
        if match and match[1] in nodes and match[1] not in locked:
            color=nodes[match[1]].get("properties",{}).get("TextColor3",{})
            if isinstance(color,dict) and color.get("$type")=="Color3":
                updates[match[1]]["ink"]=max(["#FFFFFF","#000000"],key=lambda c:core._validator().contrast(c,match[2]))
    return [{"op":"edit","id":key,**values} for key,values in updates.items() if values and (ids is None or key in ids)][:100]


def plans(ops):
    if not ops:
        return []
    result=[{"name":"Gemeinsame Korrektur","ops":ops}]
    if len(ops)>1:
        result.extend({"name":o["id"],"ops":[o]} for o in ops[:3])
    return result

def render_batch(doc, path, devices, args, run, slot, label):
    source = rui_visual._resolved(deepcopy(doc),str(path))
    variants = [("normal",source)]
    if args.get("pseudo"):
        variants.append(("pseudo",rui_visual.pseudo_doc(source)))
    shots=[]
    with tempfile.TemporaryDirectory(dir=run.folder) as tmp:
        file=Path(tmp)/"input.json"
        for variant,current in variants:
            file.write_text(json.dumps(current,ensure_ascii=False,allow_nan=False),encoding="utf8")
            out=run.folder/f"{slot}-{variant}"
            search={"maxStates":args.get("maxStates",8)} if run.header["tool"]=="rui_explore" else None
            for start in range(0,len(devices),8):
                batch={"path":str(file),"devices":devices[start:start+8],"theme":args.get("theme"),
                       "play":args.get("play",False),"hitTest":True}
                for shot in canvas.measure(batch,out_dir=out,explore=search)["images"]:
                    device=shot["device"]
                    shot["variant"]=variant
                    shot["index"]=len(run.entries)
                    caption=label+" · "+device+(" · lang" if variant=="pseudo" else "")
                    run.add(shot["out"],caption)
                    if "exploration" in shot:
                        for node in shot["exploration"]["nodes"]:
                            node["fileIndex"]=shot["index"] if not node["index"] else len(run.entries)
                            if node["index"]:
                                run.add(out/node["image"],device+" · "+node["steps"][-1])
                    reference=args.get("references",{}).get(device)
                    if reference:
                        diff=out/(device+"-diff.png")
                        shot["pixels"]=pixel_check(reference,shot,diff,args.get("threshold",0))
                        shot["pixels"]["fileIndex"]=len(run.entries)
                        run.add(diff,caption+" · Differenz")
                    shots.append(shot)
    return shots


def compact(shot):
    nodes=shot["layout"]
    summary={k:shot[k] for k in ("device","variant","index","errors","issues","hitTest",
                                "activeQueries","pixels","exploration") if k in shot}
    summary["visible"]=len(nodes)
    summary["textSizes"]=dict(Counter(b["textSize"] for b in nodes if b.get("text")))
    summary["fills"]=dict(Counter("#"+b["bg"] for b in nodes if b.get("bgT",1)<1).most_common(12))
    affected={issue[0] for issue in shot["issues"]}
    summary["affected"]=[{k:b[k] for k in ("id","x","y","w","h","tbW","tbH","sources") if k in b}
                         for b in nodes if b["id"] in affected]
    if shot.get("log"):
        summary["rendererNotes"]=shot["log"]
    return summary


def compare(base, candidate, old_warnings, new_warnings):
    """Kein Tausch von Fehlern zwischen Geräten, auch bei besserer Gesamtsumme."""
    require(len(base)==len(candidate),"Unvollständiger Gerätevergleich")
    worse=list((Counter(new_warnings)-Counter(old_warnings)).elements())
    gain=len(old_warnings)-len(new_warnings)
    pixel_gain=0
    for old,new in zip(base,candidate):
        device=old["device"]
        require(device==new["device"] and old["variant"]==new["variant"],"Falsche Vergleichsreihenfolge")
        before,after=(Counter(tuple(i) for i in item["issues"]) for item in [old,new])
        gain+=before.total()-after.total()
        worse.extend([device,*i] for i in (after-before))
        worse.extend([device,msg] for msg in new["errors"])
        worse.extend([device,msg] for msg in set(new.get("log",[]))-set(old.get("log",[])))
        points={h["id"]:h["reached"] for h in new["hitTest"]}
        for h in old["hitTest"]:
            if points.get(h["id"],-1)<h["reached"]:
                worse.append([device,h["id"],"weniger erreichbare Klickpunkte"])
        current={b["id"]:b for b in new["layout"]}
        for b in old["layout"]:
            other=current.get(b["id"])
            if other is None or (b.get("text") and b["text"]!=other.get("text")):
                worse.append([device,b["id"],"Ebene oder Text fehlt bzw. wurde ersetzt"])
        # A taller text frame must not create a new intersection with another label.
        previous={b["id"]:b for b in old["layout"] if b.get("text")}
        def intersects(a,b):
            return (min(a["x"]+a["w"],b["x"]+b["w"])-max(a["x"],b["x"])>1 and
                    min(a["y"]+a["h"],b["y"]+b["h"])-max(a["y"],b["y"])>1)
        for key,b in previous.items():
            changed=current.get(key)
            if not changed or changed.get("h",0)<=b.get("h",0):
                continue
            for other,peer in previous.items():
                if (other!=key and other in current and peer.get("screen")==b.get("screen")
                        and not intersects(b,peer) and intersects(changed,current[other])):
                    worse.append([device,key,other,"neue Textüberschneidung"])
                    break
        saved=old.get("pixels",{}).get("changed",0)-new.get("pixels",{}).get("changed",0)
        if saved<0:
            worse.append([device,"mehr abweichende Pixel",-saved])
        pixel_gain+=saved
    return {"better":not worse and (gain>0 or pixel_gain>0),"regressions":worse,
            "fewerIssues":gain,"fewerChangedPixels":pixel_gain}


def try_plans(a, thread, run, path, devices, shots, validation, candidates):
    request={k:a[k] for k in ("pageId","agent","taskId","lease","cursorColor","animate") if k in a}
    request.update(path=str(path),revision=run.header["revision"])
    attempts=[]
    winner=None
    rank=(0,0)
    for idx,candidate in enumerate(candidates,1):
        title=candidate.get("name",f"Variante {idx}")
        ops=candidate["ops"]
        report={"name":title,"better":False,"ops":ops}
        attempts.append(report)
        try:
            require(all(op.get("op") in {"edit","move","resize","align","distribute","layout","paintStack",
                                         "order","rule","token"} for op in ops),
                    "Nur Gestaltung und Anordnung bestehender Ebenen prüfen")
            require(all(not ({"visible","locked","text","events","tags","name","image","properties","styleLink"} & op.keys())
                        for op in ops if op["op"]=="edit"),"Inhalt, Verhalten und Bindungen unverändert lassen")
            preview=[]
            valid=canvas.transaction({**request,"ops":deepcopy(ops),"dryRun":True},preview=preview.append)
            if not valid["ok"]:
                report["errors"]=valid["errors"]
                continue
            trial=render_batch(preview[0],path,devices,a,run,idx,title)
            report.update(shots=[compact(s) for s in trial], warnings=valid["warnings"])
            report.update(compare(shots,trial,validation["warnings"],valid["warnings"]))
            score=(report["fewerIssues"],report["fewerChangedPixels"])
            if report["better"] and score>rank:
                rank=score
                winner=idx-1
        except core.RuiError as exc:
            report["errors"]=[str(exc)]
    response={"attempts":attempts,"winner":winner,"written":False}
    if winner is not None:
        ops=attempts[winner]["ops"]
        response["recommendedOps"]=ops
        if a.get("apply"):
            require(not evidence.changed(run.deps),"Referenz, Design oder Grafik wurde während der Prüfung geändert")
            result,_=canvas.dispatch("rui_canvas",{**request,"ops":ops},thread)
            response.update(written=result["written"],commit=result)
            if result["written"]:
                response["savedRevision"]=result["revision"]
    return response


def dispatch(name,a,thread):
    import jsonschema
    schema=next(t["inputSchema"] for t in TOOLS if t["name"]==name)
    error=next(jsonschema.Draft202012Validator({**schema,"additionalProperties":False}).iter_errors(a),None)
    require(error is None,error.message[:260] if error else "")
    if name=="rui_critic":
        request={k:v for k,v in a.items() if k!="maxPasses"}
        passes=[]
        proof=[]
        for index in range(a.get("maxPasses",2)+1):
            if index==a.get("maxPasses",2):
                request["apply"]=False
            report,media=dispatch("rui_auto_fix",request,thread)
            passes.append(report)
            proof.extend(media)
            if not report["written"]:
                break
            request["revision"]=report["savedRevision"]
        return {"ok":report["ok"],"written":any(p["written"] for p in passes),
                "initial":passes[0]["issueCount"],"remaining":report["issueCount"],"passes":passes,
                "recommendedOps":report.get("recommendedOps",[]),"revision":request.get("revision",report.get("revision"))},proof
    path=Path(core.resolve(a["path"]))
    require(path.suffix==".json" and core._is_document(str(path)),"Natives SwissUI-Dokument erwartet")
    raw=path.read_bytes()
    revision=canvas.digest(raw)
    require(a.get("revision",revision)==revision,"Neuere Version vorhanden. Zuerst erneut lesen.")
    require(not a.get("apply") or a.get("revision")==revision,"Übernahme nur mit revision aus rui_inspect")
    page=a.get("pageId","main")
    doc=canvas.workbook.standalone(json.loads(raw),page)
    refs=a.get("references",{})
    require(name!="rui_pixel_diff" or refs,"Mindestens eine PNG-Referenz angeben")
    for ref in refs.values():
        core.resolve(ref)
    devices=devices_for(name,a,doc)
    deps=evidence.dependencies(doc,path,refs.values())
    valid=core.validate_document(deepcopy(doc),str(path))
    require(valid["ok"],str(valid["errors"][:5]))
    run=evidence.Run(name,path,page,revision,deps)
    shots=render_batch(doc,path,devices,a,run,0,"Basis")
    render_ok=not any(s["errors"] for s in shots)
    summary={"ok":render_ok, "written":False, "warnings":valid["warnings"],
             "shots":[compact(s) for s in shots],
             "issueCount":sum(len(s["issues"]) for s in shots)+len(valid["warnings"])}
    summary["baselinePassed"]=render_ok and not summary["issueCount"]
    if name=="rui_explore":
        graphs=[s["exploration"] for s in shots if "exploration" in s]
        summary["complete"]=render_ok and len(graphs)==len(shots) and all(not (g["limited"] or g["unresolved"]) for g in graphs)
        summary["ok"]=summary["complete"] and all(not g["problems"] and not g["noReturn"] for g in graphs)
    if name=="rui_pixel_diff":
        summary["identical"]=render_ok and all(not s["pixels"]["changed"] for s in shots if "pixels" in s)
    if name=="rui_sweep":
        summary["firstFailingDevice"]=next((s["device"] for s in sorted(shots,key=lambda b:b["w"])
                                           if s["issues"] or s["errors"]),None)
    if name in ("rui_auto_fix","rui_design_audit"):
        summary["suggestions"]=suggestions(doc,shots,valid["warnings"],a.get("ids"))
    if name in ("rui_verify","rui_auto_fix") and render_ok:
        candidates=a["candidates"] if name=="rui_verify" else plans(summary["suggestions"])
        summary.update(try_plans(a,thread,run,path,devices,shots,valid,candidates))
    return run.finish(summary,a.get("images",True))
