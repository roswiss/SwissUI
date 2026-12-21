#!/usr/bin/env python3
"""Local SwissUI MCP server. See INSTALL_AI.md for client configuration.
Use python mcp_stdio.py from the repository root after installation.
For optional local HTTP run python ai/rui_mcp.py --http 8765 in the virtual environment."""
import json
import os
import secrets
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rui_core as core  # noqa: E402
import rui_canvas as canvas  # noqa: E402
import canvas_tasks  # noqa: E402
import rui_lighting  # noqa: E402
import rui_reconstruct  # noqa: E402
import rui_evidence  # noqa: E402
import rui_review  # noqa: E402
import canvas_delivery  # noqa: E402
import rui_to_canvas  # noqa: E402

SERVER = {"name": "swissui-studio", "version": "0.2.0"}
PROTOCOLS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]

INSTRUCTIONS = (
    "Read rui_guide, rui_documents and rui_canvas_help. Work on a native Roblox UI document. "
    "Create a canvas with rui_new or inspect an existing page with rui_inspect. Report progress via rui_live. "
    "Use rui_canvas for edits, rui_vector for artwork and rui_lookup for API details. "
    "Check the revision before writing. Validate and measure desktop and phone, then inspect the rendered images. "
    "Use rui_flow for interactions. Export or deploy only on request. Finish with rui_live done."
)

S = {"type": "string"}
PLANNERS = (canvas_tasks, rui_lighting, rui_reconstruct, rui_to_canvas, canvas_delivery)
PLANNER_BY_NAME = {tool["name"]: module for module in PLANNERS for tool in module.TOOLS}
TOOLS = canvas.TOOLS + [tool for module in PLANNERS for tool in module.TOOLS] + rui_evidence.TOOLS + rui_review.TOOLS + [
    {"name": "rui_guide", "description": "Arbeitsablauf und Designregeln. Zuerst einmal lesen.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "rui_documents", "description": "Alle UI-Dokumente (documents/, Beispiele) und Vorlagen auflisten.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "rui_read", "description": "Ein Dokument als JSON lesen.",
     "inputSchema": {"type": "object", "properties": {"path": S,"pageId":S}, "required": ["path"]}},
    {"name": "rui_new", "description": "Neues Dokument in documents/ anlegen. Für neue Entwürfe template 'canvas' wählen. Standard 'blank' oder Pfad eines Beispiels möglich.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string", "description": "z. B. 'Inventory'"},
                                                      "template": {"type": "string", "default": "blank"}},
                     "required": ["name"]}},
    {"name": "rui_write", "description": "Ganzes Dokument schreiben und pruefen. Antwort enthaelt Fehler/Warnungen.",
     "inputSchema": {"type": "object", "properties": {"path": S, "document": {"type": "object"}}, "required": ["path", "document"]}},
    {"name": "rui_patch", "description": "Gezielte Aenderungen per id, danach pruefen. ops: "
                                         "{op:'set',id,property,value[,field:'tokens']} | {op:'unset',id,property} | {op:'attr',id,key:'name',value} | "
                                         "{op:'add',parent,node[,index]} | {op:'remove',id} | {op:'replace',id,node} | "
                                         "{op:'json',pointer,value}. Bei einem Fehler wird nichts gespeichert.",
     "inputSchema": {"type": "object", "properties": {"path": S, "ops": {"type": "array", "items": {"type": "object"}}},
                     "required": ["path", "ops"]}},
    {"name": "rui_validate", "description": "Dokument gegen Schema, Roblox API Registry und Designregeln pruefen. policy=true: zusaetzlich Regel-Hinweise P1-P7 "
                                            "(Zufallskaeufe, Preis, Schliessen, Countdown, externe Verweise, Handel, Freitext; Elemente brauchen dafuer role).",
     "inputSchema": {"type": "object", "properties": {"path": S, "policy": {"type": "boolean"},
                                                      "into": {"type": "string", "description": "Spielprojekt (Abschaltungen aus rui.project.json policy.disable)"}},
                     "required": ["path"]}},
    {"name": "rui_render", "description": "Vorschau-Bilder wie in Roblox (eigener, gegen Studio vermessener Renderer). "
                                          "devices: desktop, laptop, tablet, phone, phone-small, iphone16pro oder 'WxH[-touch]'. "
                                          "play=true zeigt Topbar/Insets, zones=true die CoreGui-Sperrzonen.",
     "inputSchema": {"type": "object", "properties": {
         "path": S, "devices": {"type": "array", "items": S, "default": ["desktop", "phone"]},
         "theme": {"type": "string", "description": "id eines Theme-StyleSheets, z. B. theme-light"},
         "play": {"type": "boolean"}, "zones": {"type": "boolean"},
         "press": {"type": "string", "description": "ids im Press-Zustand, kommagetrennt"}},
         "required": ["path"]}},
    {"name": "rui_assets", "description": "Bilder eines Dokuments: action status (Tabelle), generate (ohne yes nur Plan und Kosten; Kosten nur mit Zustimmung der Person), "
                                          "upload (Open Cloud, Sperrdatei im Spielprojekt into), moderation (Pruefstatus aktualisieren).",
     "inputSchema": {"type": "object", "properties": {"action": {"type": "string", "enum": ["status", "generate", "upload", "moderation"]},
                                                      "path": S, "into": S, "yes": {"type": "boolean"},
                                                      "only": {"type": "array", "items": S}},
                     "required": ["action"]}},
    {"name": "rui_design", "description": "Design-Datei des Spiels (gemeinsame Tokens, Themes, Library-StyleSheets). action show: vor dem Bauen lesen und nur diese Tokens benutzen. "
                                          "action gallery: jede Komponente in jeder Variante und jedem Theme als Bild. action extract: Tokens/Themes eines Dokuments in eine Design-Datei ziehen und durch imports ersetzen (Datei vorhanden: wird ergaenzt).",
     "inputSchema": {"type": "object", "properties": {"action": {"type": "string", "enum": ["show", "extract", "gallery"]},
                                                      "path": S, "design": S, "into": S, "out": S},
                     "required": ["action", "path"]}},
    {"name": "rui_matrix", "description": "Vorschau-Matrix: Geraete x Themes x Sprachen (normal, pseudo = +40 % Text) x Datenlagen (leer, normal, extrem) auf einer Seite. Zum Pruefen vor dem Fertigmelden.",
     "inputSchema": {"type": "object", "properties": {"path": S, "devices": {"type": "array", "items": S}, "themes": {"type": "array", "items": S},
                                                      "locales": {"type": "array", "items": S}, "scenarios": {"type": "array", "items": S}},
                     "required": ["path"]}},
    {"name": "rui_diff", "description": "Visueller Diff zweier Fassungen (ohne newPath: gegen den letzten Git-Stand). Bilder mit markierten Unterschieden und Liste geaenderter Knoten/Properties.",
     "inputSchema": {"type": "object", "properties": {"path": S, "newPath": S, "devices": {"type": "array", "items": S}, "theme": S},
                     "required": ["path"]}},
    {"name": "rui_lookup", "description": "Roblox-Klasse (alle schreibbaren Properties inkl. geerbter, Typ, Default, Feature-Status) oder Enum nachschlagen.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string", "description": "z. B. UIListLayout, FillDirection"},
                                                      "filter": {"type": "string", "description": "nur Properties, die das enthalten"}},
                     "required": ["name"]}},
    {"name": "rui_export", "description": "Export: 'react-luau' (ModuleScripts, jsdotlua/react) oder 'instances' (Luau-Script, das in Studio native Instances anlegt). Nur wenn die Person es will. "
                                          "into = Pfad eines freigegebenen Spielprojekts (rui.project.json): schreibt direkt in dessen exportDir, nur geaenderte Dateien.",
     "inputSchema": {"type": "object", "properties": {"path": S, "format": {"type": "string", "enum": ["react-luau", "instances"]},
                                                      "into": {"type": "string", "description": "Spielprojekt (von der Person mit 'rui project add' freigegeben)"},
                                                      "debugIds": {"type": "boolean"},
                                                      "runtime": {"type": "string", "enum": ["embedded", "package"]}},
                     "required": ["path", "format"]}},
    {"name": "rui_studio", "description": "Roblox Studio ueber das Studio-Plugin steuern. action: status (verbunden? Place? freigegeben?), "
                                          "import (Dokument als native Instances in Studio, bleibt per Live-Sync aktuell), push (Aenderungen der Person "
                                          "aus Studio ins Dokument zurueckschreiben), measure (Geometrie/Farben/TextBounds in Studio je rui_id), "
                                          "select (Objekt target auswaehlen), remove. import/remove nur in Places, die die Person im Plugin freigegeben hat.",
     "inputSchema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["status", "import", "push", "measure", "select", "remove"]},
         "path": {"type": "string", "description": "Dokument, nur fuer import"},
         "target": {"type": "string", "description": "rui_id, nur fuer select"}},
         "required": ["action"]}},
    {"name": "rui_live", "description": "Der Person in der Web-App (127.0.0.1:5178) zeigen, woran du arbeitest. Beim Start, nach jeder Aenderung (spaetestens alle 60 s) und am Ende mit done=true.",
     "inputSchema": {"type": "object", "properties": {
         "path": S, "focus": {"type": "string", "description": "id des Elements, das du gerade bearbeitest"},
         "note": {"type": "string", "description": "kurz, in der Sprache der Person"},
         "done": {"type": "boolean"}, "thread": {"type": "string", "description": "optional, Standard: Name deiner KI"}}}},
    {"name": "rui_image", "description": "Grafik (Icon, Rahmen, Hintergrund, Glow) auf dem eigenen Image server erzeugen "
                                         "und als assets/raw/<name>.png speichern. Danach assets/tools/postprocess.py. "
                                         "Braucht SWISSUI_IMAGE_URL und SWISSUI_IMAGE_TOKEN (image-server/README.md).",
     "inputSchema": {"type": "object", "properties": {
         "name": {"type": "string", "description": "Dateiname ohne Endung, z. B. icon-shop"},
         "prompt": {"type": "string", "description": "englisch, Motiv und Stil; fuer freigestellte Grafiken 'plain flat light grey background'"},
         "width": {"type": "integer", "default": 1024}, "height": {"type": "integer", "default": 1024},
         "model": {"type": "string", "enum": ["klein", "zimage", "sdxl"], "default": "klein",
                   "description": "klein: kann Stilvorlagen nutzen (empfohlen). zimage: reine Textbeschreibung."},
         "style_refs": {"type": "array", "items": {"type": "string"}, "maxItems": 4,
                        "description": "Namen vorhandener Bilder in assets/raw (ohne .png) als Stilvorlage, z. B. ['icon-atk','icon-feed']. "
                                       "Prompt dann: 'Create a new icon in exactly the same art style as the reference images ... Subject: ...'"},
         "remove_bg": {"type": "boolean", "default": True, "description": "Hintergrund entfernen (fuer Icons, Rahmen)"},
         "overwrite": {"type": "boolean", "default": False, "description": "vorhandenes Bild gleichen Namens ersetzen"},
         "seed": {"type": "integer"}},
         "required": ["name", "prompt"]}},
]


# Keep the tool descriptions in sync with the English onboarding guide.
from agent_help import localize_tools
localize_tools(TOOLS)


def image(a):
    """Bild beim Image server (image-server/server.py) bestellen und unter assets/raw/ ablegen."""
    import re
    import urllib.error
    import urllib.request
    url, token = os.environ.get("SWISSUI_IMAGE_URL"), os.environ.get("SWISSUI_IMAGE_TOKEN")
    if not url or not token:
        raise core.RuiError("Configure SWISSUI_IMAGE_URL and SWISSUI_IMAGE_TOKEN for the optional image service.")
    name = a["name"]
    if not re.fullmatch(r"[A-Za-z0-9_@.-]{1,80}", name) or ".." in name:
        raise core.RuiError("Use only letters, digits, - _ @ . in the name.")
    import base64
    raw = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "raw")
    body = {"prompt": a["prompt"], "model": a.get("model") or "klein", "width": int(a.get("width") or 1024),
            "height": int(a.get("height") or 1024), "remove_bg": a.get("remove_bg", True)}
    if a.get("seed") is not None:
        body["seed"] = int(a["seed"])
    out = os.path.join(raw, name + ".png")
    if os.path.exists(out) and not a.get("overwrite"):
        raise core.RuiError(f"assets/raw/{name}.png already exists. Choose another name or use overwrite=true.")
    refs = a.get("style_refs") or []
    if refs:
        if body["model"] != "klein":
            raise core.RuiError("style_refs requires model 'klein'")
        body["reference"] = []
        for r in refs[:4]:
            if not re.fullmatch(r"[A-Za-z0-9_@.-]{1,80}", r) or ".." in r:
                raise core.RuiError(f"style_refs: invalid name {r}")
            p = os.path.join(raw, r + ".png")
            if not os.path.exists(p):
                raise core.RuiError(f"style_refs: assets/raw/{r}.png is missing")
            with open(p, "rb") as f:
                body["reference"].append(base64.b64encode(f.read()).decode())
    req = urllib.request.Request(url.rstrip("/") + "/generate", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=900) as resp:
            png, seed, secs = resp.read(), resp.headers.get("X-Seed"), resp.headers.get("X-Seconds")
    except urllib.error.HTTPError as e:
        raise core.RuiError(f"Image server {e.code}: {e.read().decode(errors='replace')[:300]}")
    except urllib.error.URLError as e:
        raise core.RuiError(f"Image server unavailable: {e.reason}")
    os.makedirs(raw, exist_ok=True)
    with open(out, "wb") as f:
        f.write(png)
    with open(os.path.join(raw, name + ".json"), "w", encoding="utf-8") as f:
        meta = {k: v for k, v in body.items() if k != "reference"}
        json.dump({"backend": "local", **meta, "style_refs": refs, "seed": seed}, f, indent=2)
    return ({"path": os.path.relpath(out).replace("\\", "/"), "seed": seed, "seconds": secs,
             "next": "python assets/tools/postprocess.py --only " + name},
            [{"type": "image", "data": base64.b64encode(png).decode(), "mimeType": "image/png"}])


CLIENT_NAMES = {"claude-code": "Claude Code", "claude-ai": "Claude", "cursor": "Cursor", "cursor-vscode": "Cursor",
                "visual studio code": "Copilot (VS Code)", "vscode": "Copilot (VS Code)", "gemini-cli-mcp-client": "Gemini CLI",
                "codex-mcp-client": "Codex", "openai-mcp": "ChatGPT", "windsurf-client": "Windsurf"}


def pretty_client(name):
    return CLIENT_NAMES.get(name.lower(), name)


class Session:
    def __init__(self):
        self.client = "KI"

    def thread(self, args):
        return args.get("thread") or self.client

    def call(self, name, a):
        if name in PLANNER_BY_NAME:
            return PLANNER_BY_NAME[name].dispatch(name,a), []
        if name == "rui_evidence":
            return rui_evidence.open_run(a)
        if any(t["name"] == name for t in rui_review.TOOLS):
            return rui_review.dispatch(name,a,self.thread(a))
        if any(t["name"] == name for t in canvas.TOOLS):
            return canvas.dispatch(name, a, self.thread(a))
        if name == "rui_guide":
            return core.guide()["guide"], []
        if name == "rui_documents":
            return core.documents(), []
        if name == "rui_read":
            result = core.read(a["path"])
            if "pageId" in a:
                result["document"] = canvas.workbook.standalone(result["document"],a["pageId"])
            return result, []
        if name == "rui_new":
            r = core.new(a["name"], a.get("template") or "blank")
            core.live(self.thread(a), r["path"], note=f"Neues Dokument {r['path']}")
            if r.get("ok"):
                import canvas_follow
                canvas_follow.handoff(r["path"], self.thread(a), new=True)
            return r, []
        if name == "rui_write":
            r = core.write(a["path"], a["document"])
            core.live(self.thread(a), r["path"], note="Dokument geschrieben")
            return r, []
        if name == "rui_patch":
            r = core.patch(a["path"], a["ops"])
            ids = [o.get("id") or o.get("parent") for o in (a["ops"] if isinstance(a["ops"], list) else [a["ops"]])]
            core.live(self.thread(a), r["path"], focus=next((i for i in ids if i), None), note=f"{len(r['applied'])} Aenderung(en)")
            return r, []
        if name == "rui_validate":
            return core.validate(a["path"], bool(a.get("policy")), a.get("into")), []
        if name == "rui_render":
            r = core.render(a["path"], a.get("devices"), a.get("theme"), bool(a.get("play")), bool(a.get("zones")), a.get("press"))
            imgs = [{"type": "image", "data": core.image_b64(i["out"]), "mimeType": "image/png"} for i in r["images"]]
            return r, imgs
        if name == "rui_assets":
            import rui_assets
            act = a["action"]
            if act == "status":
                return rui_assets.status(a["path"], a.get("into")), []
            if act == "generate":
                return rui_assets.generate(a["path"], bool(a.get("yes")), a.get("only")), []
            if act == "upload":
                return rui_assets.upload(a["path"], a["into"]), []
            if act == "moderation":
                return rui_assets.refresh_moderation(a["into"]), []
            raise core.RuiError("action: status, generate, upload, moderation")
        if name == "rui_design":
            import rui_design
            if a["action"] == "show":
                return rui_design.show(a["path"]), []
            if a["action"] == "extract":
                return rui_design.extract(a["path"], a.get("design"), a.get("into"), a.get("out")), []
            if a["action"] == "gallery":
                r = rui_design.gallery(a["path"])
                return r, [{"type": "image", "data": core.image_b64(r["sheet"]), "mimeType": "image/png"}]
            raise core.RuiError("action: show, extract, gallery")
        if name == "rui_matrix":
            import rui_visual
            r = rui_visual.matrix(a["path"], a.get("devices"), a.get("themes"), a.get("locales"), a.get("scenarios"))
            return r, [{"type": "image", "data": core.image_b64(r["sheet"]), "mimeType": "image/png"}]
        if name == "rui_diff":
            import rui_visual
            r = rui_visual.diff(a["path"], a.get("newPath"), a.get("devices"), a.get("theme"))
            return r, [{"type": "image", "data": core.image_b64(i["image"]), "mimeType": "image/png"} for i in r["images"]]
        if name == "rui_lookup":
            return core.lookup(a["name"], a.get("filter")), []
        if name == "rui_export":
            doc = core.read(a["path"])["document"]
            report = core.export(a["path"], a.get("format") or "react-luau", into=a.get("into"),
                                 debug_ids=a.get("debugIds"), runtime=a.get("runtime"))
            if isinstance(report, dict):
                differences = {i:g["nativeReasons"] for i,g in canvas.canvas_meta(doc,"paints").items() if g.get("nativeReasons")}
                differences.update(canvas.canvas_paints.approximations(doc,differences))
                if differences:
                    report["nativeApproximations"] = differences
                if len(canvas.workbook.catalogue(doc))>1:
                    report["exportedPage"] = "main"
            return report, []
        if name == "rui_studio":
            r = core.studio(a["action"], a.get("path"), a.get("target"))
            if a["action"] == "import":
                core.live(self.thread(a), a["path"], note="In Roblox Studio importiert")
            return r, []
        if name == "rui_live":
            return core.live(self.thread(a), a.get("path"), a.get("focus"), a.get("note"), bool(a.get("done"))), []
        if name == "rui_image":
            return image(a)
        raise core.RuiError(f"Unknown tool {name}")

    def handle(self, msg):
        """Eine JSON-RPC-Nachricht verarbeiten. Gibt Antwort-dict oder None (Notification) zurueck."""
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None:
            return None
        try:
            if method == "initialize":
                info = params.get("clientInfo") or {}
                if info.get("name"):
                    self.client = pretty_client(info["name"])
                want = params.get("protocolVersion")
                result = {"protocolVersion": want if want in PROTOCOLS else PROTOCOLS[0],
                          "capabilities": {"tools": {"listChanged": False}},
                          "serverInfo": SERVER, "instructions": INSTRUCTIONS}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                name, args = params.get("name"), params.get("arguments") or {}
                try:
                    data, extra = self.call(name, args)
                    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=1)
                    result = {"content": [{"type": "text", "text": text}] + extra, "isError": False}
                except core.RuiError as e:
                    result = {"content": [{"type": "text", "text": f"ERROR: {e}"}], "isError": True}
                except KeyError as e:
                    result = {"content": [{"type": "text", "text": f"ERROR: Missing argument {e}"}], "isError": True}
                except Exception as e:  # noqa: BLE001
                    result = {"content": [{"type": "text", "text": f"ERROR: {e!r}\n{traceback.format_exc()[-1500:]}"}], "isError": True}
            elif method in ("resources/list", "prompts/list"):
                result = {"resources": []} if method.startswith("resources") else {"prompts": []}
            else:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Unknown method {method}"}}
            return {"jsonrpc": "2.0", "id": mid, "result": result}
        except Exception as e:  # noqa: BLE001
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": repr(e)}}


def serve_stdio():
    # Immer UTF-8, auch unter Windows (Standard dort waere cp1252)
    s = Session()
    out = sys.stdout.buffer
    sys.stdout = sys.stderr  # print() aus Modulen darf das Protokoll nicht stoeren
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8", "replace").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        msgs = msg if isinstance(msg, list) else [msg]
        replies = [r for r in (s.handle(m) for m in msgs if isinstance(m, dict)) if r]
        if replies:
            body = replies if isinstance(msg, list) else replies[0]
            out.write((json.dumps(body, ensure_ascii=False) + "\n").encode("utf-8"))
            out.flush()


def serve_http(port, token):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    s = Session()
    path_ok = f"/mcp/{token}"

    class H(BaseHTTPRequestHandler):
        def _send(self, code, body=None, ctype="application/json"):
            data = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            if body is not None:
                self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path.split("?")[0] != path_ok:
                return self._send(404, {"error": "unknown path"})
            n = int(self.headers.get("Content-Length") or 0)
            try:
                msg = json.loads(self.rfile.read(n) or b"null")
            except json.JSONDecodeError:
                return self._send(400, {"error": "invalid JSON"})
            msgs = msg if isinstance(msg, list) else [msg]
            replies = [r for r in (s.handle(m) for m in msgs if isinstance(m, dict)) if r]
            if not replies:
                return self._send(202)
            self._send(200, replies if isinstance(msg, list) else replies[0])

        def do_GET(self):
            self._send(405, {"error": "nur POST"})

        def do_DELETE(self):
            self._send(200, {})

        def log_message(self, fmt, *args):
            sys.stderr.write("[rui-mcp] " + fmt % args + "\n")

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    sys.stderr.write(f"Local MCP endpoint http://127.0.0.1:{port}{path_ok} — keep the token private.\n")
    srv.serve_forever()


def main(argv):
    if "--http" in argv:
        i = argv.index("--http")
        port = int(argv[i + 1]) if len(argv) > i + 1 and argv[i + 1].isdigit() else 8765
        token = os.environ.get("RUI_MCP_TOKEN") or secrets.token_urlsafe(18)
        serve_http(port, token)
    else:
        serve_stdio()


if __name__ == "__main__":
    main(sys.argv[1:])
