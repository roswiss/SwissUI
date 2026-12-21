"""Local, account-free handoff from MCP to the editor. Never opens a caller-provided URL."""
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import uuid
import webbrowser

import rui_core as core

MAX_WAIT = 3.5


def folder():
    return Path(core.OUT_DIR) / "canvas-follow"


def read(file):
    try:
        if file.is_symlink() or file.stat().st_size > 4096:
            return {}
        result = json.loads(file.read_bytes())
        return result if isinstance(result, dict) else {}
    except (OSError, ValueError):
        return {}


def running(port):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=.35)
    try:
        connection.request("GET", "/api/swissui-ready")
        response = connection.getresponse()
        return response.status == 200 and response.read(32) == b"swissui-canvas-v1"
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def launch(port, slug):
    """Reuse the recorded loopback port, with a bounded wait for the local dev server."""
    if not running(port):
        app = Path(core.ROOT) / "app"
        vite = app / "node_modules" / "vite" / "bin" / "vite.js"
        node = shutil.which("node")
        if not node or not vite.is_file():
            return False
        options = {"creationflags":subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name=="nt" else {"start_new_session":True}
        server = subprocess.Popen([node, str(vite), "--host", "127.0.0.1", "--port", str(port), "--strictPort"],
                                  cwd=app, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, **options)
        until = time.monotonic()+5
        while not running(port):
            if server.poll() is not None or time.monotonic()>=until:
                return False
            time.sleep(.12)
    return webbrowser.open_new_tab(f"http://127.0.0.1:{port}/#canvas/{slug}")


def handoff(path, thread, page="main", *, new=False):
    """Only the new-document path can start a browser. Ordinary edits need an existing viewer."""
    import rui_canvas as canvas
    try:
        base = folder()
        settings = read(base/"settings.json")
        if settings.get("enabled") is not True or base.resolve()!=base:
            return False
        file = Path(core.resolve(str(path)))
        if (file.parent != Path(core.DOCS_DIR) or not re.fullmatch(r"[a-zA-Z0-9_-]+\.json", file.name)
                or not isinstance(page,str) or not re.fullmatch(r"[a-zA-Z][\w-]{0,79}",page)):
            return False
        port = settings.get("port")
        if type(port) is not int or not 1024 <= port <= 65535:
            return False
        now = time.time()
        viewer = read(base/"viewer.json")
        present = abs(now-float(viewer.get("at",0))) < 4 and viewer.get("open") is True
        previous = read(base/"target.json")
        fresh = abs(now-float(previous.get("at",0))) < 12
        same = previous.get("id")==str(file) and previous.get("pageId")==page
        if not present and not new and not (same and fresh):
            return False
        if not new and same and fresh:
            return True
        target = {"id":str(file),"pageId":page,"thread":" ".join(str(thread).split())[:48],
                  "key":uuid.uuid4().hex,"at":now}
        canvas.atomic(base/"target.json",json.dumps(target,ensure_ascii=False).encode())
        if new and not present:
            lock=base/"opening"
            try:
                if lock.exists() and now-lock.stat().st_mtime>10:
                    lock.unlink()
                lock.touch(exist_ok=False)
            except FileExistsError:
                return True
            if not launch(port,file.stem):
                lock.unlink(missing_ok=True)
                return False
        return True
    except (ValueError, TypeError, OSError, core.RuiError, webbrowser.Error, subprocess.SubprocessError):
        return False


def await_viewer(path, page, thread, room):
    from canvas_stream import watching
    if not handoff(path,thread,page):
        return False
    until = time.monotonic()+MAX_WAIT
    while time.monotonic()<until:
        if watching(room):
            return True
        time.sleep(.06)
    return watching(room)
