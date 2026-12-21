"""Backend 'local' fuer generate.py: Bilder vom eigenen Bild-Server (image-server/server.py) im LAN.

Nur Standardbibliothek. Braucht SWISSUI_IMAGE_URL und SWISSUI_IMAGE_TOKEN (image-server/README.md).
Mit Modell 'klein' werden vorhandene Rohbilder derselben Art als Stilvorlage mitgeschickt,
damit neue Icons genau wie die bisherigen aussehen.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

MODELS = ["klein", "zimage", "sdxl"]


def add_arguments(ap) -> None:
    ap.add_argument("--local-model", choices=MODELS, default="klein",
                    help="Modell auf dem lokalen Bild-Server (klein nutzt vorhandene Bilder als Stilvorlage)")
    ap.add_argument("--style-refs", type=int, default=2,
                    help="so viele vorhandene Rohbilder derselben Art als Stilvorlage (nur klein, 0 = aus)")
    ap.add_argument("--seed", type=int, help="fester Seed (nur local), gleich = gleiches Bild")


def local_prompt(prompt: str) -> str:
    """Lokale Modelle koennen keine Transparenz: auf flachem Hintergrund malen, der Server stellt danach frei."""
    for old in ("Fully transparent background outside the frame.", "Fully transparent background,",
                "Fully transparent background."):
        prompt = prompt.replace(old, "Plain flat light grey background,")
    return prompt.replace("fully transparent and empty", "plain flat light grey and empty")


def style_refs(manifest: dict, asset: dict, raw_dir: Path, n: int) -> list[Path]:
    """Vorhandene Rohbilder derselben Art (ohne das Asset selbst) als Stilvorlage, in Manifest-Reihenfolge."""
    same = [a["id"] for a in manifest["assets"] if a["kind"] == asset["kind"] and a["id"] != asset["id"]]
    return [raw_dir / f"{i}.png" for i in same if (raw_dir / f"{i}.png").exists()][:n]


def request_local(url: str, token: str, body: dict, retries: int = 3) -> tuple[bytes, dict]:
    data = json.dumps(body).encode()
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(url.rstrip("/") + "/generate", data=data,
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=900) as resp:
                return resp.read(), {"seed": resp.headers.get("X-Seed"), "seconds": resp.headers.get("X-Seconds")}
        except urllib.error.HTTPError as err:
            detail = err.read().decode(errors="replace")[:500]
            if err.code < 500:
                raise SystemExit(f"Bild-Server-Fehler {err.code}: {detail}")
            print(f"  Versuch {attempt}: HTTP {err.code} {detail[:200]}, warte ...", file=sys.stderr)
        except (urllib.error.URLError, TimeoutError) as err:
            print(f"  Versuch {attempt}: {err}, warte ...", file=sys.stderr)
        time.sleep(5 * attempt)
    raise SystemExit("Bild-Server nach mehreren Versuchen nicht erreichbar")


def build_prompt(manifest: dict, asset: dict) -> str:
    style = manifest["styles"][asset["kind"]]
    return f"{style}\n\nSubject: {asset['prompt']}." if asset.get("prompt") else style


def backend_local(todo: list, manifest: dict, raw_dir: Path, args) -> int:
    """todo: [(asset, out_path)]. Gibt die Anzahl erzeugter Bilder zurueck."""
    url, token = os.environ.get("SWISSUI_IMAGE_URL"), os.environ.get("SWISSUI_IMAGE_TOKEN")
    if not url or not token:
        raise SystemExit("SWISSUI_IMAGE_URL und SWISSUI_IMAGE_TOKEN setzen (siehe image-server/README.md)")
    done = 0
    for asset, out in todo:
        w, h = (int(v) for v in asset.get("size", "1024x1024").split("x"))
        transparent = asset.get("background", "transparent") == "transparent"
        model, prompt, refs = args.local_model, local_prompt(build_prompt(manifest, asset)), []
        if model == "klein" and args.style_refs:
            refs = style_refs(manifest, asset, raw_dir, args.style_refs)
            if refs:
                prompt = (f"Create a new {asset['kind']} in exactly the same art style as the reference images "
                          "(same outline thickness, shading, colors and rendering), but with a new subject. "
                          f"Subject: {asset.get('prompt') or 'see style'}. Centered"
                          + (", plain flat light grey background, no text." if transparent else ", no text."))
        body = {"prompt": prompt, "model": model, "width": w, "height": h, "remove_bg": transparent}
        if args.seed is not None:
            body["seed"] = args.seed
        print(f"- {asset['id']} ({w}x{h}, {model}, Vorlagen={[r.stem for r in refs]}, freistellen={transparent})", flush=True)
        if refs:
            body["reference"] = [base64.b64encode(r.read_bytes()).decode() for r in refs]
        png, info = request_local(url, token, body)
        out.write_bytes(png)
        meta = {"backend": "local", **{k: v for k, v in body.items() if k not in ("prompt", "reference")},
                "style_refs": [r.name for r in refs], **info, "prompt": body["prompt"]}
        (raw_dir / f"{asset['id']}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        done += 1
    return done
