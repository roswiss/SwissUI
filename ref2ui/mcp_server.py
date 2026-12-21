"""MCP-Server (stdio, ohne Zusatzpakete) mit genau einem Werkzeug: image_to_roblox_ui.

Jede Claude-Instanz, die dieses Repository öffnet, bekommt das Werkzeug über .mcp.json.
Der Ablauf steckt vollständig in pipeline.run(); das Werkzeug hat keine Stellschrauben ausser
Bild, Ausgabeordner, optionaler Szene und own_assets. So gibt es nichts "herumzuprompten".

Start: python -m ref2ui.mcp_server   (JSON-RPC 2.0, eine Nachricht pro Zeile)
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import traceback
from pathlib import Path

from . import config

TOOL = {
    "name": "image_to_roblox_ui",
    "description": (
        "Baut eine Roblox-UI aus EINEM Referenzbild nach, mit festem Ablauf: normalisieren, Vision-Szene "
        "(gecacht pro Bild), Messung (Kanten, Farben, Verläufe, Transparenz, Ecken, Konturen, Schrift), "
        "Komponenten-Bibliothek, Render-Diff-Schleife, gebackene Glows, Bild-Slots mit Ersatzbildern, "
        "Score + Heatmap, Prüfliste, Qualitäts-Gate. Gibt Pfade zu ui.json (Schema v2), preview.png, "
        "heatmap.png, report.md und das Gate-Ergebnis zurück. Ohne gecachte Szene und ohne Claude-API "
        "zuerst die Szene mit `python -m ref2ui prompt <bild>` erstellen und als vision_scene übergeben."),
    "inputSchema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["image"],
        "properties": {
            "image": {"type": "string", "description": "Pfad zum Referenzbild (PNG/JPG)"},
            "out": {"type": "string", "description": "Ausgabeordner (Standard: ref2ui-out/<bildname>)"},
            "vision_scene": {"type": "string", "description": "Pfad zu einer Szene nach dem Schema (optional)"},
            "own_assets": {"type": "boolean", "description": "Die Grafik im Bild gehört der Person: Bildbereiche 1:1 übernehmen"},
            "thread": {"type": "string", "description": "Titel deines Threads für den Live-Heartbeat der Web-App"},
        },
    },
}


def call_tool(args):
    from . import pipeline
    image = args["image"]
    out = args.get("out") or str(Path("ref2ui-out") / Path(image).stem)
    logbuf = io.StringIO()
    with contextlib.redirect_stdout(logbuf):
        res = pipeline.run(image, out, args.get("vision_scene"), bool(args.get("own_assets", False)),
                           log=lambda s: print(s), thread=args.get("thread"))
    sc = res["stages"]["score"]
    summary = {
        "gate_passed": res["gate"]["passed"],
        "ui_fidelity": sc["ui"]["fidelity"],
        "geometry_px": sc["geometry_px"],
        "export_full_fidelity": sc["export_full"]["fidelity"],
        "areas": {k: v["fidelity"] for k, v in sc["areas"].items()},
        "files": {k: str(Path(res["out"]) / f) for k, f in
                  (("document", "ui.json"), ("preview", "preview.png"), ("heatmap", "heatmap.png"),
                   ("compare", "compare.png"), ("report", "report.md"), ("slots", "assets/slots.json"))},
        "findings": res["stages"]["critic"],
        "log": logbuf.getvalue().splitlines()[-30:],
    }
    return summary


def handle(msg):
    mid = msg.get("id")
    method = msg.get("method")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": msg.get("params", {}).get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "ref2ui", "version": config.VERSION}}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": [TOOL]}}
    if method == "tools/call":
        p = msg.get("params", {})
        if p.get("name") != TOOL["name"]:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "unbekanntes Werkzeug"}}
        try:
            out = call_tool(p.get("arguments", {}))
            return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=1)}],
                                                            "isError": not out["gate_passed"]}}
        except SystemExit as e:
            return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": str(e)}], "isError": True}}
        except Exception:
            return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": traceback.format_exc()[-3000:]}], "isError": True}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if mid is None:
        return None  # Benachrichtigung (z. B. notifications/initialized)
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Methode {method} unbekannt"}}


def main():
    # MCP verlangt UTF-8, Windows-Konsole nutzt sonst cp1252
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = handle(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
