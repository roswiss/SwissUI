"""Stufe "vision": Szene aus dem Referenzbild in drei festen Durchgängen.

1. Grob-Layout: Störflächen (fremde Overlays), Gruppen, Hintergrund
2. Komponenten: jede Gruppe in Bausteine der Bibliothek zerlegen (panel, text, bar, divider, slot)
3. Details: exakte Texte, Ausrichtung, Stil-Hinweise, Bild-Slots mit Art und Schutzstatus

Die Ausgabe ist nur eine grobe Szene (Boxen auf ±10 px). Alle Zahlen, die das Aussehen bestimmen
(Kanten, Farben, Verläufe, Radien, Konturen, Schriftgrösse), misst danach measure.py im Bild.

Determinismus: Das Ergebnis wird unter dem SHA-256 des normalisierten Bildes gecacht
(ref2ui/cache/<hash>.scene.json). Ein zweiter Lauf mit demselben Bild liest den Cache und ruft
kein Modell auf. Temperatur lässt sich bei den aktuellen Modellen nicht mehr setzen; der Cache
ersetzt sie. Neu erzeugen nur mit --refresh-vision.

Modell-Aufruf: Claude-API (Python-SDK `anthropic`, Modell claude-opus-5-5, strukturierte Ausgabe).
Ohne API-Zugang gibt `python -m ref2ui prompt <bild>` die drei Prompts samt Schema aus; eine
Claude-Instanz (z. B. Claude Code mit dem Skill image-to-roblox-ui) füllt sie aus und legt das
Ergebnis mit `--vision <datei>` ein. Das Schema wird in beiden Fällen gleich geprüft.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path

from . import config

CACHE_DIR = Path(__file__).resolve().parent / "cache"
MODEL = "claude-opus-5-5"

NODE_KINDS = ["group", "panel", "text", "bar", "divider", "slot"]

BOX = {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4,
       "description": "[x, y, w, h] in Pixeln des normalisierten Bildes"}

SCENE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["version", "image", "font_family", "ignore", "background", "nodes"],
    "properties": {
        "version": {"type": "integer", "const": 1},
        "image": {"type": "object", "additionalProperties": False, "required": ["width", "height"],
                  "properties": {"width": {"type": "integer"}, "height": {"type": "integer"}}},
        "font_family": {"type": "string", "description": "Vermutete Roblox-Schrift, z. B. FredokaOne"},
        "ignore": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["box", "reason"],
            "properties": {"box": BOX, "reason": {"type": "string"}}}},
        "background": {"type": "object", "additionalProperties": False, "required": ["description", "protected"],
                       "properties": {"description": {"type": "string"}, "protected": {"type": "boolean"}}},
        "nodes": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["id", "kind", "box", "parent", "z"],
            "properties": {
                "id": {"type": "string", "pattern": "^[a-z][a-z0-9]*(-[a-z0-9]+)*$"},
                "kind": {"enum": NODE_KINDS},
                "box": BOX,
                "parent": {"type": ["string", "null"]},
                "z": {"type": "integer"},
                "text": {"type": "string"},
                "align": {"enum": ["left", "center", "right"]},
                "layout": {"enum": ["grid", "list-vertical", "list-horizontal", "free"]},
                "scale": {"type": "number", "description": "Element ist vergrössert dargestellt (Hover), Faktor"},
                "fade": {"enum": ["none", "right", "left", "down", "up"],
                         "description": "Fläche läuft in diese Richtung transparent aus"},
                "slot_kind": {"enum": list(config.SLOT_KINDS)},
                "protected": {"type": "boolean", "description": "Fremde Figur, Logo oder Marke: nie kopieren"},
                "description": {"type": "string"},
            },
        }},
    },
}

PROMPTS = {
    "layout": (
        "Du analysierst den Screenshot einer Roblox-Game-UI ({w}x{h} px). Durchgang 1 von 3: Grob-Layout.\n"
        "- Markiere alles, was NICHT zur Spiel-UI gehört, als ignore (Browser-/Video-Overlays, Roblox-Topbar, Mauszeiger,"
        " Untertitel, Wasserzeichen).\n"
        "- Teile die Spiel-UI in Gruppen (kind=group): zusammengehörige Bereiche wie Detailspalte, Kopfzeile, Raster,"
        " Tooltip, Fusszeile. layout=grid/list-vertical/list-horizontal, wenn Kinder regelmässig angeordnet sind.\n"
        "- Beschreibe den Hintergrund in einem Satz; protected=true, wenn er urheberrechtlich geschützte Motive zeigt.\n"
        "- Boxen sind [x,y,w,h] in Pixeln dieses Bildes, auf etwa 10 px genau."
    ),
    "components": (
        "Durchgang 2 von 3: Komponenten. Zerlege jede Gruppe in Bausteine: panel (Fläche, Karte, Knopf-Hintergrund,"
        " Pille), text (eine Textzeile, gleiche Farbe/Schrift; verschiedenfarbige Teile = getrennte Texte), bar"
        " (Fortschrittsbalken: Box = Spur), divider (Linie), slot (gemaltes Bild: Figur, Porträt, Icon, Effekt). Ein Panel"
        " ist parent seiner Inhalte. Vergrösserte (Hover-)Elemente: box wie sichtbar, scale = Faktor. Panels, die in"
        " eine Richtung transparent auslaufen: fade."
    ),
    "details": (
        "Durchgang 3 von 3: Details. Übernimm jeden Text exakt (Gross/Klein, Satzzeichen), setze align. Für jeden slot:"
        " slot_kind (background, figure, portrait, icon, effect, decor), description (Pose, Bildausschnitt, Farben, Stil)"
        " und protected=true für bekannte fremde Figuren, Logos und Marken. Gib die vermutete Roblox-Schrift in"
        " font_family an. Gib die vollständige Szene nach dem Schema aus."
    ),
}


def image_hash(png_bytes: bytes) -> str:
    return hashlib.sha256(png_bytes).hexdigest()


def cache_path(h: str) -> Path:
    return CACHE_DIR / f"{h}.scene.json"


def validate(scene: dict) -> dict:
    import jsonschema
    jsonschema.validate(scene, SCENE_SCHEMA)
    ids = [n["id"] for n in scene["nodes"]]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        raise ValueError(f"Doppelte ids in der Szene: {sorted(dup)}")
    known = set(ids)
    for n in scene["nodes"]:
        if n["parent"] is not None and n["parent"] not in known:
            raise ValueError(f"{n['id']}: parent {n['parent']} fehlt")
        if n["kind"] == "slot" and "slot_kind" not in n:
            raise ValueError(f"{n['id']}: slot ohne slot_kind")
    return scene


def prompt_bundle(w: int, h: int) -> str:
    parts = [PROMPTS[k].format(w=w, h=h) for k in ("layout", "components", "details")]
    return "\n\n".join(parts) + "\n\nSchema:\n" + json.dumps(SCENE_SCHEMA, indent=1, ensure_ascii=False)


def run_api(png_bytes: bytes, w: int, h: int) -> dict:
    """Drei Durchgänge über die Claude-API; jeder sieht das Bild und das Ergebnis des vorigen."""
    import anthropic  # pip install anthropic; Anmeldung: `ant auth login` oder ANTHROPIC_API_KEY

    client = anthropic.Anthropic()
    img = {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                       "data": base64.standard_b64encode(png_bytes).decode()}}
    messages: list = []
    result = None
    for i, key in enumerate(("layout", "components", "details")):
        content = ([img] if i == 0 else []) + [{"type": "text", "text": PROMPTS[key].format(w=w, h=h)}]
        messages.append({"role": "user", "content": content})
        resp = client.messages.create(
            model=MODEL,
            max_tokens=16000,
            output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCENE_SCHEMA}},
            messages=messages,
        )
        if resp.stop_reason == "refusal":
            raise RuntimeError(f"Vision-Durchgang {key} abgelehnt: {resp.stop_details}")
        text = next(b.text for b in resp.content if b.type == "text")
        result = json.loads(text)
        messages.append({"role": "assistant", "content": resp.content})
    return validate(result)


def load_scene(png_bytes: bytes, w: int, h: int, vision_file: str | None = None, refresh: bool = False) -> tuple[dict, str]:
    """Liefert (szene, quelle). Reihenfolge: --vision-Datei > Cache > API."""
    h_ = image_hash(png_bytes)
    cp = cache_path(h_)
    if vision_file:
        scene = validate(json.loads(Path(vision_file).read_text(encoding="utf8")))
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cp.write_text(json.dumps(scene, indent=1, ensure_ascii=False), encoding="utf8")
        return scene, f"Datei {vision_file} (in den Cache übernommen)"
    if cp.exists() and not refresh:
        return validate(json.loads(cp.read_text(encoding="utf8"))), f"Cache {cp.name}"
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN") or _has_ant_profile()):
        raise SystemExit(
            "Keine Szene im Cache und kein Claude-API-Zugang.\n"
            "Entweder `ant auth login` (oder ANTHROPIC_API_KEY setzen) und erneut starten,\n"
            "oder `python -m ref2ui prompt <bild>` ausfüllen lassen und mit --vision <datei> übergeben.")
    scene = run_api(png_bytes, w, h)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cp.write_text(json.dumps(scene, indent=1, ensure_ascii=False), encoding="utf8")
    return scene, f"Claude-API ({MODEL}), gecacht als {cp.name}"


def _has_ant_profile() -> bool:
    return (Path.home() / ".config" / "anthropic").exists()


def png_bytes_of(im) -> bytes:
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=False)
    return buf.getvalue()
