"""Brücke zum Browser-Renderer (render_server.js), ein Prozess für viele Renderings."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe"


class Renderer:
    def __init__(self, first_doc: str):
        env = dict(os.environ)
        if "CHROME_PATH" not in env and Path(DEFAULT_CHROME).exists():
            env["CHROME_PATH"] = DEFAULT_CHROME
        self.p = subprocess.Popen(["node", str(HERE / "render_server.js"), str(first_doc)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf8", env=env)
        self.count = 0

    def render(self, doc_path, out_png, w, h, layout=None):
        job = {"doc": str(doc_path), "out": str(out_png), "w": int(w), "h": int(h)}
        if layout:
            job["layout"] = str(layout)
        self.p.stdin.write(json.dumps(job) + "\n")
        self.p.stdin.flush()
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError("Render-Server beendet: " + self.p.stderr.read()[-2000:])
        res = json.loads(line)
        if not res.get("ok"):
            raise RuntimeError(res.get("error"))
        self.count += 1
        return res

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=20)
        except Exception:
            self.p.kill()
