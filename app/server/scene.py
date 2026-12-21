"""Bildstudio: vorhandene ref2ui-Szene finden oder lokal OCR ausführen."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[2]


def read_words(image):
    stream = io.BytesIO()
    image.save(stream, "PNG")
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
                             str(Path(__file__).with_name("ocr.ps1"))],
                            input=base64.b64encode(stream.getvalue()), capture_output=True,
                            check=True, timeout=14, creationflags=subprocess.CREATE_NO_WINDOW)
    return json.loads(result.stdout)[:2000]


def merge_words(words, extra):
    # Die zweite Messung ergänzt Lücken und vervollständigt abgeschnittene Wörter.
    offset = max((w["line"] for w in words), default=-1) + 1
    for b in extra:
        if len(b["text"]) < 2 or len(words) >= 2000:
            continue
        b["line"] += offset
        matches = []
        for i, a in enumerate(words):
            w, h = (max(0, min(a[k]+a[s], b[k]+b[s])-max(a[k], b[k])) for k, s in (("x","w"),("y","h")))
            if w*h > 0.35*min(a["w"]*a["h"], b["w"]*b["h"]):
                matches.append(i)
        if not matches:
            words.append(b)
        elif len(matches) == 1:
            a = words[matches[0]]
            if len(b["text"]) > len(a["text"]) and a["text"].casefold() in b["text"].casefold():
                words[matches[0]] = {**b, "line": a["line"]}


def extract(blob, prefer_cache=True):
    with Image.open(io.BytesIO(blob)) as image:
        w, h = image.size
        if image.format != "PNG" or w * h > 16777216 or max(w, h) > 8192:
            raise ValueError("Ungültige Bildgrösse oder ungültiges Format.")
        rgb = image.convert("RGB")
    # Dieselbe Normalisierung wie ref2ui.pipeline.normalize und vision.png_bytes_of.
    nh = round(h * 1920 / w)
    if prefer_cache and 0 < nh <= 8192:
        stream = io.BytesIO()
        rgb.resize((1920, nh), Image.Resampling.LANCZOS).save(stream, "PNG", optimize=False)
        key = hashlib.sha256(stream.getvalue()).hexdigest()
        cached = ROOT / "ref2ui" / "cache" / (key + ".scene.json")
        if cached.is_file():
            return {"scene": json.loads(cached.read_text(encoding="utf8")), "hash": key}
    if os.name != "nt":
        return {"words": [], "warning": "Windows-OCR fehlt. Nutze Szenenimport oder die geometrische Erkennung."}
    # Einheitlicher Messmassstab für grosse Querformate. Koordinaten anschliessend zurückrechnen.
    scale = min(1, 1920 / w, 2500 / h)
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    scaled = rgb.resize(size, Image.Resampling.LANCZOS)
    try:
        words = read_words(scaled)
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"words": [], "warning": "Windows-OCR nicht verfügbar. Sprachpaket prüfen oder Szene importieren."}
    # Helle Schrift auf farbigen Spielflächen separat lesen.
    r, g, b = scaled.split()
    light = ImageChops.darker(ImageChops.darker(r, g), b)
    try:
        merge_words(words, read_words(light.point(lambda x: max(0, min(255, 128+(190-x)*6))).convert("RGB")))
    except (OSError, subprocess.SubprocessError, ValueError):
        pass  # Die erste Messung bleibt nutzbar.
    regions = []
    try:
        if __package__:
            from .visual import Layers, read_details
        else:
            from visual import Layers, read_details
    except ImportError:
        pass  # Ältere Installation ohne OpenCV.
    else:
        layers = Layers(scaled, words)
        regions = layers.detect()
        if regions:
            try:
                read_details(layers.im, regions, read_words)
            except (OSError, subprocess.SubprocessError, ValueError):
                pass
    for word in words + regions:
        for k in ("x", "w", "y", "h"):
            word[k] = round(word[k] * (w / size[0] if k in ("x", "w") else h / size[1]))
    return {"words": words[:2000], "regions": regions}


if __name__ == "__main__":
    try:
        print(json.dumps(extract(sys.stdin.buffer.read(), "--fresh" not in sys.argv)))
    except (ValueError, OSError, Image.DecompressionBombError):
        print(json.dumps({"error": "Die Bilddatei konnte nicht verarbeitet werden."}))
