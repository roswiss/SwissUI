"""Geometrieoperationen für bestehende Vektorszenen, ohne Dateien zu erzeugen."""
import json

from rui_core import RuiError


def edit_scene(scene, edits, node_task):
    if not isinstance(scene, dict) or not scene.get("layers"):
        raise RuiError("Keine Vektorszene auf dieser Ebene. Zuerst mit vector und scene anlegen.")
    if not isinstance(edits, list) or not 1 <= len(edits) <= 128:
        raise RuiError("1 bis 128 Vektoränderungen erwartet")
    if len(json.dumps(edits, ensure_ascii=False, allow_nan=False).encode()) > 524288:
        raise RuiError("Maximal 512 KiB Vektoränderungen pro Aufruf")
    return json.loads(node_task("vector.js", {"scene": scene, "edits": edits}, "edit"))
