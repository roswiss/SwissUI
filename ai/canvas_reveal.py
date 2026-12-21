"""Standbild eines verborgenen Menüs. Keine Aktionen auslösen oder Bindungen speichern."""
from collections import defaultdict
from copy import deepcopy

import rui_core as core


def same(a,b):
    return type(a) is type(b) and a==b


def satisfies(rule,value):
    mapping=rule.get("map")
    if not mapping:
        return value is True
    match=next((item for item in mapping.get("cases",[]) if same(item["when"],value)),None)
    return (match["value"] if match else mapping.get("default")) is True


def project(doc, target):
    import rui_canvas as canvas
    result=deepcopy(doc)
    nodes={n["id"]:(n,parent) for n,parent in canvas.tree(canvas.base(result))}
    canvas.require(isinstance(target,str) and target in nodes,"Unbekannte Zielebene")
    chain=[]
    node=nodes[target][0]
    while node:
        chain.append(node)
        node=nodes[node["id"]][1]
    variables=result.get("state",{}).get("variables",{})
    rules=defaultdict(list)
    static=[]
    for node in reversed(chain):
        prop="Enabled" if node.get("className")=="ScreenGui" else "Visible"
        value=node.get("properties",{}).get(prop,True)
        if value is False:
            node["properties"][prop]=True
            static.append(node["id"])
        if isinstance(value,dict) and "$state" in value:
            rules[value["$state"]].append(value)
    chosen={}
    for name,conditions in rules.items():
        var=variables.get(name)
        canvas.require(var is not None,f"{name} ist nicht definiert")
        current=var.get("mock",var.get("default"))
        options=[current,var.get("default")]
        if var.get("type")=="boolean":
            options.extend([True,False])
        options.extend(case.get("when") for rule in conditions for case in rule.get("map",{}).get("cases",[]))
        for option in options:
            if type(option) in (int,float,bool,str) and all(satisfies(rule,option) for rule in conditions):
                chosen[name]=option
                var["default"]=option
                var.pop("mock",None)
                break
        else:
            raise core.RuiError(f"Für {name} ist kein gemeinsamer sichtbarer Zustand ableitbar")
    return result,{"id":target,"ancestors":[n["id"] for n in reversed(chain)],
                   "values":chosen,"staticOverrides":static,"temporary":True}


def between(boxes,ids):
    import rui_canvas as canvas
    canvas.require(isinstance(ids,list) and len(ids)==2 and all(isinstance(k,str) for k in ids)
                   and ids[0]!=ids[1],"between erwartet zwei verschiedene Ebenen-IDs")
    index={node["id"]:node for node in boxes}
    missing=[key for key in ids if key not in index]
    if missing:
        return {"missing":missing}
    a,b=(index[k] for k in ids)
    def gap(axis,size):
        return min(a[axis]+a[size],b[axis]+b[size])-max(a[axis],b[axis])
    w,h=gap("x","w"),gap("y","h")
    return {"ids":ids, "gapX":max(0,-w),"gapY":max(0,-h),"overlapArea":max(w,0)*max(h,0),
            "dx":b["x"]-a["x"],"dy":b["y"]-a["y"],"unit":"px"}
