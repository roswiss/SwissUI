"""Document-local MCP work queue. The lease is a capability, not a user identity."""
import hashlib
import json
import re
import secrets
import time
from functools import lru_cache

import rui_core as core

S = {"type": "string"}
IDS = {"type": "array", "items": S, "uniqueItems": True, "minItems": 1, "maxItems": 256}
ACTIONS = ("list", "create", "claim", "heartbeat", "finish", "cancel")
TOOLS = [{
    "name": "rui_tasks",
    "description": (
        "Lokale Aufträge je Dokument und Seite. create mit title, optional taskId, dependsOn und "
        "scope.ids (Unterbäume) bzw. scope.fields (native Eigenschaften wie Text, Position, Size). "
        "claim mit session und optional taskId liefert einmalig lease. Diese zusammen mit taskId an "
        "rui_canvas, heartbeat und finish weitergeben. Laufende Aufträge nur mit lease abbrechen."
    ),
    "inputSchema": {
        "type": "object", "required": ["path", "action"], "additionalProperties": False,
        "properties": {
            "path": S, "pageId": S, "action": {"type": "string", "enum": list(ACTIONS)},
            "taskId": S, "title": S, "brief": S, "session": S, "note": S, "lease": S,
            "ttlSeconds": {"type":"integer", "minimum":30, "maximum":3600},
            "dependsOn": {"type":"array", "items":S, "maxItems":64, "uniqueItems":True},
            "scope": {"type":"object", "additionalProperties":False, "minProperties":1,
                      "properties":{"ids":IDS, "fields":IDS}},
        },
    },
}]
MAX_BYTES = 4 * 1024 * 1024
STATE = ("queued", "claimed", "finished", "cancelled")
KEY = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,79}")
TOKEN = re.compile(r"[0-9a-f]{64}")


def require(value, message):
    if not value:
        raise core.RuiError(message)


def _now():
    return time.time_ns() // 1_000_000


def _text(value, limit, label):
    require(isinstance(value,str) and 0 < len(value.strip()) <= limit
            and all(c.isprintable() or c in "\n\t" for c in value),
            f"{label} mit 1 bis {limit} Zeichen erwartet")
    return value.strip()


def _id(value):
    require(isinstance(value, str) and KEY.fullmatch(value), "Ungültige taskId oder pageId")
    return value


def _ids(values, minimum=1, maximum=256):
    require(isinstance(values, list) and minimum <= len(values) <= maximum
            and all(isinstance(v, str) and 0 < len(v) <= 160 for v in values)
            and len(set(values)) == len(values), "Eindeutige Liste von Kennungen erwartet")
    return values


def _load(path):
    require(not path.is_symlink(), "Aufgabendatei darf keine symbolische Verknüpfung sein")
    if not path.exists():
        return {}
    try:
        with path.open("rb") as f:
            raw = f.read(MAX_BYTES + 1)
        require(len(raw) <= MAX_BYTES, "Aufgabendatei zu gross")
        data = json.loads(raw)
        if data["version"] != 1 or not isinstance(data["tasks"], list):
            raise ValueError
        tasks = {}
        for row in data["tasks"]:
            k = _id(row["taskId"])
            _id(row["pageId"])
            if k in tasks or row["status"] not in STATE:
                raise ValueError
            if row["status"] == "claimed" and (not TOKEN.fullmatch(row["_hash"]) or type(row["expiresAt"]) != int):
                raise ValueError
            if any(dep not in tasks or tasks[dep]["pageId"] != row["pageId"] for dep in row["dependsOn"]):
                raise ValueError
            tasks[k] = row
        return tasks
    except (ValueError, TypeError, AttributeError, KeyError, RecursionError) as exc:
        raise core.RuiError("Lokale Aufgabendatei ist beschädigt. Sie blieb unverändert.") from exc


def _save(path, tasks, creating=False):
    import rui_canvas as canvas
    data = json.dumps({"version":1,"tasks":list(tasks.values())}, ensure_ascii=False,
                      separators=(",",":"), allow_nan=False).encode()
    # Reserve enough space to finish all active jobs (names and Unicode notes).
    reserve = 6400 * sum(r["status"] in ("queued","claimed") for r in tasks.values()) if creating else 0
    require(len(data) + reserve <= MAX_BYTES, "Lokale Aufgabendatei erreicht die Grenze von 4 MiB")
    canvas.atomic(path, data)


def _expire(tasks, now):
    for row in tasks.values():
        if row["status"] == "claimed" and row["expiresAt"] <= now:
            row.update(status="queued", updatedAt=now)
            for field in ("session", "_hash", "expiresAt"):
                row.pop(field, None)


def _public(row, tasks, existing=None):
    data = {k:v for k,v in row.items() if not k.startswith("_")}
    if data["status"] == "queued":
        data["waitingFor"] = [d for d in row["dependsOn"] if tasks[d]["status"] != "finished"]
        missing = [i for i in row.get("scope",{}).get("ids",[]) if existing is not None and i not in existing]
        if missing:
            data["missingIds"] = missing
        if data["waitingFor"] or missing:
            data["status"] = "blocked"
    return data


def _owner(row, args, now):
    lease = args.get("lease")
    require(row["status"] == "claimed" and row["expiresAt"] > now,
            "Auftrag nicht aktiv oder abgelaufen. Neu mit claim übernehmen.")
    require(isinstance(lease, str) and TOKEN.fullmatch(lease)
            and secrets.compare_digest(row["_hash"], hashlib.sha256(lease.encode()).hexdigest()),
            "Ungültiger Auftragsschlüssel (lease)")
    return row


def _get(tasks, page_id, args):
    row = tasks.get(_id(args.get("taskId")))
    require(row and row["pageId"] == page_id, "Auftrag fehlt auf dieser Seite")
    return row


@lru_cache(maxsize=1)
def _native_fields():
    return {p["name"] for cls in core._registry()["classes"].values()
            for p in cls.get("properties", []) if p.get("editable")}


def _scope(value, doc):
    import rui_canvas as canvas
    require(isinstance(value, dict) and value and set(value) <= {"ids","fields"},
            "scope braucht ids oder fields")
    result = {}
    if "ids" in value:
        result["ids"] = _ids(value["ids"])
        existing = {n["id"] for n,_ in canvas.tree(canvas.base(doc))}
        require(set(result["ids"]) <= existing, "Zugewiesene Ebene fehlt. Auswahl prüfen.")
    if "fields" in value:
        result["fields"] = _ids(value["fields"])
        require(set(result["fields"]) <= _native_fields(),
                "Nur native schreibbare Eigenschaften wie Text, Position oder Size verwenden")
    return result


def _perform(p, args):
    import rui_canvas as canvas
    action = args.get("action")
    require(action in ACTIONS, "Unbekannte Auftragsaktion")
    extra = {
        "create":{"title","brief","taskId","dependsOn","scope"},
        "claim":{"taskId","session","ttlSeconds"}, "list":set(),
        "heartbeat":{"taskId","lease","ttlSeconds"}, "finish":{"taskId","lease","note"},
        "cancel":{"taskId","lease","note"},
    }
    require(not set(args) - {"action","pageId","path"} - extra[action], "Unzulässiges Feld für diese Auftragsaktion")
    page_id = _id(args.get("pageId","main"))
    doc = canvas.workbook.page(json.loads(p.read_bytes()), page_id)
    file = canvas.snapshots(p) / "tasks.json"
    tasks = _load(file)
    now = _now()
    _expire(tasks, now)
    page = [r for r in tasks.values() if r["pageId"] == page_id]
    existing = {n["id"] for n,_ in canvas.tree(canvas.base(doc))} if action in ("list","claim") else None
    response = {"ok":True, "pageId":page_id}
    if action == "list":
        return {**response, "tasks":[_public(r,tasks,existing) for r in page]}
    if action == "create":
        task_id = _id(args.get("taskId", "task-"+secrets.token_hex(8)))
        require(task_id not in tasks, "taskId bereits vergeben")
        deps = _ids(args.get("dependsOn", []), 0, 64)
        for dep in deps:
            require(dep in tasks and tasks[dep]["pageId"] == page_id
                    and tasks[dep]["status"] != "cancelled", "Abhängigkeit fehlt oder wurde abgebrochen")
        row = dict(taskId=task_id, pageId=page_id, title=_text(args.get("title"),160,"Titel"),
                   status="queued", createdAt=now, updatedAt=now, dependsOn=deps, attempts=0)
        if "brief" in args:
            row["brief"] = _text(args["brief"],4000,"Aufgabe")
        if "scope" in args:
            row["scope"] = _scope(args["scope"],doc)
        tasks[task_id] = row
    elif action == "claim":
        session = _text(args.get("session"),80,"Sitzungsname")
        if "taskId" in args:
            row = _get(tasks, page_id, args)
            require(_public(row,tasks,existing)["status"] == "queued", "Auftrag nicht frei oder noch blockiert")
        else:
            row = next((r for r in page if _public(r,tasks,existing)["status"] == "queued"), None)
            if not row:
                return {**response, "task":None}
        if "scope" in row:
            _scope(row["scope"],doc)
        lease = secrets.token_hex(32)
        row.update(status="claimed", session=session, attempts=row["attempts"]+1,
                   _hash=hashlib.sha256(lease.encode()).hexdigest())
        response["lease"] = lease
    else:
        row = _get(tasks, page_id, args)
        if action != "cancel" or row["status"] != "queued" or "lease" in args:
            _owner(row, args, now)
        if action in ("finish","cancel"):
            row.pop("_hash",None)
            row.pop("expiresAt",None)
            row.update(status="finished" if action == "finish" else "cancelled")
            if "note" in args:
                row["note"] = _text(args["note"],1000,"Ergebnis")
            if action == "cancel":
                # Dependencies always point backwards. One ordered pass handles every descendant.
                response["cancelled"] = [row["taskId"]]
                for child in page:
                    if child["status"] == "queued" and any(tasks[d]["status"] == "cancelled" for d in child["dependsOn"]):
                        child.update(status="cancelled",updatedAt=now,note="Abhängiger Auftrag abgebrochen")
                        response["cancelled"].append(child["taskId"])
    if action in ("claim", "heartbeat"):
        ttl = args.get("ttlSeconds",300)
        require(type(ttl) is int and 30 <= ttl <= 3600, "ttlSeconds muss zwischen 30 und 3600 liegen")
        row["expiresAt"] = now + ttl*1000
    row["updatedAt"] = now
    _save(file,tasks,creating=action=="create")
    return {**response,"task":_public(row,tasks)}


def dispatch(name, args):
    import rui_canvas as canvas
    require(name == "rui_tasks" and isinstance(args,dict) and isinstance(args.get("path"),str),
            "rui_tasks erwartet einen Dokumentpfad")
    try:
        p = canvas.docpath(args["path"])
        # The same order as a document transaction. In particular no claim can expire
        # and be re-assigned between the final ownership check and os.replace.
        with canvas.LOCK, canvas.commit_lock(p):
            return _perform(p,args)
    except (ValueError,TypeError,KeyError,OSError,AttributeError) as exc:
        raise core.RuiError("Lokaler Auftrag konnte nicht verarbeitet werden. Eingaben und Speicher prüfen.") from exc


def recheck(p, args):
    """Caller holds commit_lock when persisting. A preview may read the atomic snapshot directly."""
    import rui_canvas as canvas
    try:
        tasks = _load(canvas.snapshots(p) / "tasks.json")
        row = _get(tasks, _id(args.get("pageId","main")), args)
        return _owner(row, args, _now())
    except OSError as exc:
        raise core.RuiError("Lokale Auftragsliste ist nicht lesbar") from exc


def _index(doc, roots):
    import rui_canvas as canvas
    nodes, allowed = {}, set()
    for node, parent in canvas.tree(canvas.base(doc)):
        key = node["id"]
        require(key not in nodes, "Mehrdeutige Ebenen-ID")
        owner = parent["id"] if parent else None
        if not roots or key in roots or owner in allowed:
            allowed.add(key)
        nodes[key] = (owner, [x["id"] for x in node.get("children",[])],
                      {k:v for k,v in node.items() if k not in ("properties","children")},
                      node.get("properties",{}))
    require(roots <= nodes.keys(), "Zugewiesene Ebene fehlt oder wurde entfernt")
    return nodes, allowed


def _different(a,b):
    # JSON distinguishes true from 1. Python equality alone would collapse that difference.
    return json.dumps(a, sort_keys=True, separators=(",",":")) != json.dumps(b, sort_keys=True, separators=(",",":"))


def _changes(left, right):
    return {k for k in left.keys() | right.keys() if k not in left or k not in right or _different(left[k],right[k])}


def _metadata(before, after, allowed, fields):
    import rui_canvas as canvas
    # Compare workbook pages and design-wide data as well as per-layer extension tables.
    def split(doc):
        rest = {k:v for k,v in doc.items() if k not in ("root","screens","extensions")}
        rest["extensions"] = {k:v for k,v in doc.get("extensions",{}).items() if k != canvas.CANVAS}
        return rest, doc.get("extensions",{}).get(canvas.CANVAS,{})
    rest_a, ext_a = split(before)
    rest_b, ext_b = split(after)
    require(not _different(rest_a,rest_b), "Auftrag darf globale Dokumentdaten nicht ändern")
    local = {"paints","stacks","transitions","guides","fx","modeOverrides","bindings","vectors"}
    for table in _changes(ext_a,ext_b):
        left, right = ext_a.get(table,{}), ext_b.get(table,{})
        if table == "instances":
            # A local instance edit is also persisted as an override. A change in the
            # master, mapping or other instance metadata must not escape via that path.
            for key in _changes(left,right):
                a,b = left.get(key,{}), right.get(key,{})
                require(_changes(a,b) <= {"overrides"}, "Instanzstruktur liegt ausserhalb des Auftrags")
                for src in _changes(a.get("overrides",{}),b.get("overrides",{})):
                    require(b.get("map",{}).get(src) in allowed, "Fremde Instanzänderung im Auftrag")
            continue
        require(not fields and table in local and _changes(left,right) <= allowed,
                f"Auftrag darf {table} nicht verändern")


BASIC = {"edit","move","resize","align","distribute","richText"}
LOCAL = BASIC | {"create","remove","duplicate","group","ungroup","layout","order","reparent",
                 "paintStack","link","transition","guides","fx"}
ALIASES = {
    "text":"Text", "ink":"TextColor3", "fontSize":"TextSize", "wrap":"TextWrapped",
    "align":"TextXAlignment", "weight":"FontFace", "size":"Size", "position":"Position",
    "anchor":"AnchorPoint", "rotation":"Rotation", "visible":"Visible", "clip":"ClipsDescendants",
    "layoutOrder":"LayoutOrder", "z":"ZIndex", "autoSize":"AutomaticSize", "image":"Image",
}


def _requests(ops, allowed, fields, nodes):
    for op in ops:
        kind = op["op"]
        require(kind in (BASIC if fields else LOCAL), f"{kind} ist ausserhalb des Auftragsbereichs")
        require("locked" not in op, "Auftrag darf Sperren nicht verändern")
        for k in ("id","parent","newId"):
            if k in op:
                require(op[k] in allowed, f"Ebene {op[k]} ausserhalb des Auftragsbereichs")
        require(all(v in allowed for v in op.get("ids",[])), "Auswahl ausserhalb des Auftragsbereichs")
        if not fields:
            continue
        if kind == "edit":
            requested = set(op.get("properties",{}))
            for name in set(op)-{"op","id","properties"}:
                if name == "fill":
                    requested.update(("BackgroundColor3","BackgroundTransparency"))
                elif name == "opacity":
                    cls = nodes[op["id"]][2].get("className")
                    requested.add({"CanvasGroup":"GroupTransparency","TextLabel":"TextTransparency",
                                   "ImageLabel":"ImageTransparency","ImageButton":"ImageTransparency"}.get(
                                       cls,"BackgroundTransparency"))
                else:
                    require(name in ALIASES, f"{name} ist für diesen Feldauftrag gesperrt")
                    requested.add(ALIASES[name])
        elif kind == "richText":
            requested = {"Text","RichText"}
        else:
            requested = {"Size"} if kind == "resize" else {"Position"}
        require(requested <= fields, "Nicht freigegebene Eigenschaften: " + ", ".join(sorted(requested-fields)))


def guard(p, args, raw, project):
    """Check the effective result including instance regeneration, before any side effect."""
    import rui_canvas as canvas
    row = recheck(p,args)
    require(all(op["op"] != "page" for op in args["ops"]), "Ein Auftrag gilt nur auf seiner Seite")
    if "scope" not in row:
        return
    page_id = row["pageId"]
    before = canvas.workbook.page(json.loads(raw),page_id)
    after = canvas.workbook.page(project,page_id)
    scope = _scope(row["scope"],before)
    roots, fields = set(scope.get("ids",[])), set(scope.get("fields",[]))
    old, old_allowed = _index(before, roots)
    new, new_allowed = _index(after, roots)
    allowed = (old_allowed & new_allowed) | (old_allowed - new.keys()) | (new_allowed - old.keys())
    _requests(args["ops"],allowed,fields,new)
    require([n["id"] for n in canvas.base(before)] == [n["id"] for n in canvas.base(after)],
            "Auftrag darf keine Screens ändern")
    for key in old.keys() | new.keys():
        a,b = old.get(key),new.get(key)
        if not _different(a,b):
            continue
        require(key in allowed, f"Änderung an Ebene {key} ausserhalb des Auftragsbereichs")
        if fields:
            require(a and b and not _different(a[:3],b[:3]), f"{key}: keine Strukturänderung im Feldauftrag")
            wrong = _changes(a[3],b[3]) - fields
            require(not wrong, f"{key}: unzulässige Eigenschaften " + ", ".join(sorted(wrong)))
    _metadata(before,after,allowed,fields)
