"""Live pointers for the local editor. The preview never holds the document lock.

A visible, consenting canvas writes a short-lived heartbeat for its page. Only then
do we plan the actual operations and wait for a bounded visual acknowledgement.
The regular transaction validates the revision again before committing.
"""
from copy import deepcopy
from pathlib import Path
import json
import re
import time
import uuid
import rui_core as core

# Keep the entire accepted canvas batch visible, including later submenus.
MAX_STEPS = 500
MAX_BYTES = 8 * 1024 * 1024


def room(p, page):
    import rui_canvas as c
    return c.snapshots(p) / ("draw-" + c.digest(page.encode())[:16])


def watching(folder):
    try:
        marker = folder / "watch"
        return marker.resolve() == marker and abs(time.time()-marker.stat().st_mtime) < 2.5
    except OSError:
        return False


class Plan:
    def __init__(self):
        self.steps = []
        self.size = 0
        self.doc = None

    def context(self):
        """Layout dependencies are effective before the first visible placement."""
        import rui_canvas as c
        doc = self.doc
        queries = {}
        for node, parent in c.tree(c.base(doc)):
            if parent and node.get("className") == "StyleQuery":
                queries.setdefault(parent["id"], []).append(node)
        # Do not transmit other pages, actions or the rest of the document.
        return {**{k:doc[k] for k in ("stylesheets","state","assets","themes") if k in doc},
                "links":{s["id"]:s["styleLink"] for s in c.base(doc) if s.get("styleLink")},
                "queries":queries}

    def arrange(self):
        """Resolve depth after instance overrides and variables have settled in the dry run."""
        import rui_canvas as c
        final = {n["id"]: (n, p) for n, p in c.tree(c.base(self.doc))}
        fresh = set()
        orders = {}
        planned = []
        for step in self.steps:
            key = step["id"]
            if step.get("action") == "define" and key in fresh:
                # Defining a master changes its badge, not its bounds.
                previous = next((s for s in reversed(planned) if s["id"] == key), None)
                if previous:
                    previous["role"] = "master"
                    continue
            if step["op"] in ("create", "duplicate", "group") or step.get("action") == "insert":
                fresh.add(key)
            if step["op"] == "remove":
                fresh.discard(key)
            if key in fresh and key in final and step.get("node"):
                node, parent = final[key]
                if parent and parent["id"] == step.get("parent"):
                    # Only reveal the new layer. The ID sequence resolves ties even
                    # when another sibling will be inserted later in the batch.
                    if parent["id"] not in orders:
                        orders[parent["id"]] = [n["id"] for n in parent["children"]]
                    if step["op"] == "order":
                        continue
                prop = "DisplayOrder" if node["className"] == "ScreenGui" else "ZIndex"
                values = node.get("properties", {})
                props = step["node"].setdefault("properties", {})
                if prop in values:
                    props[prop] = deepcopy(values[prop])
                else:
                    props.pop(prop, None)
            planned.append(step)
        self.steps = planned
        return orders

    def append(self, doc, op):
        import rui_canvas as c
        self.doc = doc
        if len(self.steps) >= MAX_STEPS or self.size >= MAX_BYTES:
            return
        action = op["op"]
        if action not in ("create","edit","duplicate","move","resize","paintStack","richText","fx",
                          "layout","symbol","group","remove","vector","reparent","order"):
            return
        key = op.get("newId") if action == "duplicate" else op.get("id")
        if not key:
            return
        step = {"id": key, "op": action, "type":op.get("type")}
        if action == "symbol":
            step["action"]=op.get("action")
            if key in c.canvas_meta(doc,"instances"):
                step["role"]="instance"
            elif key in c.canvas_meta(doc,"masters"):
                step["role"]="master"
        if action != "remove":
            node, parent = c.locate(doc, key)
            if (not parent and not (node["className"]=="ScreenGui" and action=="create")) or node["className"].startswith("UI") or node["className"]=="StyleQuery":
                return
            if parent:
                step["parent"] = parent["id"]
                if action in ("order", "reparent"):
                    step["index"] = parent["children"].index(node)
            # An immediate colour/depth override belongs to the placement gesture.
            # Retain nested children, but never merge later edits to existing layers.
            previous = self.steps[-1] if self.steps else None
            if (action == "edit" and previous and previous["id"] == key and (
                    previous.get("action") == "insert"
                    and op.keys() <= {"op","id","name","fill","z","gradient","ink","stroke","opacity"}
                    or previous["op"] == "create" and op.keys() <= {"op","id","properties","z","name"}
                    and set(op.get("properties",{})) <= {"ImageColor3","ZIndex"})):
                step = previous.copy()
                self.size -= len(json.dumps(self.steps.pop(),ensure_ascii=False).encode())
            # Keep modifiers, but do not reveal nested layers before their own step.
            step["node"] = {k:v for k,v in node.items() if k!="children"}
            step["node"]["children"] = [n for n in node.get("children",[]) if
                n["className"].startswith("UI") or step["op"] in ("duplicate","symbol","group")]
            for name in ("stacks","paints","fx"):
                step[name] = c.canvas_meta(doc,name).get(key)
            if action == "vector":
                # Vector files appear only after commit. Show the editable path bounds meanwhile.
                step["node"] = None
        self.size += len(json.dumps(step,ensure_ascii=False).encode())
        if self.size <= MAX_BYTES:
            self.steps.append(deepcopy(step))


def perform(a, thread, transaction):
    import rui_canvas as c
    if a.get("dryRun") or a.get("animate") is False:
        return transaction(a)
    page = a.get("pageId","main")
    folder = None
    try:
        folder = room(c.docpath(a["path"]),page)
        ready = watching(folder)
    except (TypeError,AttributeError,KeyError,ValueError,OSError,core.RuiError):
        ready = False
    if folder is None or not isinstance(page,str):
        return transaction(a)
    import canvas_follow
    if ready:
        canvas_follow.handoff(a["path"], a.get("agent") or thread, page)
    elif not canvas_follow.await_viewer(a["path"],page,a.get("agent") or thread,folder):
        return transaction(a)
    plan = Plan()
    probe = transaction({**deepcopy(a),"dryRun":True}, observe=plan.append)
    if not probe["ok"] or not plan.steps:
        return transaction(a)
    name = a.get("agent") or thread
    label = " ".join(str(name).split())[:48] or "KI"
    key = uuid.uuid4().hex
    color = a.get("cursorColor")
    orders = plan.arrange()
    if not plan.steps:
        return transaction(a)
    data = {"key":key, "thread":label, "revision":probe["revision"],
            "steps":plan.steps, "orders":orders, "context":plan.context(), "time":int(time.time()*1000)}
    if isinstance(color,str) and re.fullmatch(r"#[\da-fA-F]{6}",color):
        data["color"]=color
    draft = folder/(key+".json")
    seen, done = folder/(key+".seen"), folder/(key+".done")
    try:
        try:
            payload = json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
            if len(payload) > MAX_BYTES:
                return transaction(a)
            c.atomic(draft, payload)
            start = time.monotonic()
            budget = max(15, len(plan.steps)*.20+5)
            while watching(folder) and not done.exists():
                elapsed = time.monotonic()-start
                if elapsed > budget or (elapsed > 2.2 and not seen.exists()):
                    break
                time.sleep(.033)
        except (OSError,ValueError):
            pass
        # Never overwrite a change made while the gesture was in progress.
        import canvas_activity
        token = canvas_activity.gesture.set(key)
        try:
            response = transaction({"revision":probe["revision"], **a})
        finally:
            canvas_activity.gesture.reset(token)
        response["live"]={"shown":seen.exists(),"completed":done.exists(),"steps":len(plan.steps)}
        if response.get("written") and seen.exists():
            response["_liveFocus"]=next((s["id"] for s in reversed(plan.steps) if s["op"]!="remove"),None)
        return response
    finally:
        for f in (draft,seen,done):
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass
