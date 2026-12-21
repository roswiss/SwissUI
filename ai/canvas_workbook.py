"""Independent native design pages and shared editing operations for the browser and MCP."""
from copy import deepcopy
from functools import wraps
import json
import re
from pathlib import Path
from contextlib import contextmanager
import tempfile
import rui_core as core

BOOK = "swissui.pages"
MAIN = "main"


def check(value, message):
    if not value:
        raise core.RuiError(message)


def key(value):
    check(isinstance(value, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,79}", value), "Ungültige Kennung")
    return value


class CommitRace(core.RuiError):
    """Another process committed between the initial read and the locked write."""


def retry_merge(transaction):
    """Retry only the pre-write comparison, always against the caller's original base."""
    @wraps(transaction)
    def run(a, **kwargs):
        if a.get("merge") is not True or not re.fullmatch("[a-f0-9]{64}", str(a.get("revision"))):
            return transaction(a, **kwargs)
        for attempt in range(4):
            try:
                # An operation can attach mutable values to the working document.
                # Never carry those changes from a discarded attempt into a retry.
                return transaction(deepcopy(a), **kwargs)
            except CommitRace:
                if attempt == 3:
                    raise
    return run


def compatible(p, revision, raw, args):
    """Only merge when the original selection and its layout context remain intact."""
    import rui_canvas as c
    if args.get("merge") is not True or not re.fullmatch("[a-f0-9]{64}", str(revision)):
        return False
    old = c.snapshots(p)/revision
    if not old.is_file() or old.is_symlink():
        return False
    previous = old.read_bytes()
    if c.digest(previous)!=revision:
        return False
    page_id = args.get("pageId",MAIN)
    before = standalone(json.loads(previous),page_id)
    after = standalone(json.loads(raw),page_id)
    if before==after and all(op.get("op")!="page" for op in args["ops"]):
        return True
    for field in ("stylesheets","imports","themes","meta","state","actions"):
        if before.get(field)!=after.get(field):
            return False
    for field in ("masters","instances","collections","bindings","modeOverrides","figImports"):
        if c.canvas_meta(before,field)!=c.canvas_meta(after,field):
            return False
    def index(doc):
        nodes = {}
        for node, parent in c.tree(c.base(doc)):
            check(node["id"] not in nodes, "Mehrdeutige Ebenenkennung")
            nodes[node["id"]] = (node, parent)
        return nodes

    original, current = index(before), index(after)
    gui = (set(c.KINDS.values()) - {"ScreenGui"}) | {"ViewportFrame", "VideoFrame"}
    created = set()

    def lineage(doc, nodes, target, inserting=False):
        node, parent = nodes[target]
        while node:
            if node["id"] == target and not inserting:
                yield node  # Existing edits still require the complete original subtree.
            else:
                yield {k: v for k, v in node.items() if k != "children"}
                yield [child for child in node.get("children", [])
                       if child["className"].startswith("UI") or child["className"] == "StyleQuery"]
            for field in ("stacks", "paints", "locked", "vectors", "transitions", "guides", "fx"):
                yield c.canvas_meta(doc,field).get(node["id"])
            if not parent:
                break
            node, parent = nodes[parent["id"]]

    def unchanged(target, inserting=False):
        return (target in original and target in current
                and list(lineage(before,original,target,inserting)) == list(lineage(after,current,target,inserting)))

    def can_create(op):
        target, parent = op["id"], op.get("parent")
        if not isinstance(target,str) or not target or target in original or target in current or target in created:
            return False
        # Screen creation and modifiers change the container itself.
        if op.get("className",c.KINDS.get(op.get("type","frame"))) not in gui:
            return False
        if parent in created:
            return True
        if not unchanged(parent, inserting=True):
            return False
        # Only a suffix of fresh siblings can coexist with an implicit append.
        # A moved, deleted, reordered or reparented child changes insertion context.
        old_children = original[parent][0].get("children", [])
        new_children = current[parent][0].get("children", [])
        if [v["id"] for v in old_children] != [v["id"] for v in new_children[:len(old_children)]]:
            return False
        added = new_children[len(old_children):]
        return not added or ("index" not in op and all(
            item["id"] not in original and item["className"] in gui for item in added))

    for op in args["ops"]:
        if op.get("op")=="comment" and op.get("action") in ("add","reply"):
            continue
        if op.get("op") == "create":
            if not can_create(op):
                return False
            created.add(op["id"])
            continue
        if op.get("op") not in ("edit","move","resize","paintStack","transition","fx"):
            return False
        if op["id"] not in created and not unchanged(op["id"]):
            return False
    return True


def title(value, length=100):
    check(isinstance(value, str) and 0 < len(value.strip()) <= length and "\0" not in value, "Ungültiger Text")
    return value.strip()


def catalogue(project):
    book = project.get("extensions", {}).get(BOOK)
    return book["index"] if book else [{"id": MAIN, "name": "Seite 1"}]


def page(project, page_id=MAIN):
    if page_id == MAIN:
        return project
    target = project.get("extensions", {}).get(BOOK, {}).get("documents", {}).get(key(page_id))
    check(target is not None, "Die Seite existiert nicht mehr.")
    return target


def standalone(project, page_id=MAIN):
    doc = page(project, page_id)
    if BOOK not in doc.get("extensions", {}):
        return doc
    copy = dict(doc)
    copy["extensions"] = {k:v for k,v in doc["extensions"].items() if k != BOOK}
    if not copy["extensions"]:
        copy.pop("extensions")
    return copy


def manage(project, a):
    target = key(a["id"])
    index = catalogue(project)
    book = project.setdefault("extensions", {}).setdefault(BOOK, {"index": index, "documents": {}})
    desc = next((v for v in index if v["id"] == target), None)
    action = a["action"]
    if action in ("create", "duplicate"):
        check(not desc and len(index)<100, "Seiten-ID belegt oder 100 Seiten erreicht")
        source = standalone(project, a.get("from", MAIN))
        if action == "duplicate":
            doc = deepcopy(source)
        else:
            doc = json.loads((Path(core.TEMPLATES_DIR) / "canvas.json").read_bytes())
            if "designViewport" in source["meta"]:
                doc["meta"]["designViewport"] = deepcopy(source["meta"]["designViewport"])
        name = title(a["name"])
        doc["meta"]["name"] = name
        book["documents"][target] = doc
        index.append({"id":target, "name":name})
    else:
        check(desc, "Unbekannte Seite")
        if action == "rename":
            desc["name"] = title(a["name"])
            if target != MAIN:
                page(project, target)["meta"]["name"] = desc["name"]
        elif action == "order":
            i = a["index"]
            check(type(i) is int and 0 <= i < len(index), "Seitenposition ungültig")
            index.remove(desc)
            index.insert(i,desc)
        elif action == "remove":
            check(target != MAIN, "Die Hauptseite bleibt das native Exportziel")
            index.remove(desc)
            del book["documents"][target]
        else:
            raise core.RuiError("Seitenaktion fehlt")


def resolved(path, page_id):
    p = core.resolve(path)
    project = json.loads(Path(p).read_bytes())
    doc = standalone(project, page_id)
    for f in doc.get("imports", []):
        core.resolve(str(Path(p).parent / f))
    value, errors = core._design().resolve(doc, str(p))
    check(not errors, str(errors))
    return value


@contextmanager
def render_source(path, page_id):
    doc = resolved(path, page_id)
    doc.pop("imports", None)
    folder = Path(core.OUT_DIR) / "tmp"
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        p = Path(tmp) / "page.json"
        p.write_text(json.dumps(doc, allow_nan=False), encoding="utf8")
        yield str(p)


def transition(doc, op):
    import rui_canvas as c
    n, _ = c.locate(doc, op["id"])
    check(n["className"] in ("TextButton","ImageButton"), "Übergänge brauchen einen Button")
    event = op.get("event","Activated")
    check(event in ("Activated","MouseButton1Click","MouseEnter","MouseLeave","SelectionGained","SelectionLost"),"Auslöser fehlt")
    events = dict(c.canvas_meta(doc,"transitions").get(n["id"],{}))
    kind = op.get("kind","smart")
    if kind == "none":
        events.pop(event,None)
    else:
        check(kind in ("smart","fade","slideLeft","slideRight","slideUp","slideDown","scale"), "Unbekannter Übergang")
        duration = op.get("duration",350)
        check(type(duration) is int and 0 <= duration <= 10000, "Dauer 0–10000 ms")
        easing = op.get("easing","ease-in-out")
        check(easing in ("linear","ease","ease-in","ease-out","ease-in-out","spring"), "Unbekannte Kurve")
        events[event] = {"kind":kind,"duration":duration,"easing":easing}
    c.set_canvas_meta(doc,"transitions",n["id"],events or None)


def comment(doc, op):
    import rui_canvas as c
    cid = key(op["id"])
    data = c.canvas_meta(doc,"comments")
    prev = data.get(cid)
    action = op["action"]
    if action in ("add","reply"):
        msg = {"author":title(op.get("author","Studio"),60),"text":title(op["text"],2000)}
        if action == "add":
            check(not prev and len(data)<500,"Kommentar-ID belegt oder Limit erreicht")
            if op.get("target"):
                c.locate(doc,op["target"])
            item = {"target":op.get("target"),"messages":[msg],"resolved":False}
            c.set_canvas_meta(doc,"comments",cid,item)
        else:
            check(prev and len(prev["messages"])<200, "Diskussion fehlt oder Limit erreicht")
            prev["messages"].append(msg)
            prev["resolved"] = False
    elif action in ("resolve","reopen"):
        check(prev,"Diskussion fehlt")
        prev["resolved"] = action=="resolve"
    else:
        raise core.RuiError("Unbekannte Kommentaraktion")


def sync_fields(doc, old_ids, sources):
    """A source can have multiple occurrences, each with private mutable metadata."""
    import rui_canvas as c
    for field in ("paints", "stacks", "vectors", "transitions", "guides", "fx"):
        table = c.canvas_meta(doc, field)
        saved = {target:deepcopy(table[source]) for target, source in sources.items() if source in table}
        for old in old_ids:
            if old in table:
                c.set_canvas_meta(doc, field, old, None)
        for target, value in saved.items():
            c.set_canvas_meta(doc, field, target, value)


def reset_slot(ref, slot):
    # A nested reset keeps overrides on siblings and on the containing instance.
    from canvas_slots import OVERRIDES
    for name in ("slots", *OVERRIDES):
        changes = ref.get(name, {})
        for path in list(changes):
            if path == slot or path.startswith(slot + "/"):
                del changes[path]


def symbol(doc, a):
    import rui_canvas as c
    from canvas_slots import OVERRIDES, has_master, limits, native_id

    kind = a["action"]
    node_id = native_id(a["id"])
    defs = c.canvas_meta(doc, "masters")
    refs = c.canvas_meta(doc, "instances")
    if kind == "define":
        n, parent = c.locate(doc, node_id)
        check(parent and not n["className"].startswith("UI") and "component" not in n, "Eine native Ebene auswählen")
        check(not any(node_id in data["map"].values() for data in refs.values()), "Zuerst die Instanz lösen")
        for _ in limits(c.tree([n])):
            pass
        family = title(a.get("name", n["name"]))
        variant = title(a.get("variant", "Standard"))
        check(not any(i != node_id and v["name"] == family and v["variant"] == variant for i,v in defs.items()),
              "Variante bereits vorhanden")
        c.set_canvas_meta(doc, "masters", node_id, {"name":family, "variant":variant})
        return
    if kind == "insert":
        master = a["master"]
        check(master in defs, "Komponente fehlt")
        check(not any(n["id"] == node_id for n,_ in c.tree(c.base(doc))), "ID bereits belegt")
        parent, _ = c.locate(doc, a["parent"])
        check("component" not in parent and not any(parent["id"] in v["map"].values() for v in refs.values()),
              "Instanz ist kein Einfügeziel")
        node = {"id":node_id, "properties":{"Position":c.dim(a.get("position",[0,0]))}}
        parent.setdefault("children", []).append(node)
        ref = {"master":master, "overrides":{}, "map":{}, "slots":{}}
        if "name" in a:
            ref["name"] = title(a["name"])
        c.set_canvas_meta(doc, "instances", node_id, ref)
        synchronise(doc)
        # The instance map now exists, so use normal override capture and locks.
        appearance = {k:a[k] for k in ("z", "fill") if k in a}
        if appearance:
            c.apply(doc, {"op":"edit", "id":node_id, **appearance})
        return
    if kind == "detach" and node_id in defs:
        check(not any(has_master(v,node_id) for v in refs.values()), "Zuerst alle Instanzen und Slots lösen")
        c.set_canvas_meta(doc, "masters", node_id, None)
        return
    ref = refs.get(node_id)
    check(ref, "Keine Instanz")
    locked = c.layer_locks(doc)
    check(not any(k in locked for k in ref["map"].values()), "Gesperrte Instanzebenen zuerst entsperren")
    check("slot" not in a or "target" not in a, "Entweder Slot oder Ebene zurücksetzen")
    if kind == "detach":
        c.set_canvas_meta(doc, "instances", node_id, None)
        return
    if kind == "swap":
        new = a["master"]
        check(new in defs, "Komponente fehlt")
        ref["master"] = new
    elif kind == "slot" or (kind == "reset" and "slot" in a):
        slot = a["slot"]
        check(isinstance(slot,str) and slot in ref.get("availableSlots", {}), "Unbekannter Slot")
        choice = a["master"] if kind == "slot" else None
        if choice is None:
            reset_slot(ref, slot)
        else:
            check(choice in defs, "Slot-Komponente fehlt")
            if choice == ref["availableSlots"][slot]["defaultMaster"]:
                ref["slots"].pop(slot,None)
            else:
                ref["slots"][slot] = choice
    elif kind == "reset":
        if "target" in a:
            source = next((k for k,v in ref["map"].items() if v == a["target"]), None)
            check(source is not None, "Die Ebene gehört nicht zu dieser Instanz")
            for name in OVERRIDES:
                ref.get(name, {}).pop(source, None)
        else:
            ref.update(overrides={}, slots={})
            ref.pop("transitionOverrides", None)
            ref.pop("fieldOverrides", None)
    else:
        raise core.RuiError("Unbekannte Komponentenaktion")
    synchronise(doc)


def capture(doc, op):
    import rui_canvas as c
    kind = op["op"]
    if kind in ("symbol", "comment", "page", "state", "rule", "action", "asset", "token", "sheet", "themes"):
        return
    for instance, ref in list(c.canvas_meta(doc,"instances").items()):
        ids = {v:k for k,v in ref["map"].items()}
        if op.get("parent") in ids or any(k in ids for k in op.get("ids",[])):
            raise core.RuiError("Vor dem Ändern der Struktur die Instanz lösen")
        k = op.get("id")
        if k not in ids:
            continue
        if k == instance and kind in ("order", "move", "reparent", "remove"):
            if kind == "remove":
                c.set_canvas_meta(doc, "instances", instance, None)
            continue
        if kind == "transition":
            events = ref.setdefault("transitionOverrides", {}).setdefault(ids[k], {})
            events[op.get("event", "Activated")] = deepcopy(op)
            continue
        if kind == "fx":
            overrides = ref.setdefault("fieldOverrides", {}).setdefault(ids[k], {}).setdefault("fx", {})
            effect = op["kind"]
            prior = overrides.get(effect) or {}
            overrides[effect] = None if op["value"] is None else {**prior, **deepcopy(op["value"])}
            continue
        if kind in ("paintStack", "guides", "link"):
            fields = ref.setdefault("fieldOverrides", {}).setdefault(ids[k], {}).setdefault(kind, {})
            if kind == "link":
                fields[op.get("event", "Activated")] = deepcopy(op["actions"])
            else:
                fields.update({key:deepcopy(value) for key,value in op.items() if key not in ("op", "id")})
            continue
        if kind == "duplicate" and k != instance:
            check("parent" in op, "Kopien nur ausserhalb der Instanz einfügen")
        if kind in ("duplicate", "richText"):
            continue
        check(kind in ("edit", "move", "resize"), "Diese Änderung braucht eine gelöste Instanz")
        attrs = ref["overrides"].setdefault(ids[k], {})
        if kind == "move":
            node, _ = c.locate(doc, k)
            temp = {"properties": dict(node.get("properties", {}))}
            c.shift(temp, op.get("dx", 0), op.get("dy", 0))
            attrs.get("properties", {}).pop("Position", None)
            attrs["position"] = temp["properties"]["Position"]["value"]
            continue
        if kind == "resize":
            attrs.get("properties", {}).pop("Size", None)
            attrs["size"] = deepcopy(op["size"])
            continue
        if "events" in op:
            ref.get("fieldOverrides", {}).get(ids[k], {}).pop("link", None)
        if "fill" in op and "gradient" not in op:
            attrs.pop("gradient", None)
        for field, value in op.items():
            if field in ("op", "id", "locked") or (k == instance and field == "position"):
                continue
            if field == "properties":
                attrs.setdefault(field, {}).update(deepcopy(value))
            else:
                if field == "text":
                    attrs.get("properties", {}).pop("Text", None)
                attrs[field] = deepcopy(value)
        if not attrs:
            ref["overrides"].pop(ids[k], None)


def synchronise(doc):
    import canvas_slots
    canvas_slots.synchronise(doc)
