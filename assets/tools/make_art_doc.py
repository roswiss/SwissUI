"""Erzeugt documents/inventory-ui-art.json: Inventar-Dokument mit den ChatGPT-Grafiken."""
import copy, json, sys
src, slices_path, out = sys.argv[1], sys.argv[2], sys.argv[3]
d = json.load(open(src, encoding="utf-8"))
slices = json.load(open(slices_path))
d["meta"] = dict(d.get("meta", {}))
d["meta"]["name"] = (d["meta"].get("name") or "InventoryUI") + " (Grafiken)"
d["meta"]["description"] = "Inventar-Nachbau mit den ChatGPT-Grafiken aus assets/ (Icons, Seltenheits-Symbole, 9-Slice-Rahmen, Galaxy-Hintergrund)."

V2 = lambda x, y: {"$type": "Vector2", "value": [x, y]}
U2 = lambda a, b, c, e: {"$type": "UDim2", "value": [a, b, c, e]}
EN = lambda e, v: {"$type": "Enum", "enum": e, "value": v}
C = lambda a: {"$type": "Content", "asset": a}

ICONS = ["icon-atk", "icon-spd", "icon-rng", "icon-unequip", "icon-sell", "icon-feed", "icon-view", "icon-search",
         "icon-close", "icon-capacity", "icon-currency"]
RAR = ["common", "rare", "epic", "legendary", "secret"]
assets = [a for a in d.get("assets", [])]
for i in ICONS + [f"rarity-{r}" for r in RAR]:
    assets.append({"id": i, "kind": "image", "name": i, "size": V2(256, 256),
                   "source": {"file": f"assets/icons/{i}@256.png", "generatedBy": "chatgpt"}})
for r in RAR:
    assets.append({"id": f"frame-{r}", "kind": "image", "name": f"frame-{r}", "size": V2(256, 256),
                   "source": {"file": f"assets/frames/frame-{r}@256.png", "generatedBy": "chatgpt"}})
assets.append({"id": "bg-galaxy", "kind": "image", "name": "bg-galaxy", "size": V2(1920, 1080),
               "source": {"file": "assets/backgrounds/bg-galaxy-1920x1080.jpg", "generatedBy": "chatgpt"}})
d["assets"] = assets

idx, parent = {}, {}
def walk(n, p=None):
    idx[n["id"]] = n; parent[n["id"]] = p
    for c in n.get("children", []): walk(c, n)
walk(d["root"])

def to_image(nid, size=None, image=None, drop_children=True, tags=None):
    n = idx[nid]
    n["className"] = "ImageLabel"
    pr = n.setdefault("properties", {})
    pr["BackgroundTransparency"] = 1
    pr["ScaleType"] = EN("ScaleType", "Fit")
    for k in ("Rotation",): pr.pop(k, None)
    if size: pr["Size"] = size
    if image: pr["Image"] = C(image)
    if drop_children: n["children"] = []
    if tags is not None: n["tags"] = tags

def img_node(nid, name, props, tags=None):
    n = {"id": nid, "className": "ImageLabel", "name": name, "properties": dict({"BackgroundTransparency": 1, "ScaleType": EN("ScaleType", "Fit")}, **props), "children": []}
    if tags: n["tags"] = tags
    return n

# Hintergrund
bd = idx["backdrop"]
bd["children"].insert(1, img_node("backdrop-art", "Galaxy", {"Size": U2(1, 0, 1, 0), "ScaleType": EN("ScaleType", "Crop"), "Image": C("bg-galaxy")}))
# Stat-Icons und Aktions-Icons: Bild per StyleRule je nach Schluessel
idx["stat-row"]["tags"] = idx["stat-row"].get("tags", []) + [{"$state": "stat.key"}]
to_image("stat-icon", size=U2(0, 42, 0, 42))
idx["action-btn"]["tags"] = idx["action-btn"].get("tags", []) + [{"$state": "act.id"}]
to_image("action-icon", size=U2(0, 42, 0, 42))
# Suche
srch = idx["search"]
srch["children"] = [c for c in srch["children"] if c["id"] not in ("mag-ring", "mag-handle")]
srch["children"].insert(0, img_node("search-icon", "SearchIcon", {"Position": U2(0, 34, 0.5, 0), "AnchorPoint": V2(0.5, 0.5), "Size": U2(0, 46, 0, 46), "Image": C("icon-search")}, ["SearchIcon"]))
# Schliessen
cb = idx["close-btn"]; cb["properties"]["Text"] = ""
cb["children"].append(img_node("close-icon", "Icon", {"Position": U2(0.5, 0, 0.5, 0), "AnchorPoint": V2(0.5, 0.5), "Size": U2(0.8, 0, 0.8, 0), "Image": C("icon-close")}))
# Kapazitaet, Muenzen
to_image("cap-bag", size=U2(0, 46, 0, 46), image="icon-capacity")
to_image("meta-coin", image="icon-currency")
to_image("tip-coin", image="icon-currency")
# Seltenheit neben dem Namen der Auswahl
mr = idx["meta-row"]
mr["children"].insert(1, img_node("rarity-icon", "RarityIcon", {"Size": U2(0, 38, 0, 38), "LayoutOrder": 0}, ["RarityIcon", {"$state": "selected.rarity"}]))
# Karten: Rahmen (9-Slice) und Seltenheits-Symbol
card = idx["card"]; card["properties"].pop("Image", None); card["properties"]["ImageTransparency"] = 0
idx["card-content"]["children"].append(img_node("card-rarity", "RarityBadge", {"Position": U2(0, 4, 0, 4), "Size": U2(0, 40, 0, 40), "ZIndex": 3}, ["RarityBadge"]))

design = next(s for s in d["stylesheets"] if s["id"] == "design")
rules = design["rules"]
def rule_props(sel):
    for r in rules:
        if r.get("selector") == sel: return r.setdefault("properties", {})
    return None
for sel in (".StatIcon", ".ActionIcon", ".Bag", ".Coin"):
    pr = rule_props(sel)
    for k in ("BackgroundColor3", "Rotation"): pr.pop(k, None)
    pr["BackgroundTransparency"] = 1
n_rule = [0]
def add(sel, props):
    n_rule[0] += 1
    r = {"selector": sel, "properties": props}
    if rules and "id" in rules[0]: r["id"] = f"art-{n_rule[0]}"
    rules.append(r)
for key, icon in (("atk", "icon-atk"), ("spd", "icon-spd"), ("luck", "icon-rng"), ("rng", "icon-rng")):
    add(f".StatRow.{key} > .StatIcon", {"Image": C(icon)})
for key, icon in (("unequip", "icon-unequip"), ("sell", "icon-sell"), ("upgrade", "icon-feed"), ("feed", "icon-feed"), ("inspect", "icon-view"), ("view", "icon-view")):
    add(f".ActionButton.{key} > .ActionIcon", {"Image": C(icon)})
for r in RAR:
    R = r.capitalize()
    sc = slices[f"frame-{r}"]["sizes"]["256"]["SliceCenter"]
    pr = rule_props(f".Card.{R}")
    pr.update({"Image": C(f"frame-{r}"), "ScaleType": EN("ScaleType", "Slice"), "SliceCenter": sc, "SliceScale": 0.65})
    add(f".Card.{R} >> .RarityBadge", {"Image": C(f"rarity-{r}")})
    add(f".RarityIcon.{R}", {"Image": C(f"rarity-{r}")})
json.dump(d, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("ok", len(assets), "assets,", n_rule[0], "neue Regeln")
