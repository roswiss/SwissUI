#!/usr/bin/env python3
"""Baut die UI-Registry aus einem Roblox Full-API-Dump plus kuratierter Status-Ebene.

Aufruf: python3 -I build_registry.py <Full-API-Dump.json> <version.txt> <feature-status.json> <out.json>
Quelle Dump: https://raw.githubusercontent.com/MaximumADHD/Roblox-Client-Tracker/roblox/Full-API-Dump.json
"""
import json, sys, datetime

UI_ROOTS = {"GuiBase", "UIBase", "StyleBase"}
EXTRA_CLASSES = {
    "StyleLink": "styling", "StyleDerive": "styling", "StyleQuery": "styling",
    "ParticleEmitter2D": "effect", "AnimationPlayer": "animation",
    "WorldModel": "container", "Camera": "container",
    "TweenService": "service", "GuiService": "service", "TextService": "service",
    "AnimatedImageService": "service", "CollectionService": "service",
    "UserInputService": "service", "LocalizationService": "service",
    "StarterGui": "service", "Font": None,
}
EXCLUDE = {"PluginGui", "DockWidgetPluginGui", "QWidgetPluginGui", "GuiMain"}
ROLE_BY_CLASS = {
    "ScreenGui": "layer", "BillboardGui": "layer", "SurfaceGui": "layer", "AdGui": "layer",
    "SurfaceGuiBase": "layer", "LayerCollector": "layer",
    "Frame": "element", "TextLabel": "element", "TextButton": "element", "TextBox": "element",
    "ImageLabel": "element", "ImageButton": "element", "VideoFrame": "element", "ViewportFrame": "element",
    "InputActionLabel": "element", "TextChannelWindow": "element", "VideoDisplay": "element",
    "CanvasGroup": "container", "ScrollingFrame": "container", "Path2D": "element",
    "UIListLayout": "layout", "UIGridLayout": "layout", "UIPageLayout": "layout", "UITableLayout": "layout",
    "UIFlexItem": "layout", "UIPadding": "layout", "UIScale": "responsive",
    "UIAspectRatioConstraint": "constraint", "UISizeConstraint": "constraint", "UITextSizeConstraint": "constraint",
    "UICorner": "modifier", "UIStroke": "modifier", "UIGradient": "modifier", "UIShadow": "modifier", "UIBlur": "modifier",
    "UIDragDetector": "interaction",
    "StyleSheet": "styling", "StyleRule": "styling",
}

def main(dump_path, version_path, status_path, out_path):
    dump = json.load(open(dump_path, encoding="utf-8"))
    version = open(version_path, encoding="utf-8").read().strip()
    overlay = json.load(open(status_path, encoding="utf-8"))
    classes = {c["Name"]: c for c in dump["Classes"]}

    def chain(name):
        out = []
        while name and name in classes and name != "<<<ROOT>>>":
            out.append(name); name = classes[name]["Superclass"]
        return out

    selected = {}
    for name in classes:
        if name in EXCLUDE: continue
        ch = chain(name)
        if "GuiBase3d" in ch: continue  # 3D-Handles/Adornments sind keine Game-UI
        if UI_ROOTS & set(ch) or name in EXTRA_CLASSES:
            selected[name] = ch

    # Status-Lookup aus Overlay
    cls_status, mem_status = {}, {}
    for fid, f in overlay["features"].items():
        info = {"feature": fid, "status": f["status"], "since": f.get("since"), "confidence": f.get("confidence")}
        for c in f.get("classes", []): cls_status[c] = info
        for m in f.get("members", []): mem_status[m] = info

    enums_used, out_classes = set(), {}
    for name, ch in sorted(selected.items()):
        c = classes[name]; tags = c.get("Tags") or []
        st = cls_status.get(name)
        if not st:
            if "Deprecated" in tags: st = {"status": "deprecated", "confidence": "high"}
            elif "NotBrowsable" in tags and "NotCreatable" not in tags: st = {"status": "unreleased", "confidence": "low", "note": "nur aus NotBrowsable-Tag abgeleitet"}
            elif "Service" in tags or "NotCreatable" in tags: st = {"status": "release", "confidence": "low"}
            else: st = {"status": "release", "confidence": "low", "note": "nicht kuratiert, aus Dump angenommen"}
        props, events, methods = [], [], []
        for m in c["Members"]:
            mt = m["MemberType"]; mtags = [t for t in (m.get("Tags") or []) if isinstance(t, str)]
            if mt == "Property":
                vt = m["ValueType"]
                if vt.get("Category") == "Enum": enums_used.add(vt["Name"])
                sec = m.get("Security", {})
                scriptable = "NotScriptable" not in mtags and sec.get("Read") == "None"
                ser = m.get("Serialization", {})
                p = {
                    "name": m["Name"], "type": vt["Name"], "typeCategory": vt.get("Category"),
                    "group": m.get("Category"), "tags": mtags,
                    "default": None if str(m.get("Default", "")).startswith("__api_dump") else m.get("Default"),
                    "scriptable": scriptable, "readOnly": "ReadOnly" in mtags,
                    "saves": bool(ser.get("CanSave")), "deprecated": "Deprecated" in mtags,
                }
                # editable = darf die KI / der Editor setzen
                p["editable"] = scriptable and not p["readOnly"] and not p["deprecated"] and "Hidden" not in mtags and p["saves"]
                if name == "StyleQuery" and m["Name"] in ("MinSize","MaxSize","AspectRatioRange","PreferredInput","PreferredTextSize","ReducedMotionEnabled","ViewportDisplaySize"):
                    p["editable"] = True; p["access"] = "SetCondition"
                ms = mem_status.get(f"{name}.{m['Name']}")
                if ms: p["status"] = ms
                elif "NotBrowsable" in mtags: p["status"] = {"status": "unreleased", "confidence": "low"}
                props.append(p)
            elif mt == "Event":
                if "Deprecated" not in mtags and m.get("Security") in ("None", None): events.append(m["Name"])
            elif mt in ("Function", "Callback"):
                if "Deprecated" not in mtags and m.get("Security") in ("None", None): methods.append(m["Name"])
        out_classes[name] = {
            "superclass": c["Superclass"], "inherits": ch[1:], "tags": tags,
            "creatable": "NotCreatable" not in tags and "Service" not in tags,
            "role": ROLE_BY_CLASS.get(name) or EXTRA_CLASSES.get(name) or "base",
            "status": st, "properties": props, "events": events, "methods": methods,
        }

    # Enums transitiv inkl. Methoden-Parameter nicht nötig, nur Properties
    enums = {e["Name"]: [{"name": i["Name"], "value": i["Value"], **({"deprecated": True} if "Deprecated" in (i.get("Tags") or []) else {})} for i in e["Items"]]
             for e in dump["Enums"] if e["Name"] in enums_used}

    out = {
        "registryFormat": 1,
        "source": {"dump": "MaximumADHD/Roblox-Client-Tracker Full-API-Dump.json", "robloxVersion": version, "dumpFormat": dump.get("Version")},
        "generatedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "statusLegend": overlay["statusValues"],
        "features": overlay["features"],
        "classes": out_classes, "enums": enums,
    }
    json.dump(out, open(out_path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    n_props = sum(len(c["properties"]) for c in out_classes.values())
    n_edit = sum(1 for c in out_classes.values() for p in c["properties"] if p["editable"])
    print(f"{len(out_classes)} Klassen, {n_props} Properties ({n_edit} editierbar), {len(enums)} Enums")

if __name__ == "__main__":
    main(*sys.argv[1:5])
