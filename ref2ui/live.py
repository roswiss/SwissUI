"""Live-Heartbeat für die Web-App (http://127.0.0.1:5178): zeigt, an welchem UI-Dokument die Pipeline arbeitet.

Schreibt <repo>/.rui-live/<thread>.json  {thread, doc, focus, note, status, updatedAt}
(erst .tmp, dann umbenennen), im selben Format wie tools/rui-live.mjs der Web-App.
Gemeldet wird nur das Dokument, das die Person sehen soll (<out>/ui.json), keine work/*.json.
"""
from __future__ import annotations

import json
import os
import re
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path


def _repo_of(p: Path) -> Path:
    p = p.resolve()
    for d in [p, *p.parents]:
        if (d / ".git").exists():
            return d
    return Path.cwd()


def _slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:60] or "thread"


class Live:
    def __init__(self, thread: str, doc: Path, min_interval: float = 2.0):
        self.thread = thread
        self.doc = Path(doc).resolve()
        self.dir = _repo_of(self.doc.parent if self.doc.parent.exists() else Path.cwd()) / ".rui-live"
        self.file = self.dir / f"{_slug(thread)}.json"
        self.min_interval = min_interval
        self._last = 0.0
        self.focus = None

    def beat(self, note: str | None = None, focus: str | None = None, status: str = "working", force: bool = False):
        now = time.time()
        if not force and status == "working" and now - self._last < self.min_interval:
            return
        self._last = now
        if focus is not None:
            self.focus = focus
        hb = {"thread": self.thread, "doc": str(self.doc), "focus": self.focus, "note": (note or "")[:160] or None,
              "status": status, "updatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
              "docArg": str(self.doc)}
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(hb, ensure_ascii=False, indent=2), encoding="utf8")
            os.replace(tmp, self.file)
        except OSError:
            pass  # Heartbeat darf die Pipeline nie stoppen

    def done(self, note: str | None = None):
        self.beat(note, status="done", force=True)
