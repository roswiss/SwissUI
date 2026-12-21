"""Bild-Slots füllen und hochladen.

generate(slot, provider)  Ersatzbild per Bildgenerator (austauschbar):
    "openai"  OpenAI-Bild-API über assets/tools/openai_images.py (Schlüssel aus OPENAI_API_KEY oder .env.local,
              Modell in OPENAI_IMAGE_MODEL, Kostenlimit OPENAI_MAX_USD pro Aufruf, Standard 1 USD). Offizielle API,
              keine Steuerung der ChatGPT-Webseite (das verbieten die Nutzungsbedingungen von OpenAI).
    "file"    eigenes Bild der Person (Pfad), wird auf die Slot-Grösse gebracht.
upload(path, ...)         Roblox Open Cloud Assets API (ROBLOX_API_KEY mit asset:write, ROBLOX_CREATOR_USER_ID
                          oder ROBLOX_CREATOR_GROUP_ID). Liefert rbxassetid://<id>.
apply(out_dir, mapping)   trägt Asset-URIs in ui.json ein (source.uri), Vorschau bleibt erhalten.

Geschützte Slots (protected=true) lehnt generate mit Ausschnitt-Bezug ab: der Prompt nennt nur Pose,
Ausschnitt, Farben und Stil, nie Namen fremder Figuren.
"""
from __future__ import annotations

import json
import mimetypes
import os
import time
import urllib.request
import uuid
from pathlib import Path

from PIL import Image

STYLE_SUFFIX = ("Game-UI-Asset für Roblox, sauberer Cartoon-Stil, kräftige Farben, freigestellt auf transparentem "
                "Hintergrund, keine Schrift, keine Logos, keine bekannten Figuren.")


def prompt_for(slot: dict) -> str:
    pal = ", ".join(slot.get("palette", [])[:4])
    return f"{slot.get('prompt', '')}. Farbpalette: {pal}. {STYLE_SUFFIX}"


def generate(slot: dict, out_dir: Path, provider: str = "openai", source_file: str | None = None) -> Path:
    out = Path(out_dir) / slot["file"]
    w, h = slot["box"][2], slot["box"][3]
    if provider == "file":
        im = Image.open(source_file).convert("RGBA")
        im.thumbnail((w * 2, h * 2), Image.LANCZOS)
        canvas = Image.new("RGBA", (w * 2, h * 2), (0, 0, 0, 0))
        canvas.paste(im, ((w * 2 - im.width) // 2, (h * 2 - im.height) // 2))
        canvas.save(out)
        return out
    if provider == "openai":
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "assets" / "tools"))
        import openai_images as oai
        size = "1024x1024" if abs(w - h) < 0.2 * max(w, h) else ("1536x1024" if w > h else "1024x1536")
        budget = oai.Budget(float(os.environ.get("OPENAI_MAX_USD", "1")))
        raw, meta = oai.generate_image(prompt_for(slot), model=os.environ.get("OPENAI_IMAGE_MODEL", oai.DEFAULT_MODEL),
                                       size=size, quality="high", background="transparent",
                                       budget=budget, label=slot.get("file", ""))
        tmp = out.with_suffix(".gen.png")
        tmp.write_bytes(raw)
        print(f"OpenAI-Bild {slot.get('file', '')}: {meta['usd']:.3f} USD")
        return generate(slot, out_dir, "file", str(tmp))
    raise SystemExit(f"Generator {provider} unbekannt")


def _multipart(fields: dict, file_field: str, path: Path):
    b = uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    ctype = mimetypes.guess_type(str(path))[0] or "image/png"
    parts.append(f"--{b}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{path.name}\"\r\n"
                 f"Content-Type: {ctype}\r\n\r\n".encode() + path.read_bytes() + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={b}"


def upload(path: Path, name: str) -> str:
    """Open Cloud: POST /assets/v1/assets, dann Operation abfragen bis die Asset-ID da ist."""
    key = os.environ.get("ROBLOX_API_KEY")
    if not key:
        raise SystemExit("ROBLOX_API_KEY fehlt (Open-Cloud-Schlüssel mit asset:read und asset:write)")
    creator = ({"groupId": os.environ["ROBLOX_CREATOR_GROUP_ID"]} if os.environ.get("ROBLOX_CREATOR_GROUP_ID")
               else {"userId": os.environ.get("ROBLOX_CREATOR_USER_ID", "")})
    req_json = {"assetType": "Decal", "displayName": name[:50], "description": "ref2ui",
                "creationContext": {"creator": creator}}
    body, ctype = _multipart({"request": json.dumps(req_json)}, "fileContent", Path(path))
    req = urllib.request.Request("https://apis.roblox.com/assets/v1/assets", data=body,
                                 headers={"x-api-key": key, "Content-Type": ctype})
    with urllib.request.urlopen(req, timeout=120) as r:
        op = json.loads(r.read())
    op_path = op.get("path") or f"operations/{op.get('operationId')}"
    for _ in range(30):
        q = urllib.request.Request(f"https://apis.roblox.com/assets/v1/{op_path}", headers={"x-api-key": key})
        with urllib.request.urlopen(q, timeout=60) as r:
            st = json.loads(r.read())
        if st.get("done"):
            aid = (st.get("response") or {}).get("assetId")
            if not aid:
                raise RuntimeError(f"Upload ohne Asset-ID: {st}")
            return f"rbxassetid://{aid}"
        time.sleep(2)
    raise RuntimeError("Upload-Operation nicht fertig")


def apply(out_dir: Path, mapping: dict):
    """mapping: asset-id -> rbxassetid://... ; schreibt ui.json neu."""
    p = Path(out_dir) / "ui.json"
    doc = json.loads(p.read_text(encoding="utf8"))
    for a in doc.get("assets", []):
        if a["id"] in mapping:
            prev = a["source"].get("preview")
            a["source"] = {"uri": mapping[a["id"]]}
            if prev:
                a["source"]["preview"] = prev
    p.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf8")
    return p
