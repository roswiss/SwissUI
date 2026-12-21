"""Reconcile native layers by Figma node ID. Never match labels or sibling indices."""
from copy import deepcopy
import hashlib
import json
import re

import rui_core as core

MODIFIERS = {"UIGradient":"fill", "UIStroke":"stroke", "UICorner":"corner",
             "UIListLayout":"layout", "UIGridLayout":"layout", "UIPadding":"layout"}
FILL = {"BackgroundColor3", "BackgroundTransparency"}
MARKS = {"paints":"fill", "stacks":"effects", "locked":"lock"}


def check(value, message):
    if not value:
        raise core.RuiError(message)


def stamp(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                                     separators=(",",":")).encode()).hexdigest()[:24]


def attributes(doc, node, parent):
    """Treat a native fill, its preview paint and gradient as one editable attribute."""
    import rui_canvas as c
    result={"name":node.get("name"),"class":node["className"],"parent":parent}
    for k,v in node.get("properties",{}).items():
        result.setdefault("fill" if k in FILL else k,{})[k]=v
    for n in node.get("children",[]):
        field=MODIFIERS.get(n["className"])
        if field:
            result.setdefault(field,{}).setdefault("@children",[]).append(n)
    for field,group in MARKS.items():
        value=c.canvas_meta(doc,field).get(node["id"])
        if field=="stacks" and value and "adjustments" in value:
            result["adjustments"]=value["adjustments"]
            value={k:v for k,v in value.items() if k!="adjustments"} or None
        if value is not None:
            result.setdefault(group,{})["@"+field]=value
    return result


def assign(doc, node, field, value):
    import rui_canvas as c
    if field=="name":
        node["name"]=value
        return
    properties=node.setdefault("properties",{})
    for k in FILL if field=="fill" else (field,):
        properties.pop(k,None)
    if field in MODIFIERS.values():
        kids=[n for n in node.get("children",[]) if MODIFIERS.get(n["className"])!=field]
        kids.extend((value or {}).get("@children",[]))
        if kids or "children" in node:
            node["children"]=kids
    for attr,group in MARKS.items():
        if group==field:
            entry=(value or {}).get("@"+attr)
            if attr=="stacks":
                adjustments=c.canvas_meta(doc,"stacks").get(node["id"],{}).get("adjustments")
                if adjustments:
                    entry={**(entry or {}),"adjustments":adjustments}
            c.set_canvas_meta(doc,attr,node["id"],entry)
    for k,v in (value or {}).items():
        if not k.startswith("@"):
            properties[k]=v


def preview(value):
    if isinstance(value,dict) and len(value)==1:
        value=next(iter(value.values()))
    if isinstance(value,dict) and "$type" in value:
        value=value.get("value",value)
    return json.dumps(value,ensure_ascii=False,separators=(",",":"))[:140] if value is not None else "–"


def perform(args,plan):
    import rui_canvas as c
    import canvas_stream
    payload={k:args[k] for k in ("path","revision","pageId","dryRun","agent","cursorColor","animate") if k in args}
    item={"op":"figSync", "mapping":plan["mapping"], "steps":plan["ops"],
          **{k:args[k] for k in ("updateId","decisions") if k in args}}
    result=canvas_stream.perform({**payload,"ops":[item]},args.get("thread","Figma"),c.transaction)
    return {**{k:v for k,v in plan.items() if k!="ops"},**result,"mapping":result["sync"]["mapping"]}


def build(doc, op, previous, root_parent, occupied):
    """Materialise the normal importer plan in a separate, inert tree."""
    import rui_canvas as c
    steps=op["steps"]
    mapping=op["mapping"]
    check(isinstance(steps,list) and 0<len(steps)<=500 and isinstance(mapping,dict)
          and 0<len(mapping)<=480, "Ungültiger Figma-Auftrag")
    check(all(isinstance(k,str) and 0<len(k)<=180 and isinstance(v,str) and
              re.fullmatch("[a-z][a-z0-9-]{0,47}",v) for k,v in mapping.items()),
          "Ungültige Quell-ID oder Ebenen-ID")
    inverse={v:k for k,v in mapping.items()}
    check(len(inverse)==len(mapping),"Doppelte Ziel-ID")
    old=previous.get("mapping",{})
    ids={}
    reserved=occupied|set(old.values())
    for key,target in mapping.items():
        if key in old:
            ids[key]=old[key]
        elif not previous:
            check(target not in reserved, "ID bereits vergeben. Anderes Präfix oder updateId verwenden.")
            ids[key]=target
        else:
            ids[key]="fig-"+stamp([previous["root"],old[previous["root"]],key])[:16]
            attempt=1
            while ids[key] in reserved:
                ids[key]="fig-"+stamp([old[previous["root"]],key,attempt])[:16]
                attempt+=1
        reserved.add(ids[key])
    scratch={"root":{"className":"ScreenGui","id":root_parent},"assets":doc.get("assets",[])}
    seen=set()
    for i,step in enumerate(steps):
        key=inverse[step["id"]]
        a={**step,"id":ids[key]}
        if a["op"]=="create":
            check(a.get("type") in ("text","frame","rectangle","ellipse","group","image") and
                  not set(a)-{"op","id","name","type","parent","position","size","fill","ink","image","gradient",
                              "radius","clip","rotation","stroke","opacity","text","fontSize","weight","wrap",
                              "align","layout","layoutOrder","z","visible"}, "Unbekannte Figma-Eigenschaft")
            check(key not in seen,"Doppelte Quell-ID")
            if i:
                parent=inverse[a["parent"]]
                check(parent in seen,"Übergeordnete Ebene fehlt")
                a["parent"]=ids[parent]
            else:
                a["parent"]=root_parent
            seen.add(key)
        else:
            check(key in seen and (a["op"]=="paintStack" or a=={"op":"edit","id":ids[key],"locked":True}),
                  "Ungültiger Figma-Schritt")
        c.apply(scratch,a)
    check(len(seen)==len(mapping),"Quell- und Zielanzahl weichen ab")
    return scratch,ids


def reconcile(doc, op, dry):
    import rui_canvas as c
    check(not set(op)-{"op","steps","mapping","updateId","decisions"},"Unbekanntes Importfeld")
    target=op.get("updateId")
    links=c.canvas_meta(doc,"figImports")
    check(not target or target in links,"Die Verknüpfung fehlt auf dieser Seite")
    previous=links.get(target,{})
    current={n["id"]:(n,p) for n,p in c.tree(c.base(doc))}
    check(isinstance(op.get("mapping"),dict) and isinstance(op.get("steps"),list) and op["steps"],"Importplan fehlt")
    first=op["steps"][0]
    source=next((k for k,v in op["mapping"].items() if v==first["id"]),None)
    check(source,"Quellrahmen fehlt")
    check(not previous or previous["root"]==source,"Anderer Quellrahmen ausgewählt")
    check(not target or target in current,"Importierte Haupt-Ebene fehlt")
    parent=current[target][1]["id"] if target else first["parent"]
    check(parent in current and not current[parent][0]["className"].startswith("UI"),"Ungeeignetes Einfügeziel")
    root,ids=build(doc,op,previous,parent,set(current))
    proposed={n["id"]:(n,p) for n,p in c.tree(c.base(root))}
    key_by_id={v:k for k,v in ids.items()}
    ordered=[n["id"] for n,p in c.tree(c.base(root)) if n["id"] in key_by_id]
    snapshot={}
    conflicts=[]
    kept=[]
    inserted=[]
    removed=[]
    updated=[]
    decisions=op.get("decisions",{})
    check(isinstance(decisions,dict) and all(s in ("local","source") for s in decisions.values()),
          "Ungültige Konfliktentscheidung")
    guarded=c.layer_locks(doc)
    instance_ids={k for ref in c.canvas_meta(doc,"instances").values() for k in ref["map"].values()}
    protected=set(guarded)|instance_ids
    def report(sid,field,why):
        kept.append({"source":sid,"field":field,"reason":why})

    for node_id in ordered:
        sid=key_by_id[node_id]
        node,p=proposed[node_id]
        remote=attributes(root,node,p["id"])
        baseline=previous.get("fields",{}).get(sid,{})
        hashes=snapshot[sid]={k:stamp(v) for k,v in remote.items()}
        if node_id not in current:
            if baseline:
                report(sid,"layer","Lokal gelöscht")
                continue
            if p["id"] in protected or p["id"] not in current:
                raise core.RuiError("Die Zielebene für "+sid+" fehlt oder ist gesperrt")
            clone=deepcopy({k:v for k,v in node.items() if k!="children"})
            mods=[n for n in node.get("children",[]) if n["className"].startswith("UI")]
            if mods:
                clone["children"]=deepcopy(mods)
            destination=current[p["id"]][0]
            check("component" not in destination,"Keine neuen Kinder in einer Instanz")
            destination.setdefault("children",[]).append(clone)
            current[node_id]=(clone,destination)
            for attr in MARKS:
                v=c.canvas_meta(root,attr).get(node_id)
                if v is not None:
                    c.set_canvas_meta(doc,attr,node_id,deepcopy(v))
            inserted.append(sid)
            continue
        local,local_parent=current[node_id]
        before=attributes(doc,local,local_parent["id"])
        if local["className"]!=node["className"] or "component" in local:
            report(sid,"class","Geänderter Ebenentyp bleibt lokal")
            snapshot[sid]=baseline
            continue
        if previous and node_id==target:
            # The document owns its placement. Source-file bounds have a different origin.
            for key in ("parent","Position"):
                if key in baseline:
                    hashes[key]=baseline[key]
        bindings=c.canvas_meta(doc,"bindings").get(node_id,{})
        for key in sorted(set(hashes)|set(baseline)):
            if key=="class" or previous and node_id==target and key in ("parent","Position"):
                continue
            old=baseline.get(key)
            local_value=before.get(key)
            incoming=remote.get(key)
            here=stamp(local_value) if key in before else None
            there=hashes.get(key)
            if here==there:
                continue
            if old==there:
                if here!=old:
                    report(sid,key,"Lokal bearbeitet")
                continue
            def defer():
                if old is None:
                    hashes.pop(key,None)
                else:
                    hashes[key]=old
            if (node_id in protected or any(n["id"] in guarded for n in local.get("children",[])
                if MODIFIERS.get(n["className"])==key) or key in bindings or
                (key=="fill" and set(bindings)&FILL) or key=="Text" and local.get("properties",{}).get("RichText")
                or key=="Image" and node_id in c.canvas_meta(doc,"vectors")
                or isinstance(local_value,dict) and any(isinstance(v,dict) and ("$state" in v or "$token" in v)
                                                      for v in local_value.values())):
                report(sid,key,"Gesperrt, verknüpft oder formatiert")
                defer()
                continue
            if key=="parent":
                report(sid,key,"Geänderte Verschachtelung separat prüfen")
                defer()
                continue
            if here!=old:
                token=stamp([sid,key,old,here,there])
                conflicts.append({"key":token,"source":sid,"id":node_id,"name":local["name"],
                                  "field":key,"local":preview(local_value),"sourceValue":preview(incoming)})
                if decisions.get(token)!="source":
                    continue
            assign(doc,local,key,deepcopy(incoming))
            updated.append({"source":sid,"field":key})

    # Remove only pristine leaves. Local elements, bindings and descendants are retained.
    stale={v:k for k,v in previous.get("mapping",{}).items() if k not in ids}
    for n,p in reversed(list(c.tree(c.base(doc)))):
        node_id=n["id"]
        sid=stale.get(node_id)
        if not sid:
            continue
        unchanged=previous["fields"][sid]=={k:stamp(v) for k,v in attributes(doc,n,p["id"]).items()}
        extra=any(k not in ("name","properties","id","className","children") for k in n)
        linked=any(node_id in c.canvas_meta(doc,attr) for attr in
                   ("guides","bindings","modeOverrides","masters","instances","transitions","vectors","figImports"))
        annotated=any(v.get("target")==node_id for v in c.canvas_meta(doc,"comments").values())
        if (not unchanged or extra or linked or annotated or node_id in protected or
            any(m["className"] not in MODIFIERS or m["id"] in protected for m in n.get("children",[]))):
            report(sid,"layer","Aus Vorlage entfernt, lokale Ebene behalten und getrennt")
        else:
            c.apply(doc,{"op":"remove","id":node_id})
            removed.append(sid)
    check(dry or all(row["key"] in decisions for row in conflicts),
          "Konflikte beim Import. Mit dryRun prüfen und decisions für jede Abweichung angeben.")
    c.set_canvas_meta(doc,"figImports",ids[source],{"root":source,"mapping":ids,"fields":snapshot})
    return {"root":ids[source],"mapping":ids,"created":inserted,"updated":updated,"removed":removed,
            "conflicts":conflicts,"kept":kept}
