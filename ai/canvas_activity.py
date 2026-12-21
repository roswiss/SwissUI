"""Bounded local timeline of committed MCP changes. Never persist operation payloads."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
from pathlib import Path
import re
import time

import rui_core as core
import canvas_workbook as workbook

MAX_EVENTS = 64
MAX_BYTES = 64 * 1024
MAX_IDS = 512
MAX_THREAD = 96
_actor = ContextVar("swissui_canvas_actor", default=None)
gesture = ContextVar("swissui_canvas_gesture", default=None)
_HASH = re.compile(r"[0-9a-f]{64}")
_LAYER = re.compile(r"[a-z][a-z0-9-]{0,63}")
_PAGE = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]{0,79}")
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


@contextmanager
def recording(thread, agent=None, cursor_color=None):
    """Propagate the real session through nested importers, even when they rebuild args."""
    def label(value, limit):
        if not isinstance(value, str):
            return ""
        return " ".join("".join(c for c in value[:256] if c.isprintable() or c.isspace()).split())[:limit]

    color = cursor_color if isinstance(cursor_color,str) and _COLOR.fullmatch(cursor_color) else None
    token = _actor.set((label(agent, 48) or label(thread, MAX_THREAD) or "KI", color))
    try:
        yield
    finally:
        _actor.reset(token)


def _layers(doc):
    import rui_canvas as canvas
    if not doc:
        return {}
    return {node["id"]:(parent["id"] if parent else None,
                        {k:v for k,v in node.items() if k != "children"})
            for node,parent in canvas.tree(canvas.base(doc))}


def affected(raw, doc, page_id, ops):
    """Prefer the requested order, then catch generated descendants and linked instances."""
    before = json.loads(raw)
    try:
        old = _layers(workbook.page(before, page_id))
    except core.RuiError:  # Newly created or duplicated page.
        old = {}
    new = _layers(doc)
    ordered = {}

    def add(key):
        # Layout helpers such as UICorner have no independent box. Follow their visual owner.
        while isinstance(key,str) and len(ordered) < MAX_IDS:
            entry = new.get(key) or old.get(key)
            if not entry:
                return
            parent, node = entry
            if not node["className"].startswith("UI") and node["className"] != "StyleQuery":
                if _LAYER.fullmatch(key):
                    ordered[key] = None
                return
            key = parent

    for op in ops:
        kind = op["op"]
        if kind == "duplicate":
            add(op.get("newId"))
        elif kind in ("align","distribute","group"):
            if kind == "group":
                add(op.get("id"))
            for k in op.get("ids",[]):
                add(k)
        elif kind == "comment":
            add(op.get("target"))
        elif kind not in ("page","state","sheet","action","animation","asset","token","rule","themes","import","viewport"):
            add(op.get("id"))
    for key, value in new.items():
        if old.get(key) != value:
            add(key)
    for key in old:
        if key not in new:
            add(key)
    return list(ordered)


def _valid(row):
    return (isinstance(row, dict) and set(row) - {"cursorColor","gesture"} == {"thread","pageId","ids","previous","revision","time"}
            and ("gesture" not in row or isinstance(row["gesture"],str) and re.fullmatch(r"[a-f0-9]{32}",row["gesture"]))
            and ("cursorColor" not in row or isinstance(row["cursorColor"],str) and _COLOR.fullmatch(row["cursorColor"]))
            and isinstance(row["thread"], str) and 0 < len(row["thread"]) <= MAX_THREAD and row["thread"].isprintable()
            and isinstance(row["pageId"], str) and _PAGE.fullmatch(row["pageId"])
            and all(isinstance(row[k],str) and _HASH.fullmatch(row[k]) for k in ("previous","revision"))
            and type(row["time"]) is int and 0 < row["time"] < 2**53
            and isinstance(row["ids"], list) and len(row["ids"]) <= MAX_IDS
            and all(isinstance(k,str) and _LAYER.fullmatch(k) for k in row["ids"]))


def _read(path):
    if not path.is_file() or path.is_symlink():
        return []
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        return []
    try:
        rows = json.loads(raw)
    except (ValueError, RecursionError):
        return []
    return [r for r in rows[-MAX_EVENTS:] if _valid(r)] if isinstance(rows, list) else []


def read(p):
    """A reader observing a new document revision must wait for the matching history write."""
    import rui_canvas as canvas
    try:
        p = Path(core.resolve(str(p)))
        folder = canvas.snapshots(p)
        lock = folder / ".commit.lock"
        if not lock.is_file() or lock.is_symlink():
            return []
        with canvas.commit_lock(p):
            return _read(folder / "activity.json")
    except Exception:
        # Activity is optional, including for read-only examples and unavailable storage.
        return []


def record(p, raw, doc, page_id, ops, previous, revision):
    """Called after atomic document replacement, inside the existing cross-process lock."""
    actor = _actor.get()
    if not actor or previous == revision:
        return
    thread, color = actor
    import rui_canvas as canvas
    file = canvas.snapshots(p) / "activity.json"
    rows = _read(file)
    now = time.time_ns() // 1_000_000
    event = {"thread":thread, "ids":affected(raw,doc,page_id,ops), "pageId":page_id,
             "previous":previous, "revision":revision, "time":now}
    if color:
        event["cursorColor"] = color
    if gesture.get():
        event["gesture"] = gesture.get()
    if not _valid(event):
        return
    chunks = []
    length = 2
    for row in reversed([*rows,event][-MAX_EVENTS:]):
        data = json.dumps(row,ensure_ascii=False,separators=(",",":")).encode()
        length += len(data) + bool(chunks)
        if length > MAX_BYTES:
            break
        chunks.append(data)
    canvas.atomic(file, b"[" + b",".join(reversed(chunks)) + b"]")
