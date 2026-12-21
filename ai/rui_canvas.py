"""Deklarative Zeichenfläche für native SwissUI-Dokumente, ohne ausführbaren Benutzercode."""
import copy
import hashlib
import json
import math
import os
import re
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

import rui_core as core
import canvas_workbook as workbook
import canvas_paints
import canvas_guides
import canvas_sync
import canvas_reveal

Error = core.RuiError
LOCK = threading.RLock()
KINDS = {"frame": "Frame", "group": "Frame", "rectangle": "Frame", "ellipse": "Frame",
         "text": "TextLabel", "button": "TextButton", "image": "ImageLabel",
         "imageButton": "ImageButton", "input": "TextBox", "scroll": "ScrollingFrame",
         "canvasGroup": "CanvasGroup", "screen": "ScreenGui"}
OPS = ["fx", "viewport", "menu", "create", "edit", "move", "resize", "duplicate", "remove", "group", "ungroup",
       "symbol", "page", "transition", "comment", "paintStack", "richText", "guides", "collection", "figSync",
       "align", "distribute", "reparent", "order", "layout", "token", "rule", "link",
       "component", "variant", "state", "action", "animation", "asset", "vector", "query", "import", "sheet", "themes"]
STYLE = {"size", "position", "anchor", "fill", "opacity", "radius", "stroke", "shadow", "gradient", "rotation",
         "text", "ink", "fontSize", "weight", "align", "wrap", "visible", "clip", "z", "properties",
         "name", "tags", "image", "minSize", "maxSize", "aspect", "autoSize", "layoutOrder", "events", "locked"}
LAYOUT = {"UIGridLayout", "UIListLayout", "UITableLayout", "UIPageLayout"}
CANVAS = "swissui.canvas"
VECTOR_SOURCE = "swissui.canvas.vector"


def require(ok, msg):
    if not ok:
        raise Error(msg)


def num(v):
    require(type(v) in (int, float) and math.isfinite(v) and abs(v) <= 1000000, "Endliche Zahl erwartet")
    return v


def typed(t, v):
    return {"$type": t, "value": v}


def enum(t, v):
    return {**typed("Enum", v), "enum": t}


def vector(v):
    require(isinstance(v, list) and len(v) == 2, "Zwei Zahlen erwartet")
    return typed("Vector2", list(map(num, v)))


def dim(v):
    require(isinstance(v, list) and len(v) in (2, 4), "Position/Grösse als [x,y] oder [sx,ox,sy,oy]")
    return typed("UDim2", list(map(num, [0, v[0], 0, v[1]] if len(v) == 2 else v)))


def colour(v):
    require(isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v), "Farbe als #RRGGBB")
    return typed("Color3", v.upper())


def base(doc):
    return doc["screens"] if "screens" in doc else [doc["root"]]


def tree(nodes, parent=None):
    for node in nodes:
        yield node, parent
        yield from tree(node.get("children", []), node)


def locate(doc, key):
    for n, parent in tree(base(doc)):
        if n["id"] == key:
            return n, parent
    raise Error(f"Ebene fehlt: {key}")


def child(n, cls, props, key=None):
    children = n.setdefault("children", [])
    matches = [v for v in children if v.get("className") == cls]
    require(len(matches) <= 1, f"Mehrere {cls} vorhanden. Einzeln per ID bearbeiten.")
    if props is None:
        if matches:
            children.remove(matches[0])
        return
    if matches:
        matches[0]["properties"] = props
    else:
        children.append({"id": key or n["id"] + "-" + cls[2:].lower(), "className": cls,
                         "name": cls, "properties": props})


def canvas_meta(doc, field):
    return doc.get("extensions", {}).get(CANVAS, {}).get(field, {})


def set_canvas_meta(doc, field, key, value):
    if value is not None:
        doc.setdefault("extensions", {}).setdefault(CANVAS, {}).setdefault(field, {})[key] = value
        return
    ext = doc.get("extensions", {})
    canvas = ext.get(CANVAS, {})
    canvas.get(field, {}).pop(key, None)
    if not canvas.get(field):
        canvas.pop(field, None)
    if not canvas:
        ext.pop(CANVAS, None)
    if not ext:
        doc.pop("extensions", None)


def gradient_data(g):
    require(isinstance(g, dict), "gradient als Objekt oder null")
    kind = g.get("type", "linear")
    require(kind in ("linear", "radial", "angular", "diamond"), "Unbekannter Verlaufstyp")
    center = vector(g.get("center", [.5, .5]))["value"]
    scale = vector(g.get("scale", [1, 1]))["value"]
    require(min(scale) > 0, "Beide Verlaufsradien müssen positiv sein")
    legacy = "stops" not in g and "colors" in g
    stops = g.get("colors" if legacy else "stops")
    require(isinstance(stops, list) and 2 <= len(stops) <= 20, "2 bis 20 Farbstopps erwartet")
    out = []
    for i, item in enumerate(stops):
        stop = {"color": item} if legacy else item
        require(isinstance(stop, dict), "Farbstopp als Objekt erwartet")
        at, alpha = num(stop.get("at", i / (len(stops)-1))), num(stop.get("opacity", 1))
        require(0 <= at <= 1 and 0 <= alpha <= 1, "at und opacity müssen zwischen 0 und 1 liegen")
        out.append({"at": at, "color": colour(stop.get("color"))["value"], "opacity": alpha})
    out.sort(key=lambda s: s["at"])  # Stable order is significant for hard transitions.
    return {"type": kind, "angle": num(g.get("angle", 90 if legacy else 0)),
            "center": center, "scale": scale, "stops": out}


def native_gradient(paint):
    """Native sequences need endpoints, strictly ordered times and at most 20 keys.
    Keep the source stops untouched, including coincident hard edges."""
    kind = paint["type"]
    reasons = []
    stops = list(paint["stops"])
    if stops[0]["at"] > 0:
        stops.insert(0, {**stops[0], "at": 0})
    if stops[-1]["at"] < 1:
        stops.append({**stops[-1], "at": 1})
    if len(stops) > 20:
        reasons.append("Mehr als 20 Schlüssel inklusive der benötigten Randwerte")
        def channels(s):
            return [int(s["color"][i:i+2], 16) for i in (1, 3, 5)] + [255*s["opacity"]]
        def loss(i):
            a, b, c = stops[i-1:i+2]
            span = c["at"]-a["at"]
            if not span:
                return 0
            t = (b["at"]-a["at"])/span
            return span * sum((y-x-(z-x)*t)**2 for x, y, z in zip(channels(a), channels(b), channels(c)))
        while len(stops) > 20:
            del stops[min(range(1, len(stops)-1), key=loss)]
    colors, transparency = [], []
    # Leave room at both ends even for a series of identical stops at 0 or 1.
    last = -1
    for i, s in enumerate(stops):
        t = min(1-(len(stops)-i-1)*1e-6, max(last+1e-6, s["at"])) if i < len(stops)-1 else 1
        if abs(t-s["at"]) > 1e-12 and "Dicht benachbarte Farbstopps" not in reasons:
            reasons.append("Dicht benachbarte Farbstopps")
        last = t
        colors.append({"time": t, "color": s["color"]})
        transparency.append({"time": t, "value": 1-s["opacity"]})
    sx = paint["scale"][0]
    props = {"Rotation": paint["angle"], "Color": {"$type": "ColorSequence", "keypoints": colors},
             "Transparency": {"$type": "NumberSequence", "keypoints": transparency}}
    if kind != "linear":
        shape = "Conical" if kind == "angular" else "Elliptical"
        props["Type"] = enum("GradientType", shape)
        reasons.append(f"{kind} in Roblox als {shape} mit nativer Geometrie")
    if paint["center"] != [.5, .5]:
        props["Offset"] = vector([v-.5 for v in paint["center"]])
    if kind != "angular" and sx != 1:
        props["Scale"] = max(.001, sx)
        if sx < .001:
            reasons.append("Native Mindestskalierung 0.001")
    if reasons:
        paint.update(nativeApproximation=True, nativeReasons=reasons)
    return props


def style(n, opts, doc):
    key = n["id"]
    if ("image" in opts or "Image" in opts.get("properties", {})) and key in canvas_meta(doc, "vectors"):
        set_canvas_meta(doc, "vectors", key, None)
    if "locked" in opts:
        require(type(opts["locked"]) is bool, "locked erwartet true oder false")
        set_canvas_meta(doc, "locked", key, opts["locked"] or None)
    p = n.setdefault("properties", {})
    for k in ("name", "events", "tags"):
        if k in opts:
            n[k] = opts[k]
    for k, (prop, fn) in {
        "size": ("Size", dim), "position": ("Position", dim), "anchor": ("AnchorPoint", vector),
        "fontSize": ("TextSize", num), "ink": ("TextColor3", colour), "text": ("Text", str),
        "align": ("TextXAlignment", lambda v: enum("TextXAlignment", v.title())),
        "weight": ("FontFace", lambda v: {"$type": "Font", "family": "rbxasset://fonts/families/GothamSSm.json", "weight": v}),
        "wrap": ("TextWrapped", lambda v: v), "visible": ("Visible", lambda v: v),
        "clip": ("ClipsDescendants", lambda v: v), "z": ("ZIndex", num), "rotation": ("Rotation", num),
        "image": ("Image", lambda v: {"$type": "Content", "asset": v}),
        "autoSize": ("AutomaticSize", lambda v: enum("AutomaticSize", v)),
        "layoutOrder": ("LayoutOrder", num)
    }.items():
        if k in opts:
            if opts[k] is None:
                p.pop(prop, None)
            else:
                p[prop] = fn(opts[k])
    if "fill" in opts:
        if "gradient" not in opts:
            child(n, "UIGradient", None)
            set_canvas_meta(doc, "paints", key, None)
        if opts["fill"] is None:
            p["BackgroundTransparency"] = 1
            p.pop("BackgroundColor3", None)
        else:
            p.update(BackgroundColor3=colour(opts["fill"]), BackgroundTransparency=0)
    if "gradient" in opts:
        g = opts["gradient"]
        if g is not None:
            paint = gradient_data(g)
            p["BackgroundColor3"] = colour("#ffffff")
            if "fill" in opts or key not in canvas_meta(doc, "paints"):
                p["BackgroundTransparency"] = 0
            child(n, "UIGradient", native_gradient(paint))
            set_canvas_meta(doc, "paints", key, paint)
        else:
            child(n, "UIGradient", None)
            set_canvas_meta(doc, "paints", key, None)
    if "opacity" in opts:
        alpha = num(opts["opacity"])
        require(0 <= alpha <= 1, "opacity liegt zwischen 0 und 1")
        prop = {"CanvasGroup":"GroupTransparency","TextLabel":"TextTransparency",
                "ImageLabel":"ImageTransparency","ImageButton":"ImageTransparency"}.get(n["className"],"BackgroundTransparency")
        p[prop] = 1-alpha
    if "radius" in opts:
        r = opts["radius"]
        child(n, "UICorner", {"CornerRadius": typed("UDim", [.5, 0] if r == "full" else [0, num(r)])} if r else None)
    if "shadow" in opts:
        sh = opts["shadow"]
        props = None
        if sh is not None:
            blur = num(sh.get("blur", 16))
            alpha = num(sh.get("opacity", .25))
            require(blur >= 0 and 0 <= alpha <= 1, "Ungültige Unschärfe oder Deckkraft")
            spread = num(sh.get("spread", 0))
            props = {"BlurRadius": typed("UDim", [0, blur]), "Color": colour(sh.get("color", "#000000")),
                     "Offset": dim([sh.get("x", 0), sh.get("y", 4)]),
                     "Spread": dim([spread, spread]), "Transparency": 1-alpha}
        child(n, "UIShadow", props)
    if "stroke" in opts:
        v = opts["stroke"]
        if v:
            props={"Color":colour(v["color"]), "Thickness":num(v.get("width",1)),
                   "ApplyStrokeMode":enum("ApplyStrokeMode","Border")}
            if "position" in v:
                require(v["position"] in ("Inner","Center","Outer"),"Konturposition Inner, Center oder Outer")
                props["BorderStrokePosition"]=enum("BorderStrokePosition",v["position"])
            if "opacity" in v:
                require(0<=num(v["opacity"])<=1,"Konturdeckkraft 0 bis 1")
                props["Transparency"]=1-v["opacity"]
            child(n,"UIStroke",props)
        else:
            child(n,"UIStroke",None)
    if "minSize" in opts or "maxSize" in opts:
        old = next((c.get("properties", {}) for c in n.get("children",[]) if c["className"]=="UISizeConstraint"),{})
        for k in ("minSize","maxSize"):
            if k in opts:
                if opts[k] is None:
                    old.pop(k[0].upper()+k[1:],None)
                else:
                    old[k[0].upper()+k[1:]] = vector(opts[k])
        child(n, "UISizeConstraint", old or None)
    if "aspect" in opts:
        v = opts["aspect"]
        child(n,"UIAspectRatioConstraint", {"AspectRatio":num(v)} if v else None)
    for key,value in opts.get("properties",{}).items():
        if value is None:
            p.pop(key,None)
        else:
            p[key]=value


def layout(n, a):
    mode = a["mode"]
    require(mode in ("none","row","column","grid"), "layout.mode ist row, column, grid oder none")
    cls = "UIGridLayout" if mode=="grid" else "UIListLayout"
    others = [c for c in n.get("children",[]) if c["className"] in LAYOUT]
    require(not any(c["className"] not in ("UIGridLayout","UIListLayout") for c in others),
            "Vorhandenes Seiten- oder Tabellenlayout explizit entfernen.")
    for c in others:
        if c["className"] != cls or mode=="none":
            n["children"].remove(c)
    if mode!="none":
        gap = num(a.get("gap", 8))
        p = {"SortOrder":enum("SortOrder","LayoutOrder"),
             "FillDirection":enum("FillDirection","Vertical" if mode=="column" else "Horizontal"),
             "HorizontalAlignment":enum("HorizontalAlignment",a.get("horizontal","Left")),
             "VerticalAlignment":enum("VerticalAlignment",a.get("vertical","Top"))}
        if mode=="grid":
            p.update(CellSize=dim(a["cell"]), CellPadding=dim([gap,gap]), FillDirectionMaxCells=a.get("columns",0))
        else:
            p.update(Padding=typed("UDim",[0,gap]), Wraps=a.get("wrap",False))
            for k in ("HorizontalFlex","VerticalFlex"):
                if k in a:
                    p[k]=enum("UIFlexAlignment",a[k])
        child(n,cls,p)
    if "padding" in a:
        values = a["padding"]
        if not isinstance(values,list):
            values=[values]*4
        require(len(values)==4,"padding als Zahl oder [oben,rechts,unten,links]")
        child(n,"UIPadding",{"Padding"+k:typed("UDim",[0,num(v)]) for k,v in
                             zip(("Top","Right","Bottom","Left"),values)} if any(values) else None)


def box(n):
    p=n.get("properties",{})
    def offsets(k):
        v=p.get(k,{}).get("value")
        require(v and v[0]==v[2]==0, f"{n['id']}: {k} muss für diese Operation in Pixeln vorliegen")
        return v[1],v[3]
    w,h=offsets("Size")
    x,y=offsets("Position") if "Position" in p else (0,0)
    ax,ay=p.get("AnchorPoint",{}).get("value",[0,0])
    require(not p.get("Rotation"), "Rotierte Ebenen zuerst zurückdrehen")
    return [x-ax*w,y-ay*h,w,h]


def shift(n, dx, dy):
    p=n.setdefault("properties",{})
    v=p.get("Position",dim([0,0])).get("value")
    require(v and len(v)==4, "Dynamische Position kann nicht verschoben werden")
    p["Position"]=dim([v[0],v[1]+num(dx),v[2],v[3]+num(dy)])


def selection(doc, ids):
    require(isinstance(ids,list) and len(set(ids))==len(ids) and len(ids)>=2, "Mindestens zwei verschiedene IDs wählen")
    pairs=[locate(doc,key) for key in ids]
    parent=pairs[0][1]
    require(parent and all(p is parent for n,p in pairs),"Ebenen mit gleichem Elternknoten wählen")
    require(not any(c["className"] in LAYOUT for c in parent["children"]), "Auto-Layout steuert die Positionen dieser Ebenen")
    return parent, [c for c in parent["children"] if c["id"] in ids]


def arrange(doc, a):
    parent,nodes=selection(doc,a["ids"])
    rects=[box(n) for n in nodes]
    left,top=[min(r[k] for r in rects) for k in (0,1)]
    right,bottom=[max(r[k]+r[k+2] for r in rects) for k in (0,1)]
    if a["op"]=="group":
        group={"id":a["id"],"name":a.get("name","Gruppe"),"className":"Frame","children":nodes,
               "properties":{"Position":dim([left,top]),"Size":dim([right-left,bottom-top]),"BackgroundTransparency":1}}
        for n in nodes:
            shift(n,-left,-top)
        siblings=parent["children"]
        i=siblings.index(nodes[0])
        parent["children"]=[n for n in siblings if n not in nodes]
        parent["children"].insert(i,group)
        return
    if a["op"]=="align":
        side=a["edge"]
        require(side in ("left","right","top","bottom","centerX","centerY"),"Unbekannte Ausrichtung")
        for n,(x,y,w,h) in zip(nodes,rects):
            shift(n,{"left":left-x,"right":right-x-w,"centerX":(left+right-w)/2-x}.get(side,0),
                  {"top":top-y,"bottom":bottom-y-h,"centerY":(top+bottom-h)/2-y}.get(side,0))
        return
    require(a["axis"] in ["x","y"],"Achse x oder y")
    axis=int(a["axis"]=="y")
    pos=[left,top][axis]
    gap=([right,bottom][axis]-pos-sum(r[axis+2] for r in rects))/(len(nodes)-1)
    gap=num(a.get("gap",gap))
    for n,r in sorted(zip(nodes,rects),key=lambda t:t[1][axis]):
        delta=round(pos)-r[axis]
        shift(n,0 if axis else delta,delta if axis else 0)
        pos+=r[axis+2]+gap


def upsert(seq, value):
    i = next((i for i,b in enumerate(seq) if b["id"]==value["id"]),len(seq))
    seq[i:i+1]=[value]


def layer_locks(doc):
    locks = canvas_meta(doc, "locked")
    guarded = {}
    if locks:
        for n, parent in tree(base(doc)):
            owner = guarded.get(parent["id"]) if parent else None
            if owner or locks.get(n["id"]):
                guarded[n["id"]] = owner or n["id"]
    return guarded


def check_locks(doc, a):
    if not canvas_meta(doc, "locked"):
        return
    op = a["op"]
    if op in ("sheet","themes","import","action","animation","asset","state","token","rule"):
        return
    guarded = layer_locks(doc)
    def check(key):
        if key in guarded:
            raise Error(f"Ebene {key} ist durch {guarded[key]} gesperrt. Zuerst mit edit und locked:false entsperren.")
    if "parent" in a:
        check(a["parent"])
    if op in ("group","align","distribute"):
        for key in a["ids"]:
            check(key)
        return
    key = a.get("id")
    if op == "duplicate":
        # Reading a locked subtree is allowed. Copies inherit its explicit locks.
        _, parent = locate(doc, key)
        if "parent" not in a and parent:
            check(parent["id"])
        check(a.get("newId"))
        return
    if not (op == "edit" and a.get("locked") is False and guarded.get(key) == key):
        check(key)
    if op in ("remove","ungroup","layout","edit"):
        n, _ = locate(doc, key)
        managed = {"UIGradient": ("fill","gradient"), "UIStroke": ("stroke",), "UIShadow": ("shadow",), "UICorner": ("radius",),
                   "UIAspectRatioConstraint": ("aspect",), "UISizeConstraint": ("minSize","maxSize")}
        for child_node in n.get("children", []):
            cls = child_node["className"]
            if (op in ("remove","ungroup") or op == "layout" and (cls in LAYOUT or cls == "UIPadding")
                    or op == "edit" and any(k in a for k in managed.get(cls, ()))):
                for c, _ in tree([child_node]):
                    if canvas_meta(doc, "locked").get(c["id"]):
                        check(c["id"])


def apply(doc,a):
    op=a["op"]
    if op=="comment":
        return workbook.comment(doc,a)
    if op=="collection":
        import canvas_variables
        return canvas_variables.apply(doc,a)
    check_locks(doc,a)
    if canvas_meta(doc,"bindings"):
        import canvas_variables
        canvas_variables.check_edit(doc,a)
    workbook.capture(doc,a)
    if op=="fx":
        import canvas_fx
        return canvas_fx.apply(doc,a)
    if op=="guides":
        return canvas_guides.apply(doc,a)
    if op=="symbol":
        return workbook.symbol(doc,a)
    if op=="transition":
        return workbook.transition(doc,a)
    if op=="paintStack":
        return canvas_paints.apply(doc,a)
    if op=="richText":
        import canvas_text
        canvas_text.apply(doc,a)
        target,_=locate(doc,a["id"])
        for ref in canvas_meta(doc,"instances").values():
            for old,new in ref["map"].items():
                if new==target["id"]:
                    attrs=ref["overrides"].setdefault(old,{})
                    attrs.pop("text",None)
                    attrs.setdefault("properties",{}).update({k:target["properties"][k] for k in ("Text","RichText")})
        return
    if op=="menu":
        screen,_=locate(doc,a["id"])
        require(screen["className"]=="ScreenGui" and type(a["enabled"]) is bool,
                "menu benötigt eine ScreenGui und enabled")
        props=screen.setdefault("properties",{})
        services=doc.get("services",{})
        gui=services.get("GuiService",{})
        variables=doc.get("state",{}).get("variables",{})
        variable="menu"+digest(a["id"].encode())[:12]
        binding={"$state":variable}
        touch={**binding,"map":{"cases":[{"when":True,"value":False}],"default":True}}
        if a["enabled"]:
            require("Enabled" not in props and "TouchControlsEnabled" not in gui and variable not in variables,
                    "Vorhandene Screen- oder Touch-Bindung zuerst prüfen.")
            doc.setdefault("state",{}).setdefault("variables",{})[variable]={"type":"boolean","default":True,"source":"local"}
            props["Enabled"]=binding
            doc.setdefault("services",{}).setdefault("GuiService",{})["TouchControlsEnabled"]=touch
        else:
            require(props.get("Enabled")==binding and gui.get("TouchControlsEnabled")==touch,"Keine passende Menübindung")
            del props["Enabled"],gui["TouchControlsEnabled"]
            if not gui:
                del services["GuiService"]
            if not services:
                del doc["services"]
            # Keine fremden Verweise auf die Menüvariable lösen.
            if not any(x.get("variable")==variable for x in doc.get("actions",[])):
                variables.pop(variable,None)
                if not variables:
                    doc["state"].pop("variables",None)
                if not doc["state"]:
                    del doc["state"]
        return
    if op=="viewport":
        size=vector(a["size"])
        require(all(type(v) is int and 1<=v<=16384 for v in size["value"]), "Designgrösse 1 bis 16384 px")
        doc["meta"]["designViewport"]=size
        return
    if op=="sheet":
        upsert(doc.setdefault("stylesheets",[]),a["value"])
        return
    if op=="themes":
        doc["themes"]=a["value"]
        return
    if op=="import":
        require(a["file"].endswith(".design.json"),"Design-Bibliothek erwartet")
        doc["imports"]=[a["file"]]
        return
    if op in ("group","align","distribute"):
        return arrange(doc,a)
    if op in ("action","animation","asset"):
        if op == "asset":
            require(not any(old["id"] == a["value"]["id"] and old.get("source", {}).get("generatedBy") == VECTOR_SOURCE
                            for old in doc.get("assets", [])), "Vektorgrafik über vector bearbeiten")
        upsert(doc.setdefault(op+"s",[]),a["value"])
        return
    if op=="state":
        doc.setdefault("state",{}).setdefault("variables",{})[a["id"]]=a["value"]
        return
    if op in ("token","rule"):
        sheet=next((s for s in doc.get("stylesheets",[]) if s["id"]==a["sheet"]),None)
        require(sheet,"Lokales Stylesheet fehlt. Externe Design-Dateien separat bearbeiten.")
        if op=="token":
            sheet.setdefault("tokens",{})[a["key"]]=a["value"]
        else:
            upsert(sheet.setdefault("rules",[]),a["value"])
        return
    if op in ("create","component","query"):
        allowed={"op","id","parent","index","name"}
        if op=="query":
            allowed.add("conditions")
        else:
            allowed.update(STYLE | {"type","className","layout","styleLink"})
            if op=="component":
                allowed.add("component")
        extra=set(a)-allowed
        require(not extra,"Unbekannte Attribute: "+", ".join(sorted(extra)))
        t=a.get("type","frame")
        require(t in KINDS, "Unbekannter Ebenentyp")
        cls="StyleQuery" if op=="query" else a.get("className",KINDS[t])
        n={"className":cls,"id":a["id"],"name":a.get("name",a["id"])}
        if cls=="ScreenGui":
            doc.setdefault("screens",[])
            if "root" in doc:
                doc["screens"].append(doc.pop("root"))
            siblings=doc["screens"]
        else:
            parent,_=locate(doc,a["parent"])
            require("component" not in parent,"Instanzen werden über props bearbeitet")
            siblings=parent.setdefault("children",[])
        siblings.insert(a.get("index",len(siblings)),n)
        if op=="query":
            n["conditions"]=a["conditions"]
            return
        if op=="component":
            n["component"]=a["component"]
        elif cls=="ScreenGui":
            n["properties"]={"ScreenInsets":enum("ScreenInsets","CoreUISafeInsets")}
        elif cls in ("UITextSizeConstraint","UISizeConstraint","UIAspectRatioConstraint"):
            n["properties"]={}
        else:
            n["properties"]={"BorderSizePixel":0}
            if t in ("text","image","imageButton","group","scroll"):
                n["properties"]["BackgroundTransparency"]=1
            if t=="ellipse":
                a={**a,"radius":"full"}
        if "styleLink" in a:
            n["styleLink"]=a["styleLink"]
        style(n,a,doc)
        if "layout" in a:
            layout(n,a["layout"])
        return
    n,parent=locate(doc,a["id"])
    if op == "vector":
        if "edits" in a:
            from canvas_vectors import edit_scene
            scene=edit_scene(canvas_meta(doc,"vectors").get(n["id"]), a["edits"], node_task)
        else:
            scene=a["scene"]
        return prepare_vector(doc, n, scene)
    # An explicit native edit supersedes the richer preview attached to its owner.
    if (n["className"] == "UIGradient" and parent and
            (op in ("remove","reparent") or op == "edit" and a.get("properties"))):
        set_canvas_meta(doc, "paints", parent["id"], None)
    if op=="edit":
        require(not set(a)-STYLE-{"op","id","styleLink"},"Nicht unterstütztes Attribut in edit")
        if "styleLink" in a:
            n["styleLink"]=a["styleLink"]
        style(n,a,doc)
    elif op=="layout":
        layout(n,a)
    elif op=="link":
        n.setdefault("events",{})[a.get("event","Activated")]=a["actions"]
    elif op=="variant":
        require("component" in n,"Keine Komponenteninstanz")
        if "variant" in a:
            n["component"]["variant"]=a["variant"]
        n["component"].setdefault("props",{}).update(a.get("props",{}))
    elif op=="move":
        shift(n,a.get("dx",0),a.get("dy",0))
    elif op=="resize":
        style(n,{"size":a["size"]},doc)
    elif op=="duplicate":
        clone=copy.deepcopy(n)
        target=locate(doc,a["parent"])[0] if "parent" in a else parent
        require(target is not None,"Zielebene angeben")
        require("component" not in target,"Instanzen werden über props bearbeitet")
        nodes=list(tree([clone]))
        mapping={node["id"]:a["newId"]+("-"+node["id"] if i else "") for i,(node,_) in enumerate(nodes)}
        def remap(v):
            if isinstance(v,dict):
                if v.get("$type")=="Ref" and v.get("node") in mapping:
                    v["node"]=mapping[v["node"]]
                for x in v.values():
                    remap(x)
            elif isinstance(v,list):
                for x in v:
                    remap(x)
        remap(clone)
        for field in ("paints", "locked", "vectors", "stacks", "transitions", "guides", "fx","bindings","modeOverrides"):
            meta = canvas_meta(doc, field)
            for old, new in mapping.items():
                if old in meta:
                    set_canvas_meta(doc, field, new, copy.deepcopy(meta[old]))
        for node,_ in nodes:
            node["id"]=mapping[node["id"]]
        if "dx" in a or "dy" in a:
            shift(clone,a.get("dx",0),a.get("dy",0))
        style(clone,a,doc)
        target.setdefault("children",[]).append(clone)
    elif op in ("order","reparent","ungroup","remove"):
        require(parent is not None,"Diese Operation braucht eine untergeordnete Ebene")
        seq=parent["children"]
        index=seq.index(n)
        if op=="ungroup":
            x,y,_,_=box(n)
            require(n["className"]=="Frame" and not any(c["className"].startswith("UI") for c in n.get("children",[])),
                    "Nur einfache Gruppen auflösen")
            for c in n.get("children",[]):
                box(c)
                shift(c,x,y)
            seq[index:index+1]=n.get("children",[])
        elif op=="remove":
            seq.pop(index)
        else:
            target=locate(doc,a["parent"])[0] if op=="reparent" else parent
            require("component" not in target,"Instanzen werden über props bearbeitet")
            require(all(v is not target for v,_ in tree([n])),"Zyklische Elternbeziehung")
            seq.pop(index)
            items=target.setdefault("children",[])
            items.insert(a.get("index",len(items)),n)
            if "position" in a:
                style(n,{"position":a["position"]},doc)
        if op in ("remove","ungroup"):
            for key in ([c["id"] for c, _ in tree([n])] if op=="remove" else [n["id"]]):
                for field in ("paints", "locked", "vectors", "stacks", "transitions", "guides", "fx","bindings","modeOverrides","figImports"):
                    set_canvas_meta(doc, field, key, None)
    else:
        raise Error(f"Unbekannter Befehl: {op}")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshots(p):
    return Path(core.resolve(os.path.join(core.OUT_DIR,"history",digest(str(p).encode())[:24]),False))


@contextmanager
def commit_lock(p):
    """MCP und Web-Editor laufen in getrennten Prozessen. Die Sperre überlebt os.replace."""
    folder = snapshots(p)
    folder.mkdir(parents=True, exist_ok=True)
    # Nie löschen, sonst könnten zwei Prozesse unterschiedliche Dateien sperren.
    with (folder / ".commit.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        # Ein Schliessen des Handles gibt die Sperre auch im Fehlerfall frei.
        yield


def atomic(p,raw):
    p=Path(p)
    p.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=p.parent,prefix=".canvas-")
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(raw)
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def save_version(p, raw):
    key=digest(raw)
    dest=snapshots(p)/key
    if not dest.exists():
        atomic(dest,raw)
    return key


def docpath(path):
    p=Path(core.resolve(path))
    require(p.suffix==".json" and core._is_document(str(p)),"SwissUI-Dokument erwartet")
    require(not core._inside(str(p),os.path.realpath(os.path.join(core.ROOT,"schema","examples"))),
            "Beispiel zuerst mit rui_new kopieren")
    return p


@workbook.retry_merge
def transaction(a, *, max_bytes=None, observe=None, preview=None):
    with LOCK:
        p=docpath(a["path"])
        raw=p.read_bytes()
        rev=digest(raw)
        if a.get("revision",rev)!=rev:
            try:
                safe = workbook.compatible(p,a["revision"],raw,a)
            except (Error,ValueError,TypeError,AttributeError,KeyError,IndexError):
                safe = False
            require(safe,"Neuere Version vorhanden. Zuerst erneut lesen.")
        project=json.loads(raw)
        page_id=a.get("pageId",workbook.MAIN)
        doc=workbook.page(project,page_id)
        ops=a["ops"]
        require(isinstance(ops,list) and 0<len(ops)<=500,"1 bis 500 Operationen pro Aufruf")
        require(sum(isinstance(op, dict) and op.get("op") == "vector" for op in ops) <= 1,
                "Maximal eine Vektorszene pro Auftrag")
        pending = None
        had_vectors = bool(canvas_meta(doc, "vectors"))
        sync = None
        for i,op in enumerate(ops):
            try:
                require(isinstance(op,dict) and op.get("op") in OPS,"Unbekannte Operation")
                if op["op"]=="page":
                    require(len(ops)==1,"Seitenaktionen einzeln ausführen")
                    workbook.manage(project,op)
                    if op["action"] in ("create","duplicate"):
                        page_id=op["id"]
                    elif op["action"]=="remove" and op["id"]==page_id:
                        page_id=workbook.MAIN
                    doc=workbook.page(project,page_id)
                    continue
                if op["op"]=="figSync":
                    require(len(ops)==1,"Import einzeln ausführen")
                    sync=canvas_sync.reconcile(doc,op,a.get("dryRun",False))
                    if observe and all(v["key"] in op.get("decisions",{}) for v in sync["conflicts"]):
                        for sid in sync["created"]:
                            observe(doc,{"op":"create","id":sync["mapping"][sid]})
                        for sid in dict.fromkeys(v["source"] for v in sync["updated"]):
                            observe(doc,{"op":"edit","id":sync["mapping"][sid]})
                    continue
                prepared = apply(doc,op)
                if observe:
                    try:
                        observe(doc,op)
                    except (Error,TypeError,ValueError,KeyError,IndexError,AttributeError):
                        pass  # No pointer target for this operation.
                if op["op"] == "vector" and prepared:
                    pending = (prepared, canvas_meta(doc, "vectors")[op["id"]])
            except (Error, ValueError, TypeError, KeyError, AttributeError, IndexError) as e:
                raise Error(f"Operation {i+1} ({op.get('op') if isinstance(op,dict) else '?'}): {e}") from e
        workbook.synchronise(doc)
        if canvas_meta(doc,"collections") or canvas_meta(doc,"bindings"):
            import canvas_variables
            canvas_variables.synchronise(doc)
        if pending or had_vectors:
            prune_vector_assets(doc)
        scoped = "taskId" in a or "lease" in a
        if scoped:
            import canvas_tasks
            canvas_tasks.guard(p,a,raw,project)
        for imp in doc.get("imports",[]):
            core.resolve(os.path.join(p.parent,imp))
        result=core.validate_document(copy.deepcopy(workbook.standalone(project,page_id)),str(p))
        result.update(path=core.rel(str(p)),revision=rev,written=False,operations=len(ops),pageId=page_id)
        if sync is not None:
            result["sync"]=sync
        approximations = {key: paint["nativeReasons"] for key, paint in canvas_meta(doc, "paints").items()
                          if isinstance(paint, dict) and paint.get("nativeReasons")}
        approximations.update(canvas_paints.approximations(doc,approximations))
        if approximations:
            result["nativeApproximations"] = approximations
        if preview is not None and result["ok"] and a.get("dryRun"):
            preview(workbook.standalone(project,page_id))
        if not result["ok"] or a.get("dryRun"):
            return result
        def serialize():
            data=(json.dumps(project,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode()
            require(max_bytes is None or len(data)<=max_bytes,"Dokument überschreitet die Grössenbegrenzung des Editors")
            return data
        data = serialize()
        files = []
        if pending and pending[0] in doc.get("assets", []):
            # Erst nach der Validierung rendern. Währenddessen bleibt die Datei für andere Prozesse frei.
            asset, scene = pending
            rendered = vector_asset({"id":asset["id"], "scene":scene}, pending_files=files)
            asset["source"]["file"] = rendered["asset"]["source"]["file"]
            result["vector"] = {"asset":asset, "source":rendered["source"]}
            data = serialize()
        if raw!=data:
            with commit_lock(p):
                if p.read_bytes()!=raw:
                    raise workbook.CommitRace("Datei wurde zwischenzeitlich geändert")
                if scoped:
                    canvas_tasks.recheck(p,a)
                for file, payload in files:
                    atomic(file, payload)
                result["previous"]=save_version(p,raw)
                atomic(p,data)
                result.update(written=True,revision=digest(data))
                try:
                    import canvas_activity
                    canvas_activity.record(p, raw, doc, page_id, ops, result["previous"], result["revision"])
                except Exception:
                    # Die Änderung ist bereits gespeichert. Ein defekter Verlauf darf keinen Retry auslösen.
                    pass
        return result


def history(a):
    with LOCK:
        p=docpath(a["path"])
        raw=p.read_bytes()
        key=digest(raw)
        folder=snapshots(p)
        action=a["action"]
        if action=="save":
            save_version(p,raw)
        elif action=="restore":
            require(a["revision"]==key,"Neuere Version vorhanden")
            version=a["version"]
            require(re.fullmatch("[0-9a-f]{64}",version),"Ungültige Versions-ID")
            v=folder/version
            require(v.is_file() and not v.is_symlink(),"Version nicht gefunden")
            new=v.read_bytes()
            require(digest(new)==version,"Prüfsumme stimmt nicht")
            check=core.validate_document(json.loads(new),str(p))
            require(check["ok"],str(check["errors"]))
            with commit_lock(p):
                require(p.read_bytes()==raw,"Datei zwischenzeitlich verändert")
                save_version(p,raw)
                atomic(p,new)
            return {"written":True,"revision":version,"previous":key,"path":core.rel(str(p))}
        else:
            require(action=="list","list, save oder restore erwartet")
        files=[v for v in folder.glob("*") if re.fullmatch("[0-9a-f]{64}",v.name)]
        return {"revision":key,"versions":[{"version":v.name,"time":v.stat().st_mtime} for v in
                sorted(files,key=lambda v:-v.stat().st_mtime)[:100]]}


def inspect_fx(settings):
    """Leave geometry in the document instead of filling the MCP context with vertex data."""
    model = settings.get("model", {})
    mesh = model.get("mesh")
    if not mesh:
        return settings
    import canvas_model
    info = {**canvas_model.media_info(mesh), "points": len(mesh["points"]), "faces": len(mesh["faces"]),
            "fallbackFaces": len(mesh.get("fallback", {}).get("faces", []))}
    return {**settings, "model": {**{k: v for k,v in model.items() if k != "mesh"}, "meshInfo": info}}


def inspect(a):
    p=Path(core.resolve(a["path"]))
    raw=p.read_bytes()
    project=json.loads(raw)
    page_id=a.get("pageId",workbook.MAIN)
    doc=workbook.standalone(project,page_id)
    if a.get("resolved"):
        doc=workbook.resolved(str(p),page_id)
    reveal={}
    if "revealId" in a:
        _,reveal["view"]=canvas_reveal.project(doc,a["revealId"])
    ids=a.get("ids",[])
    search=a.get("search","").casefold()
    paints = canvas_meta(doc, "paints")
    vectors = canvas_meta(doc, "vectors")
    locks = layer_locks(doc)
    nodes=[{"id":n["id"],"name":n["name"],"type":n["className"],"parent":parent["id"] if parent else None,
            "children":[c["id"] for c in n.get("children",[])],
            "locked":n["id"] in locks,
            **({"lockedBy":locks[n["id"]]} if n["id"] in locks else {}),
            **({"gradient":paints[n["id"]]} if n["id"] in paints else {}),
            **({"vector":vectors[n["id"]]} if n["id"] in vectors else {}),
            **canvas_paints.inspect(doc,n["id"]),
            **canvas_guides.inspect(doc,n["id"]),
            **({"fx":inspect_fx(canvas_meta(doc,"fx")[n["id"]])} if n["id"] in canvas_meta(doc,"fx") else {}),
            **({"transitions":canvas_meta(doc,"transitions")[n["id"]]} if n["id"] in canvas_meta(doc,"transitions") else {}),
            **{k:n[k] for k in ("component","events","tags") if k in n},
            **({"properties":n.get("properties",{})} if ids or a.get("properties") else {})}
           for n,parent in tree(base(doc)) if (not ids or n["id"] in ids) and
           search in (n["name"]+" "+n["id"]+" "+n["className"]).casefold()]
    return {"revision":digest(raw),"layers":nodes,"count":len(nodes),**reveal,
            "pageId":page_id,"pages":workbook.catalogue(project),
            **{k:canvas_meta(doc,k) for k in ("masters","instances","comments","collections","bindings","modeOverrides") if canvas_meta(doc,k)},
            **({"figImports":{k:{"root":v["root"],"mapping":v["mapping"]} for k,v in canvas_meta(doc,"figImports").items()}} if canvas_meta(doc,"figImports") else {}),
            "stylesheets":[s["id"] for s in doc.get("stylesheets",[])],
            "imports":doc.get("imports",[]), "actions":[x["id"] for x in doc.get("actions",[])]}


def measure(a, *, out_dir=None, explore=None):
    path=a["path"]
    if "revealId" in a:
        doc=workbook.resolved(path,a.get("pageId",workbook.MAIN))
        doc,view=canvas_reveal.project(doc,a["revealId"])
        doc.pop("imports",None)
        args={k:v for k,v in a.items() if k not in ("revealId","ids","pageId")}
        folder=Path(core.OUT_DIR)/"views"
        folder.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            source=Path(tmp)/"view.json"
            source.write_text(json.dumps(doc,allow_nan=False),encoding="utf8")
            target=out_dir or folder/digest((str(path)+str(a.get("pageId"))+view["id"]).encode())[:20]
            response=measure({**args,"path":str(source)},out_dir=target,explore=explore)
        response["view"]=view
        for shot in response["images"]:
            shot["targetVisible"]=any(b["id"]==view["id"] for b in shot["layout"])
            if a.get("ids"):
                shot["layout"]=[b for b in shot["layout"] if b["id"] in a["ids"]]
        return response
    if a.get("pageId",workbook.MAIN)!=workbook.MAIN:
        with workbook.render_source(path,a["pageId"]) as temp:
            return measure({**a,"path":temp,"pageId":workbook.MAIN},out_dir=out_dir,explore=explore)
    devices=a.get("devices") or ["desktop","phone"]
    require(isinstance(devices,list) and len(devices)<=10,"Maximal zehn Geräte")
    for d in devices:
        if d not in core.DEVICES:
            m=re.fullmatch(r"(\d+)x(\d+)(-touch)?",d)
            require(m and all(1<=int(n)<=4096 for n in m.groups()[:2]),"Gerätegrösse ungültig")
    theme=a.get("theme")
    require(not theme or re.fullmatch(r"[a-zA-Z0-9_-]+",theme),"Ungültiges Theme")
    options={}
    if out_dir is not None:
        options["out_dir"]=str(out_dir)
    if "fxTimeMs" in a:
        require(type(a["fxTimeMs"]) is int and 0<=a["fxTimeMs"]<=3600000,"Ungültiger Zeitpunkt")
        options["fx_time_ms"]=a["fxTimeMs"]
    if explore or a.get("hitTest"):
        options["interaction"]=explore or {"hitTest":True}
    result=core.render(path,devices,theme,bool(a.get("play")),False,a.get("press"),measure=True,**options)
    ids=a.get("ids",[])
    resolved,errors=core.load_resolved(path)
    require(not errors,str(errors))
    parents={n["id"]:p["id"] for n,p in tree(base(resolved)) if p}
    for shot in result["images"]:
        visible=set(shot.pop("visible"))
        nodes=[b for b in shot["layout"] if b["id"] in visible and b.get("screenEnabled",True)]
        issues=[]
        buttons=[]
        images=[b for b in nodes if b["class"] in ("ImageLabel","ImageButton")]
        for b in nodes:
            x,y,w,h=(b[k] for k in ("x","y","w","h"))
            if x<-.5 or y<-.5 or x+w>shot["w"]+.5 or y+h>shot["h"]+.5:
                issues.append([b["id"],"ausserhalb des Viewports"])
            if b.get("tbW",0)>w+1 or b.get("tbH",0)>h+1:
                issues.append([b["id"],"Text grösser als Rahmen"])
            if b.get("text"):
                for pic in images:
                    if b.get("screen")!=pic.get("screen") or parents.get(b["id"])==pic["id"]:
                        continue
                    ix=min(x+w,pic["x"]+pic["w"])-max(x,pic["x"])
                    iy=min(y+h,pic["y"]+pic["h"])-max(y,pic["y"])
                    if ix>1 and iy>1 and ix*iy<.98*w*h:
                        issues.append([b["id"],"Schrift ragt teilweise in Bild",pic["id"]])
            if b["class"] in ("TextButton","ImageButton","TextBox"):
                if min(w,h)<44-1e-6:
                    issues.append([b["id"],"Klickfläche unter 44 px"])
                for other in buttons:
                    # Adjacent scaled edges can differ in their last floating-point digit.
                    if (min(x+w,other["x"]+other["w"])-max(x,other["x"])>1e-6 and
                            min(y+h,other["y"]+other["h"])-max(y,other["y"])>1e-6):
                        issues.append([b["id"],"überlappt",other["id"]])
                buttons.append(b)
        for hit in shot.get("hitTest",[]):
            if not hit["reached"]:
                issues.append([hit["id"],"Klickfläche nicht erreichbar",hit["blocker"]])
            elif hit["ratio"]<.8:
                issues.append([hit["id"],"Klickfläche teilweise verdeckt",hit["blocker"]])
        if "between" in a:
            shot["between"]=canvas_reveal.between(nodes,a["between"])
        shot.update(layout=[n for n in nodes if not ids or n["id"] in ids],issues=issues)
    return result


def node_task(script, payload, *args):
    import subprocess
    try:
        proc=subprocess.run([core._node(),os.path.join(core.HERE,script),*map(str,args)],
                            cwd=core.ROOT,timeout=90,input=json.dumps(payload,allow_nan=False).encode(),capture_output=True)
    except subprocess.TimeoutExpired as e:
        raise Error("Zeitlimit bei "+script) from e
    require(proc.returncode==0,proc.stderr.decode("utf8","replace")[:900])
    return proc.stdout


def vector_bytes(scene):
    require(isinstance(scene, dict), "Vektorszene als Objekt erwartet")
    require(all(type(scene[k]) is int and 1<=scene[k]<=2048 for k in ("width","height")),"1 bis 2048 Pixel je Seite")
    require(isinstance(scene["layers"],list) and 1<=len(scene["layers"])<=128,"1 bis 128 Ebenen")
    for layer in scene["layers"]:
        require(isinstance(layer, dict) and layer.get("type") in ("path","rect","ellipse","line","star","polygon"),
                "Unbekannte Vektorform")
        if layer["type"] == "path":
            require(isinstance(layer.get("d"), str) and layer["d"].strip(), "Pfaddaten fehlen")
        if "box" in layer:
            require(isinstance(layer["box"], list) and len(layer["box"]) == 4, "box erwartet [x,y,w,h]")
            for coordinate in layer["box"]:
                num(coordinate)
    raw=json.dumps(scene,sort_keys=True,allow_nan=False,ensure_ascii=False,indent=2).encode()
    require(len(raw)<=524288,"Maximal 512 KiB Vektordaten")
    return raw


def vector_references(obj, key):
    if isinstance(obj, dict):
        if isinstance(obj.get(key), str):
            yield obj[key]
        for sub in obj.values():
            yield from vector_references(sub, key)
    elif isinstance(obj, list):
        for sub in obj:
            yield from vector_references(sub, key)


def prepare_vector(doc, node, scene):
    """Zuerst native Referenzen prüfen. Der endgültige Dateiname hängt von den PNG-Bytes ab."""
    require(node["className"] in ("ImageLabel","ImageButton"), "vector benötigt ImageLabel oder ImageButton")
    key = node["id"]
    raw = vector_bytes(scene)
    current = node.get("properties", {}).get("Image", {})
    if (canvas_meta(doc, "vectors").get(key) == scene and isinstance(current, dict)
            and any(a.get("id") == current.get("asset") and a.get("source", {}).get("generatedBy") == VECTOR_SOURCE
                    for a in doc.get("assets", []))):
        return None
    # Eigene IDs auch bei langen Ebenennamen und kopierten Teilbäumen.
    stem = "vector-" + digest(key.encode() + b"\0" + raw)[:32]
    taken = set(vector_references(doc, "id"))
    name = stem
    index = 1
    while name in taken:
        index += 1
        name = f"{stem}-{index}"
    asset = {"id":name, "kind":"image", "source":{"generatedBy":VECTOR_SOURCE,
             "file":f"assets/vectors/{name}-0000000000000000.png"}}
    doc.setdefault("assets", []).append(asset)
    node.setdefault("properties", {})["Image"] = {"$type":"Content", "asset":name}
    set_canvas_meta(doc, "vectors", key, copy.deepcopy(scene))
    return asset


def prune_vector_assets(doc):
    # Historische Versionen und andere Dokumente können alte Dateien noch benötigen.
    if "assets" in doc:
        refs = set(vector_references(doc, "asset"))
        doc["assets"] = [a for a in doc["assets"] if a.get("source", {}).get("generatedBy") != VECTOR_SOURCE
                         or a["id"] in refs]
        if not doc["assets"]:
            doc.pop("assets")


def vector_asset(a, *, pending_files=None):
    import base64
    name=a["id"]
    require(re.fullmatch(r"[a-z][a-z0-9-]{0,60}",name),"ID in Kleinbuchstaben")
    scene=a["scene"]
    raw=vector_bytes(scene)
    data=base64.b64decode(node_task("vector.js",scene),validate=True)
    require(data.startswith(b"\x89PNG"),"Keine PNG-Daten")
    folder=Path(core.resolve("assets/vectors",False))
    base_name=name+"-"+digest(raw+data)[:16]
    file=folder/(base_name+".png")
    src=folder/(base_name+".json")
    for path, payload in ((file, data), (src, raw)):
        if pending_files is None:
            atomic(path, payload)
        else:
            pending_files.append((path, payload))
    return {"source":core.rel(str(src)), "asset":{"id":name,"kind":"image","source":{"file":core.rel(str(file))}},
            "width":scene["width"],"height":scene["height"]}


def bildstudio(a):
    p=Path(core.resolve(a["path"]))
    require(p.suffix.lower()==".swissui" and p.stat().st_size<201*1024**2,"SwissUI-Projekt erwartet")
    require(isinstance(a.get("ops",[]),list) and len(a.get("ops",[]))<=120,"Bis zu 120 Befehle")
    with LOCK, tempfile.TemporaryDirectory() as tmp:
        raw=p.read_bytes()
        rev=digest(raw)
        require(a.get("revision",rev)==rev,"Neue Version vorhanden")
        dest=Path(tmp)/"project.swissui"
        result=json.loads(node_task("bildstudio.mjs",a,p,dest))
        result.update(revision=rev,written=False)
        if a.get("ops") and not a.get("dryRun"):
            save=Path(core.resolve(a["out"],False))
            require(core._inside(str(save),os.path.realpath(core.OUT_DIR)),"Ausgabe unter out/ anlegen")
            require(save.suffix==".swissui" and not save.exists(),"Neuen .swissui-Ausgabepfad angeben")
            data=dest.read_bytes()
            save.parent.mkdir(exist_ok=True,parents=True)
            with save.open("xb") as fh:
                fh.write(data)
            result.update(path=core.rel(str(save)),revision=digest(data),written=True)
        return result


def library(a):
    """Gemeinsame Komponenten, Varianten und Token-Sammlungen."""
    p=Path(core.resolve(a["path"],False))
    require(p.name.endswith(".design.json"),"Datei muss auf .design.json enden")
    require(not core._inside(str(p),os.path.realpath(os.path.join(core.ROOT,"schema","examples"))),"Nur eigene Bibliotheken bearbeiten")
    with LOCK:
        raw=p.read_bytes() if p.exists() else None
        old=digest(raw) if raw else None
        data=json.loads(raw) if raw else {"designVersion":1,"name":a.get("name",p.name.split(".")[0]),"stylesheets":[]}
        if "ops" not in a:
            return {"revision":old,"library":data}
        require(a.get("revision")==old,"Vorhandene Bibliothek mit aktueller revision bearbeiten")
        for op in a["ops"]:
            if op["op"]=="component":
                data.setdefault("components",{})[op["name"]]=op["value"]
            elif op["op"]=="sheet":
                upsert(data["stylesheets"],op["value"])
            elif op["op"]=="themes":
                data["themes"]=op["value"]
            elif op["op"] in ("rule","token"):
                apply(data,op)
            else:
                raise Error("Erwartet component, sheet, themes, token oder rule")
        dm=core._design()
        errors=dm.schema_errors(data) or dm.definition_errors(data.get("components",{}))
        result={"ok":not errors,"errors":errors,"written":False,"revision":old}
        if errors or a.get("dryRun"):
            return result
        encoded=(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode()
        require((p.read_bytes() if p.exists() else None)==raw,"Bibliothek hat sich geändert")
        if raw:
            result["previous"]=save_version(p,raw)
        atomic(p,encoded)
        result.update(written=True,revision=digest(encoded))
        return result


def figma_import(a, *, plan_only=False):
    """Ein Figma-REST-Teilbaum wird in dieselben nativen Operationen übersetzt."""
    ops,notes,mapping=[],[],{}
    lock_after_build = []
    prefix=core.slug(a.get("prefix","fig"))[:24]
    require(prefix and prefix[0].isalpha(),"Präfix mit Buchstaben beginnen")
    def rgb(c):
        return "#"+"".join(f"{max(0,min(255,round(num(c[k])*255))):02X}" for k in "rgb")
    def build(node,parent,origin,depth):
        require(len(mapping)<480 and depth<60,"Auswahl in kleinere Teilbäume aufteilen")
        kind=node["type"]
        source_id=node["id"]
        require(source_id not in mapping,"Doppelte Figma-ID")
        key=prefix+"-"+str(len(mapping)+1)
        mapping[source_id]=key
        box=node.get("absoluteBoundingBox")
        require(box is not None,f"{source_id}: absoluteBoundingBox fehlt")
        x,y,w,h=(num(box[k]) for k in ("x","y","width","height"))
        paints=[p for p in node.get("fills",[]) if p.get("visible",True)]
        image=a.get("images",{}).get(source_id)
        t={"TEXT":"text","ELLIPSE":"ellipse","RECTANGLE":"rectangle","GROUP":"group","FRAME":"frame",
           "INSTANCE":"frame","COMPONENT":"frame","COMPONENT_SET":"group","SECTION":"group"}.get(kind)
        if image:
            t="image"
        elif t is None or any(p["type"]=="IMAGE" for p in paints):
            notes.append([source_id,"Grafik als Platzhalter. Existierende Asset-ID in images angeben."])
            t=t or "group"
        if kind in ("INSTANCE","COMPONENT","COMPONENT_SET"):
            notes.append([source_id,"Als Ebenen übernommen. Bei Bedarf mit der SwissUI-Bibliothek verbinden."])
        op={"op":"create","type":t,"parent":parent,"id":key,"name":node.get("name",key),
            "position":[round(x-origin[0]),round(y-origin[1])] if depth else a.get("position",[0,0]),
            "size":[max(1,round(w)),max(1,round(h))],"fill":None}
        if not node.get("visible",True):
            op["visible"]=False
        if image:
            op["image"]=image
        elif paints:
            paint=paints[0]
            if paint["type"]=="SOLID":
                op["ink" if t=="text" else "fill"]=rgb(paint["color"])
            elif paint["type"] in ("GRADIENT_LINEAR","GRADIENT_RADIAL","GRADIENT_ANGULAR","GRADIENT_DIAMOND") and t!="text":
                gradient_type = paint["type"][9:].lower()
                stops = [{"at": s["position"], "color": rgb(s["color"]), "opacity": s["color"].get("a", 1)}
                         for s in paint["gradientStops"]]
                handles = paint.get("gradientHandlePositions", [])
                gradient = {"type": gradient_type, "stops": stops}
                if len(handles) >= 2 and w > 0 and h > 0:
                    u, v = handles[:2]
                    dx, dy = (num(v["x"])-num(u["x"]))*w, (num(v["y"])-num(u["y"]))*h
                    angle = math.atan2(dy, dx)
                    length = math.hypot(dx, dy)
                    gradient["angle"] = math.degrees(angle)
                    if gradient_type == "linear":
                        gradient["center"] = [(u[k]+v[k])/2 for k in ("x","y")]
                        axis = abs(w*math.cos(angle)) + abs(h*math.sin(angle))
                        gradient["scale"] = [length/axis or 1, 1]
                    else:
                        gradient["center"] = [u["x"], u["y"]]
                        sx, sy = 2*length/w or 1, 1
                        if len(handles) >= 3:
                            tx, ty = (num(handles[2]["x"])-u["x"])*w, (num(handles[2]["y"])-u["y"])*h
                            sy = 2*math.hypot(tx,ty)/h or 1
                            if abs(dx*tx + dy*ty) > 1e-4*length*math.hypot(tx,ty):
                                notes.append([source_id, "Gescherten Verlauf auf rechtwinklige Achsen angenähert."])
                        gradient["scale"] = [sx, sy]
                else:
                    notes.append([source_id, "Fehlende Verlaufsgeometrie. Standardwerte verwendet."])
                if 2 <= len(stops) <= 20:
                    op["gradient"] = gradient
                else:
                    notes.append([source_id, "Verlauf ausserhalb des Bereichs von 2 bis 20 Stopps separat prüfen."])
            elif paint["type"]!="IMAGE":
                notes.append([source_id,"Fülltyp "+paint["type"]+" separat prüfen"])
        if node.get("cornerRadius") and t!="ellipse":
            op["radius"]=round(node["cornerRadius"])
        if node.get("clipsContent"):
            op["clip"]=True
        if node.get("rotation"):
            op["rotation"]=-math.degrees(node["rotation"])
            notes.append([source_id,"Rotierte Bounding Box prüfen"])
        strokes=[s for s in node.get("strokes",[]) if s.get("visible",True) and s["type"]=="SOLID"]
        if strokes:
            op["stroke"]={"color":rgb(strokes[0]["color"]),"width":node.get("strokeWeight",1)}
            align={"INSIDE":"Inner","CENTER":"Center","OUTSIDE":"Outer"}.get(node.get("strokeAlign"))
            if align:
                op["stroke"]["position"]=align
            if "opacity" in strokes[0]:
                op["stroke"]["opacity"]=strokes[0]["opacity"]
        opacity=node.get("opacity",1)*(paints[0].get("opacity",1) if paints else 1)
        if opacity!=1 and (t in ("text","image") or op.get("fill") or op.get("gradient")):
            op["opacity"]=opacity
        if t=="text":
            s=node.get("style",{})
            op.update(text=node.get("characters",""),fontSize=round(s.get("fontSize",16)),
                      weight="Bold" if s.get("fontWeight",400)>=650 else "Medium" if s.get("fontWeight",400)>=500 else "Regular",
                      wrap=True,align={"LEFT":"Left","RIGHT":"Right"}.get(s.get("textAlignHorizontal"),"Center"))
        if node.get("layoutMode") in ("HORIZONTAL","VERTICAL") and a.get("autoLayout",True):
            op["layout"]={"mode":"row" if node["layoutMode"]=="HORIZONTAL" else "column",
                          "padding":[round(node.get("padding"+k,0)) for k in ("Top","Right","Bottom","Left")],
                          "gap":round(node.get("itemSpacing",0)),"wrap":node.get("layoutWrap")=="WRAP"}
        ops.append(op)
        from canvas_fig import extra_paints
        ops.extend(extra_paints(node,key,notes,base=op,images=a.get("images",{})))
        if not image:
            for i,sub in enumerate(node.get("children",[])):
                pos=len(ops)
                build(sub,key,(x,y),depth+1)
                ops[pos]["z"]=i+1
                if "layout" in op:
                    ops[pos]["layoutOrder"]=i+1
        if node.get("locked"):
            lock_after_build.append({"op":"edit","id":key,"locked":True})
    build(a["node"],a["parent"],(0,0),0)
    if plan_only:
        return {"ops":ops+lock_after_build,"mapping":mapping,"review":notes}
    result=canvas_sync.perform(a,{"mapping":mapping,"ops":ops+lock_after_build})
    return {**result,"review":notes,
            "limitations":"Näherung aus absoluten Rahmen. Schriften, Constraints, Variablen und Prototyp-Aktionen separat prüfen."}


def flow(a):
    """Aktivierungen am gerenderten Dokument auswerten. Kein Spielcode, kein Serveraufruf."""
    steps=a["steps"]
    require(isinstance(steps,list) and 1<=len(steps)<=12,"1 bis 12 Schritte erwartet")
    device=a.get("device","phone")
    doc=workbook.resolved(a["path"],a.get("pageId",workbook.MAIN))
    actions={v["id"]:v for v in doc.get("actions",[])}
    variables=doc.get("state",{}).get("variables",{})
    trace=[]
    images=[]
    folder=Path(core.OUT_DIR,"flow")
    folder.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        path=Path(tmp)/"state.json"
        doc.pop("imports",None)
        theme=a.get("theme")
        def render(index):
            doc["meta"]["name"]="flow-"+core.slug(Path(a["path"]).stem)+"-"+str(index)
            path.write_text(json.dumps(doc),encoding="utf8")
            report=measure({"path":str(path),"devices":[device],"theme":theme,"play":a.get("play",False)})
            shot=report["images"][0]
            require(not shot["errors"],str(shot["errors"]))
            images.append(shot)
            return {n["id"] for n in shot["layout"]}
        visible=render(0)
        for i,step in enumerate(steps,1):
            key=step["id"]
            require(key in visible,f"Schritt {i}: {key} ist nicht sichtbar")
            n,_=locate(doc,key)
            require(n.get("properties",{}).get("Interactable",True) is not False,"Interaktion deaktiviert")
            events=n.get("events",{}).get(step.get("event","Activated"))
            require(events,f"Schritt {i}: kein solches Ereignis bei {key}")
            changed={}
            for name in events:
                act=actions[name]
                kind=act["kind"]
                if kind=="setTheme":
                    theme=act["theme"]
                    changed["theme"]=theme
                    continue
                require(kind in ("setState","toggleState"),f"{kind} wird nicht simuliert")
                var=variables[act["variable"]]
                require(var.get("source","local")=="local","Externe Variable kann nicht lokal geändert werden")
                value=not var.get("default",False) if kind=="toggleState" else act["value"]
                require(type(value) in (int,float,bool,str),"Nur primitive Zustandswerte werden simuliert")
                var["default"]=changed[act["variable"]]=value
                var.pop("mock",None)
            visible=render(i)
            missing=set(step.get("expect",[]))-visible
            unexpected=set(step.get("hidden",[]))&visible
            trace.append({"id":key,"actions":events,"changes":changed,"missing":sorted(missing),"unexpected":sorted(unexpected)})
            transition=canvas_meta(doc,"transitions").get(key,{}).get(step.get("event","Activated"))
            if transition:
                trace[-1]["transition"]=transition
            if missing or unexpected:
                return {"ok":False,"trace":trace,"images":images}
    return {"ok":True,"trace":trace,"images":images}


def tool(name, description, props, required=()):
    return {"name":"rui_"+name, "description":description,
            "inputSchema":{"type":"object","properties":props,"required":list(required)}}


S={"type":"string"}
B={"type":"boolean"}
L={"type":"array","items":S}
OBJ={"type":"object"}
WRITE={"path":S,"dryRun":B,"revision":S,"thread":S,
       "cursorColor":{"type":"string","pattern":"^#[0-9a-fA-F]{6}$","description":"Optionale Farbe des Agenten-Cursors als #RRGGBB."},
       "agent":{"type":"string","maxLength":48,"description":"Optionaler Kurzname für die lokale Canvas-Aktivität. Sonst wird der Thread angezeigt."}}
SELECTION={"path":S,"ids":L,"pageId":S,"revealId":{"type":"string",
           "description":"Temporäre Menüansicht für diese Ebene ermitteln. Keine Aktionen ausführen oder Werte speichern."}}
MEASURE={**SELECTION,"fxTimeMs":{"type":"integer","minimum":0,"maximum":3600000},"devices":L,"theme":S,"play":B,"press":S,"images":B,
         "between":{"type":"array","items":S,"minItems":2,"maxItems":2,
                    "description":"Abstand zwischen zwei sichtbaren Rahmen und deren Schnittfläche pro Gerät."},
         "hitTest":{"type":"boolean","description":"100 Browser-Trefferproben pro Schaltfläche inklusive blockierender Ebene."}}
TOOLS=[
    tool("animation","Skelettclip lokal als Roblox KeyframeSequence exportieren. preview liefert eine temporäre Studio-ID, plan prüft das aktuelle Konto. upload veröffentlicht genau einen Clip nur mit ausdrücklicher Freigabe für das Konto, revision, plan und confirmUpload:true und liefert die dauerhafte AnimationId. Identische Clips werden pro Benutzer wiederverwendet.",
         {"path":S,"id":S,"pageId":S,"clip":{"type":"integer","minimum":0,"maximum":31},"name":S,"revision":S,
          "action":{"enum":["export","preview","plan","upload"]},"plan":S,"confirmUpload":B},["path","id"]),
    tool("model_maps","Eine PBR-Karte eines importierten Modells hinzufügen, ersetzen oder mit remove:true entfernen. ORM ändert AO, Rauheit und Metallanteil gemeinsam. Standard dryRun. Zum Speichern revision und dryRun:false angeben.",
         {**WRITE,"id":S,"pageId":S,"animate":B,"taskId":S,"lease":S,"file":S,"remove":B,
          "role":{"enum":["normal","roughness","metalness","emissive","ao","orm"]}},["path","id","role"]),
    tool("model_import","Lokales 3D-Modell mit optionaler Gelenkanimation und UV-Farbtexturen importieren. files enthält Pfade zu BIN, MTL, PNG, JPEG, WebP. texture überschreibt die Farbtextur. pbr ordnet normal, metalness, roughness, ao, emissive und orm lokalen Bildpfaden zu. animation wählt einen Clip per Name. Zusammen 8 MiB. Abspielen über rui_fx mit clip (Index ab 0), playing, speed, loop, startMs. animationId (rbxassetid://…) verbindet den aktiven Clip mit dem Roblox Animator. Standard dryRun, Schreiben mit revision und dryRun:false.",
         {**WRITE,"file":S,"id":S,"pageId":S,"animate":B,"taskId":S,"lease":S,
          "files":{"type":"array","items":S,"maxItems":16},"texture":S,"animation":S,
          "pbr":{"type":"object","properties":{k:S for k in ("normal","roughness","metalness","emissive","ao","orm")},"additionalProperties":False},
          "maxFaces":{"type":"integer","minimum":4,"maximum":12000,"default":6000}},["path","id","file"]),
    tool("fx","Studio-FX-Katalog. Ohne path alle Vorlagen, Parameter und Grenzen. Mit path und id, kind und value einen Effekt via rui_canvas setzen, null entfernt ihn. Standard dryRun. Für mehrere Ebenen rui_canvas op fx verwenden.",
         {**WRITE,"id":S,"pageId":S,"kind":{"type":"string","enum":["material","texture","particles","model","chart","timeline","sound"]},"value":{"type":["object","null"]},"animate":B,"taskId":S,"lease":S}),
    tool("fig_file","Lokale .fig oder Figma-REST-JSON importieren. Ohne parent nur Übersicht. Für Aktualisierungen updateId und dryRun verwenden, Konflikte per decisions auflösen.",
         {**WRITE,"pageId":S,"file":S,"parent":S,"nodeId":S,"prefix":S,"updateId":S,"decisions":OBJ,"position":{"type":"array","items":{"type":"number"}},"autoLayout":B}, ["file"]),
    tool("flow","Prototyp als Zustandsfolge im Renderer prüfen. steps je mit id, optional event, expect und hidden (Ebenen-IDs). "
         "Simuliert lokale setState, toggleState und setTheme. Keine externen Signale oder Spielaktionen.",
         {"path":S,"pageId":S,"device":S,"theme":S,"play":B,"images":B,"steps":{"type":"array","items":OBJ}},["path","steps"]),
    tool("library","Gemeinsame .design.json lesen und versioniert ergänzen. Operationen component, sheet, token, rule, themes. Zum Ändern bestehender Dateien revision angeben.",
         {**WRITE,"name":S,"ops":{"type":"array","items":OBJ}},["path"]),
    tool("figma_import","Übernimmt einen Figma-REST-Teilbaum mit absoluteBoundingBox in ein natives Dokument. "
         "images ordnet Figma-IDs vorhandenen SwissUI-Asset-IDs zu. updateId=sync.root aktualisiert nach dryRun. decisions ordnet Konfliktschlüsseln local oder source zu.",
         {**WRITE,"pageId":S,"parent":S,"node":OBJ,"images":OBJ,"prefix":S,"updateId":S,"decisions":OBJ,"position":{"type":"array","items":{"type":"number"}},"autoLayout":B},
         ["path","parent","node"]),
    tool("canvas_help","Referenz, Grenzen und konkrete Beispiele für alle Zeichenwerkzeuge. Vor dem ersten Entwurf lesen.",{}),
    tool("inspect","Ebenenbaum mit gradient, vector, locked, lockedBy, Instanzen, Stylesheets und Versions-ID. Optional nach ids oder search filtern, resolved löst Komponenten auf. activity:false lässt den lokalen MCP-Verlauf weg.",
         {**SELECTION,"search":S,"resolved":B,"properties":B,"activity":B},["path"]),
    tool("canvas","Primäres Designwerkzeug. Native Roblox-Ebenen in einem validierten Schritt bauen. "
         "Funktionen und konkrete Argumente siehe rui_canvas_help. dryRun prüft ohne Schreiben, revision schützt vor Überschreiben.",
         {**WRITE,"pageId":S,"taskId":S,"lease":S,"merge":B,"animate":{"type":"boolean","description":"Live-Zeiger vor dem Speichern bei geöffneter Seite. Standard an. agent und cursorColor für die Sitzung angeben."},"ops":{"type":"array","minItems":1,"maxItems":500,"items":{
             "type":"object","required":["op"],"properties":{"op":{"type":"string","enum":OPS},"id":S,
             "parent":S,"ids":L,"type":{"type":"string","enum":list(KINDS)},"size":{"type":"array","items":{"type":"number"}},
             "position":{"type":"array","items":{"type":"number"}},"text":S,"name":S,"properties":OBJ,
             "z":{"type":["number","null"],"description":"Z-Index innerhalb des Elternrahmens. Höhere Werte liegen vorne. Bereits bei create oder symbol insert angeben."},
             "fill":{"type":["string","null"],"description":"Hintergrundfarbe als #RRGGBB oder null. Auch direkt bei symbol insert möglich."},
             "shadow":{"type":["object","null"],"description":"Nativer Schatten mit color, opacity 0–1, x, y, blur und spread. null entfernt ihn."},
             "locked":B,"gradient":{"type":["object","null"],"description":"linear, radial, angular oder diamond. angle in Grad ab rechts im Uhrzeigersinn, center [0.5,0.5], scale [1,1], 2–20 stops mit at, color als #RRGGBB und opacity. null entfernt den Verlauf."},
             "scene":{"type":"object","description":"vector setzt die editierbare Szene einer ImageLabel- oder ImageButton-Ebene. Eine Szene je Batch wie bei rui_vector mit width, height und layers."},
             "edits":{"type":"array","items":OBJ},"ranges":{"type":"array","items":OBJ},"action":S,"master":{"type":["string","null"]},"slot":S,"target":S,"variant":S,"author":S,"event":S,"kind":S,
             "collection":S,"property":S,"variable":S,"values":OBJ,"mode":{"type":["string","null"]},"modes":L,
             "grids":{"type":"array","items":OBJ},"lines":{"type":"array","items":OBJ},"rulers":B,
             "fills":{"type":["array","null"]},"effects":{"type":["array","null"]},"mask":{"type":["object","null"]},
             "adjustments":{"type":["array","null"],"maxItems":12,"items":{"type":"object"},"description":"paintStack-Korrekturen mit type, opacity, visible und optionaler selection. Parameter und Grenzen in rui_canvas_help."},
             "steps":{"type":"array","items":OBJ},"mapping":OBJ,"updateId":S,"decisions":OBJ,
             "layout":OBJ,"component":OBJ},"additionalProperties":True}}},["path","ops"]),
    tool("measure","Native UI auf mehreren Geräten rendern. Positionen, Textmasse, Überlappungen und zu kleine Touch-Ziele. Bilder standardmässig enthalten.",
         MEASURE,["path"]),
    tool("history","Lokale Versionsstände nativer Dokumente. restore braucht version (Ziel) und revision (aktuell).",
         {"path":S,"action":{"type":"string","enum":["list","save","restore"]},"revision":S,"version":S,"thread":S},
         ["path","action"]),
    tool("vector","Lokale Vektorgrafik aus Pfaden, Bézierkurven, Formen, Masken, Verläufen und Effekten. "
         "Liefert PNG, editierbare Quelldatei und asset für rui_canvas. Ohne externe Bilddienste.",
         {"id":S,"scene":{"type":"object","properties":{"width":{"type":"integer"},"height":{"type":"integer"},
          "layers":{"type":"array","items":OBJ}},"required":["width","height","layers"]}},["id","scene"]),
    tool("bildstudio","Ebenen und Geräteprüfungen eines .swissui-Projekts lesen, verschieben, skalieren, stapeln oder gestalten. "
         "Schreibt ausschliesslich eine neue Datei unter out. Quellpixel und Ausschnitt bleiben bestehen.",
         {**WRITE,"menu":S,"out":S,"ops":{"type":"array","items":OBJ}},["path"])
]


def dispatch(name,a,thread):
    if name=="rui_animation":
        import canvas_animation
        return canvas_animation.run(a),[]
    if name=="rui_model_maps":
        import canvas_model
        return canvas_model.change_maps(a,thread)
    if name=="rui_model_import":
        import canvas_model
        return canvas_model.import_model(a,thread)
    if name=="rui_fx":
        import canvas_fx
        if "path" not in a:
            require(not any(k in a for k in ("id","kind","value")), "path für Änderungen erforderlich")
            return canvas_fx.catalog(), []
        require("value" in a and "id" in a and "kind" in a,"id, kind und value erforderlich")
        require(a.get("dryRun",True) or a.get("revision"),"revision für Änderungen erforderlich")
        request={k:v for k,v in a.items() if k in WRITE or k in ("pageId","animate","taskId","lease")}
        request.setdefault("dryRun",True)
        request["ops"]=[{"op":"fx","id":a["id"],"kind":a["kind"],"value":a["value"]}]
        return dispatch("rui_canvas",request,thread)
    handlers={"rui_library":library,"rui_figma_import":figma_import,"rui_flow":flow,
              "rui_canvas":transaction,"rui_inspect":inspect,"rui_measure":measure,
              "rui_history":history,"rui_vector":vector_asset,"rui_bildstudio":bildstudio}
    if name=="rui_canvas_help":
        return Path(core.HERE,"CANVAS.md").read_text(encoding="utf8"),[]
    if name=="rui_fig_file":
        import canvas_fig
        handlers[name]=canvas_fig.mcp
    try:
        if name in ("rui_canvas", "rui_figma_import", "rui_fig_file"):
            import canvas_activity
            with canvas_activity.recording(thread, a.get("agent"), a.get("cursorColor")):
                if name=="rui_canvas":
                    import canvas_stream
                    data=canvas_stream.perform(a,thread,handlers[name])
                else:
                    data=handlers[name]({**a,"thread":thread})
        else:
            data=handlers[name](a)
        if name == "rui_inspect" and a.get("activity", True):
            import canvas_activity
            data["activity"] = canvas_activity.read(a["path"])
    except (ValueError,TypeError,AttributeError,IndexError) as e:
        raise Error("Ungültiger Designauftrag: "+str(e)) from e
    if data.get("written") and name in ("rui_canvas","rui_history","rui_figma_import","rui_fig_file"):
        focus=data.pop("_liveFocus",None)
        core.live(thread,data["path"],focus=focus,note="Version wiederhergestellt" if name=="rui_history" else "Design aktualisiert")
    paths=[]
    if name=="rui_vector":
        paths.append(data["asset"]["source"]["file"])
    if name in ("rui_measure","rui_flow") and a.get("images",True):
        paths.extend(img["out"] for img in data["images"])
    return data,[{"type":"image","data":core.image_b64(p),"mimeType":"image/png"} for p in paths]
