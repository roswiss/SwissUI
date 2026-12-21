"""Export skinning palettes as local Roblox poses. Upload only a confirmed clip."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import canvas_model
import rui_core as core
import rui_canvas as canvas
import studio_assets as studio
from rui_canvas import require

IDENTITY = [1,0,0,0, 0,1,0,0, 0,0,1,0]
ROOT = "SwissUI_Root"


def mul(a,b):
    return [sum(a[r*4+k]*b[k*4+c] for k in range(3))+(a[r*4+3] if c==3 else 0)
            for r in range(3) for c in range(4)]


def inverse(m):
    return [m[c*4+r] if c<3 else -sum(m[k*4+r]*m[k*4+3] for k in range(3))
            for r in range(3) for c in range(4)]


def rigid(m):
    r=[m[i:i+3] for i in (0,4,8)]
    det=sum(r[0][i]*(r[1][(i+1)%3]*r[2][(i+2)%3]-r[1][(i+2)%3]*r[2][(i+1)%3]) for i in range(3))
    require(abs(det-1)<.002 and all(abs(sum(a*b for a,b in zip(row,other))-int(i==j))<.002
            for i,row in enumerate(r) for j,other in enumerate(r)),
            "Roblox-Posen erfordern starre Gelenke. Skalierung oder Scherung zuerst im 3D-Programm anwenden.")
    return m


def cframe(m):
    return [round(m[i],6) for i in (3,7,11,0,1,2,4,5,6,8,9,10)]


def sequence(model,index,name):
    mesh=canvas_model.validate(model["mesh"])
    rig=mesh.get("rig",{})
    require(rig.get("bind") and rig.get("parents"),"Bindepose fehlt. Modell mit Skelett und Animationen neu importieren.")
    require(type(index) is int and 0<=index<len(rig["clips"]),"Ungültiger Clipindex")
    clip=rig["clips"][index]
    names=rig["bones"]
    require(len(set(names+[ROOT]))==len(names)+1,"Eindeutige Gelenknamen für Roblox erforderlich")
    require(all(not re.search(r"[\x00-\x1f]",s) for s in [name,*names]),"Steuerzeichen im Namen")
    bind=[IDENTITY]+[rigid(b) for b in rig["bind"]]
    parents=rig["parents"]
    local=[mul(inverse(bind[p]),bind[i+1]) for i,p in enumerate(parents)]
    frames=[]
    for frame in clip["frames"]:
        pose=[IDENTITY]+[mul(rigid(frame[i*12:i*12+12]),bind[i+1]) for i in range(len(names))]
        frames.append([cframe(mul(inverse(local[i]),mul(inverse(pose[p]),pose[i+1])))
                       for i,p in enumerate(parents)])
    return {"root":ROOT,"name":name,"bones":names,"parents":parents,"offsets":list(map(cframe,local)),
            "frames":frames,"duration":clip["duration"]/1000,"loop":model.get("loop",True)}


def xml(seq):
    doc=ET.Element("roblox",version="4")
    def item(parent,cls,name):
        node=ET.SubElement(parent,"Item",{"class":cls})
        props=ET.SubElement(node,"Properties")
        ET.SubElement(props,"string",name="Name").text=name
        return node,props
    clip,props=item(doc,"KeyframeSequence",seq["name"])
    ET.SubElement(props,"bool",name="Loop").text=str(seq["loop"]).lower()
    ET.SubElement(props,"token",name="Priority").text="2"
    for i,frame in enumerate(seq["frames"]):
        key,props=item(clip,"Keyframe","Keyframe")
        ET.SubElement(props,"float",name="Time").text=str(seq["duration"]*i/(len(seq["frames"])-1))
        root,_=item(key,"Pose",seq["root"])
        poses=[root]+[None]*len(frame)
        def joint(j):
            if poses[j] is None:
                bone,ps=item(joint(seq["parents"][j-1]),"Pose",seq["bones"][j-1])
                poses[j]=bone
                ET.SubElement(ps,"float",name="Weight").text="1"
                v=ET.SubElement(ps,"CoordinateFrame",name="CFrame")
                for field,val in zip("X Y Z R00 R01 R02 R10 R11 R12 R20 R21 R22".split(),frame[j-1]):
                    ET.SubElement(v,field).text=str(val)
            return poses[j]
        for j in range(1,len(poses)):joint(j)
    return ET.tostring(doc,encoding="utf8",xml_declaration=True)


def animation_xml(name, uri):
    require(isinstance(uri,str) and re.fullmatch(r"rbxassetid://[1-9][0-9]{0,18}",uri),"Ungültige AnimationId")
    doc=ET.Element("roblox",version="4")
    item=ET.SubElement(doc,"Item",{"class":"Animation","referent":"RBX0"})
    props=ET.SubElement(item,"Properties")
    ET.SubElement(props,"string",name="Name").text=name
    content=ET.SubElement(props,"Content",name="AnimationId")
    ET.SubElement(content,"url").text=uri
    return ET.tostring(doc,encoding="utf-8",xml_declaration=True)


def literal(data):
    raw=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(",",":"))
    eq="="
    while "]"+eq+"]" in raw:eq+="="
    return "["+eq+"["+raw+"]"+eq+"]"


def code(seq,template):
    return ("local data=game:GetService('HttpService'):JSONDecode("+literal(seq)+")\n"+
            Path(__file__).with_name(template+".luau").read_text(encoding="utf8"))


def prepare(args):
    path=Path(core.resolve(args["path"]))
    raw=path.read_bytes()
    revision=canvas.digest(raw)
    require(not args.get("revision") or args["revision"]==revision,"Seite geändert. Erneut prüfen.")
    doc=canvas.workbook.standalone(json.loads(raw),args.get("pageId","main"))
    model=canvas.canvas_meta(doc,"fx").get(args["id"],{}).get("model",{})
    require(model.get("model")=="custom","Eine importierte 3D-Ebene wählen.")
    index=args.get("clip",model.get("clip",0))
    clips=model.get("mesh",{}).get("rig",{}).get("clips",[])
    require(type(index) is int and 0<=index<len(clips),"Ungültiger Clipindex")
    name=args.get("name",clips[index]["name"])
    require(isinstance(name,str) and name.strip() and len(name)<=80,"Animationsname mit 1 bis 80 Zeichen angeben")
    seq=sequence(model,index,name)
    fingerprint=sha256(literal({**seq,"name":""}).encode()).hexdigest()
    report={"ok":True,"revision":revision,"name":name,"clip":index,"duration":seq["duration"],
            "bones":len(seq["bones"]),"keyframes":len(seq["frames"]),"hash":fingerprint}
    if args.get("action","export")=="export" and index==model.get("clip",0) and model.get("animationId"):
        report["animationId"]=model["animationId"]
    return path,seq,report


def run(args,web=False):
    path,seq,report=prepare(args)
    action=args.get("action","export")
    require(action in ("export","preview","plan","upload"),"Unbekannte Animationsexport-Aktion")
    if action=="export":
        data=xml(seq)
        require(len(data)<=20*1024*1024,"Clip für den RBXMX-Export kürzen.")
        filename="SwissUI-"+report["hash"][:12]+".rbxmx"
        if web:return {**report,"filename":filename,"rbxmx":base64.b64encode(data).decode("ascii")}
        uri=report.get("animationId","")
        folder=Path(core.OUT_DIR)/"animations"/sha256(data+uri.encode()).hexdigest()[:16]
        if uri:
            canvas.atomic(folder/"Animation.rbxmx",animation_xml(seq["name"],uri))
            report["assetFile"]=core.rel(str(folder/"Animation.rbxmx"))
        canvas.atomic(folder/filename,data)
        canvas.atomic(folder/"Keyframes.luau",(code(seq,"animation-sequence")+"\nreturn sequence\n").encode())
        runtime=(Path(core.ROOT)/"export/react-luau/runtime/StudioFx.luau").read_text(encoding="utf8")
        player=runtime.split("-- Begin SwissUI Player",1)[1].split("-- End SwissUI Player",1)[0]
        rig={k:seq[k] for k in ("root","bones","parents","offsets")}
        player+="\nlocal data=game:GetService('HttpService'):JSONDecode("+literal(rig)+")"
        player+="\nreturn function(parent,id) return makePlayer(data,parent,id) end\n"
        canvas.atomic(folder/"Player.luau",player.encode())
        return {**report,"file":core.rel(str(folder/filename)),"source":core.rel(str(folder/"Keyframes.luau")),
                "player":core.rel(str(folder/"Player.luau"))}

    with studio.connection() as call:
        session=(core.studio_status().get("plugin") or {}).get("session")
        sid,owner=studio.target(call,session)
        def execute(script):
            return call("execute_luau",studio_id=sid,datamodel_type="Edit",
                        code='assert(game.PlaceId==0 and not game:GetService("RunService"):IsRunning());'+script)
        source=code(seq,"animation-sequence")
        if action=="preview":
            result=execute(source+'\nreturn tostring(game:GetService("KeyframeSequenceProvider"):RegisterKeyframeSequence(sequence))').strip('"')
            require(re.fullmatch("[0-9a-fA-F]{32}",result) or result.startswith(("active://","hash://","rbxasset://")),"Keine lokale Vorschau-ID. "+result[:180])
            return {**report,"temporary":True,"previewId":result}

        token=sha256(literal([str(path),args["id"],args.get("pageId","main"),report,session,sid,owner]).encode()).hexdigest()
        ledger=Path(studio.ledger(owner))/"animations"/(report["hash"]+".json")
        report.update(plan=token,creator="user:"+owner)
        def previous():
            if not ledger.exists():return None
            stored=json.loads(ledger.read_bytes())
            if stored.get("animationId"):
                require(stored.get("hash")==report["hash"] and
                        re.fullmatch(r"rbxassetid://[1-9][0-9]{0,18}",str(stored["animationId"])),
                        "Ungültiges Uploadprotokoll. In Studio prüfen.")
                return {**report,"animationId":stored["animationId"],"reused":True}
            if stored.get("pending"):
                raise core.RuiError("Uploadstatus unklar. Vor weiterem Upload den Creator Hub und das lokale Protokoll prüfen.")
        if action=="plan":return previous() or report
        require(args.get("confirmUpload") is True and args.get("plan")==token and args.get("revision")==report["revision"],
                "Dauerhafte Veröffentlichung erfordert aktuelle Prüfung, revision, plan und ausdrückliche Freigabe.")
        with studio.writer(owner):
            existing=previous()
            if existing:return existing
            require(canvas.digest(path.read_bytes())==report["revision"],"Seite wurde geändert.")
            # Mark uncertain outcomes before calling Studio. Never retry a lost response.
            canvas.atomic(ledger,json.dumps({"pending":True,"name":report["name"]}).encode())
            response=execute(source+'\nlocal creator=game:GetService("StudioService"):GetUserId() assert(tostring(creator)=="'+owner+'")\n'+
                              Path(__file__).with_name("animation-upload.luau").read_text(encoding="utf8"))
            try:
                outcome=json.loads(response)
            except ValueError:
                raise core.RuiError("Uploadstatus in Studio prüfen. "+response[:230]) from None
            require(isinstance(outcome,dict) and not outcome.get("uncertain"),
                    "Unklare Rückmeldung. Animation vor jedem weiteren Upload in Studio prüfen.")
            if outcome.get("ok") is False:
                canvas.atomic(ledger,json.dumps({"failed":True,"error":outcome["error"][:240]}).encode())
                raise core.RuiError("Studio-Upload fehlgeschlagen. "+outcome["error"][:220])
            asset=outcome.get("id","")
            require(outcome.get("ok") is True and isinstance(asset,str) and re.fullmatch("[1-9][0-9]{0,18}",asset),"Keine verifizierbare AnimationId zurückgegeben.")
            uri="rbxassetid://"+asset
            canvas.atomic(ledger,json.dumps({"animationId":uri,"name":report["name"],"hash":report["hash"]}).encode())
            return {**report,"animationId":uri,"reused":False}
