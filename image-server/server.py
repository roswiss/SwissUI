#!/usr/bin/env python3
"""Lokaler Bild-Server fuer SwissUI-Studio (laeuft auf dem Rechner mit der Grafikkarte).

Nimmt Auftraege aus dem LAN an und gibt PNGs zurueck:

  GET  /health                     ob ComfyUI laeuft, welche Modelle da sind
  POST /generate   (JSON)          Bild aus Prompt (Z-Image Turbo, FLUX.2 klein mit Referenzbildern, SDXL), optional freistellen/hochskalieren
  POST /remove-bg  (PNG/JPG roh)   Hintergrund entfernen (BiRefNet ueber rembg)
  POST /upscale    (PNG/JPG roh)   4x hochskalieren (Real-ESRGAN), ?scale=2 verkleinert danach auf 2x

Sicherheit:
  - ComfyUI selbst lauscht nur auf 127.0.0.1, von aussen ist nur dieser Server erreichbar.
  - Jede Anfrage braucht "Authorization: Bearer <token>" (Datei token.txt neben dem Server oder SWISSUI_IMAGE_TOKEN).
  - Nur Adressen aus privaten Netzen (Standard: 127.0.0.1, 192.168.0.0/16, 10.0.0.0/8) werden angenommen.
  - Immer nur ein Auftrag gleichzeitig auf der GPU, Anfragen sind auf 32 MB begrenzt.

    python server.py [--port 8790] [--comfy http://127.0.0.1:8188] [--allow 192.168.1.0/24]
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hmac
import io
import ipaddress
import json
import os
import random
import secrets
import sys
import time
import uuid
from pathlib import Path

import aiohttp
from aiohttp import web
from PIL import Image

HERE = Path(__file__).resolve().parent
MAX_BYTES = 32 * 1024 * 1024
MAX_SIDE = 4096

MODELS = {
    # Z-Image Turbo (Tongyi-MAI, Apache 2.0): beste Bildqualitaet in 12 GB, 8 Schritte
    "zimage": {"unet": "z_image_turbo_int8_convrot.safetensors", "clip": "qwen_3_4b_fp8_mixed.safetensors",
               "clip_type": "lumina2", "vae": "ae.safetensors", "steps": 8, "cfg": 1.0,
               "sampler": "res_multistep", "scheduler": "simple", "shift": 3.0},
    # FLUX.2 klein 4B (Black Forest Labs, Apache 2.0): kann Referenzbilder (Stilvorlagen) nutzen, 4 Schritte
    "klein": {"unet": "flux-2-klein-4b.safetensors", "clip": "qwen_3_4b_fp8_mixed.safetensors",
              "clip_type": "flux2", "vae": "flux2-vae.safetensors", "steps": 4, "cfg": 1.0, "sampler": "euler"},
    # Stable Diffusion XL Base 1.0 (OpenRAIL++-M): Reserve
    "sdxl": {"ckpt": "sd_xl_base_1.0.safetensors", "steps": 30, "cfg": 6.5, "sampler": "dpmpp_2m", "scheduler": "karras"},
}
DEFAULT_MODEL = "zimage"
MAX_REFS = 4
UPSCALER = "RealESRGAN_x4plus.pth"
UPSCALER_ANIME = "RealESRGAN_x4plus_anime_6B.pth"
DEFAULT_NEGATIVE = "text, letters, watermark, signature, blurry, jpeg artifacts, lowres, deformed, cropped"


def load_token() -> str:
    tok = os.environ.get("SWISSUI_IMAGE_TOKEN")
    if tok:
        return tok.strip()
    f = HERE / "token.txt"
    if not f.exists():
        f.write_text(secrets.token_urlsafe(32), encoding="utf-8")
        print(f"Neuer Token in {f} erzeugt", file=sys.stderr)
    return f.read_text(encoding="utf-8").strip()


def fit_size(w: int, h: int, megapixels: float) -> tuple[int, int]:
    """Groesse fuer das Modell: gleiche Proportion, rund 1 MP, Vielfache von 64."""
    scale = min(1.0, (megapixels * 1024 * 1024 / (w * h)) ** 0.5)
    return max(512, round(w * scale / 64) * 64), max(512, round(h * scale / 64) * 64)


class Comfy:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.client_id = uuid.uuid4().hex
        self.session: aiohttp.ClientSession | None = None

    async def s(self) -> aiohttp.ClientSession:
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=900))
        return self.session

    async def stats(self) -> dict:
        s = await self.s()
        async with s.get(f"{self.base}/system_stats") as r:
            return await r.json()

    async def models(self, folder: str) -> list[str]:
        s = await self.s()
        async with s.get(f"{self.base}/models/{folder}") as r:
            return await r.json() if r.status == 200 else []

    async def upload(self, png: bytes) -> str:
        s = await self.s()
        form = aiohttp.FormData()
        name = f"swissui-{uuid.uuid4().hex}.png"
        form.add_field("image", png, filename=name, content_type="image/png")
        form.add_field("overwrite", "true")
        async with s.post(f"{self.base}/upload/image", data=form) as r:
            r.raise_for_status()
            return (await r.json())["name"]

    async def run(self, graph: dict) -> bytes:
        s = await self.s()
        async with s.post(f"{self.base}/prompt", json={"prompt": graph, "client_id": self.client_id}) as r:
            body = await r.json()
            if r.status != 200:
                raise web.HTTPBadGateway(text=json.dumps({"error": "ComfyUI lehnt ab", "detail": body}))
            pid = body["prompt_id"]
        t0 = time.time()
        while True:
            await asyncio.sleep(0.5)
            async with s.get(f"{self.base}/history/{pid}") as r:
                hist = await r.json()
            if pid in hist:
                entry = hist[pid]
                st = entry.get("status", {})
                if st.get("status_str") == "error":
                    raise web.HTTPBadGateway(text=json.dumps({"error": "ComfyUI-Fehler", "detail": st.get("messages", [])[-3:]}))
                for out in entry.get("outputs", {}).values():
                    for img in out.get("images", []):
                        q = {"filename": img["filename"], "subfolder": img.get("subfolder", ""), "type": img.get("type", "output")}
                        async with s.get(f"{self.base}/view", params=q) as r:
                            return await r.read()
                raise web.HTTPBadGateway(text='{"error":"ComfyUI lieferte kein Bild"}')
            if time.time() - t0 > 900:
                raise web.HTTPGatewayTimeout(text='{"error":"Zeitueberschreitung"}')


def graph_txt2img(model: str, prompt: str, negative: str, w: int, h: int, seed: int, steps: int | None,
                  cfg: float | None, refs: list[str] | None = None) -> dict:
    """ComfyUI-Graph (API-Format). refs: bereits hochgeladene Referenzbilder (nur klein)."""
    m = MODELS[model]
    steps, cfg = steps or m["steps"], m["cfg"] if cfg is None else cfg
    save = lambda img: {"class_type": "SaveImage", "inputs": {"images": img, "filename_prefix": "swissui"}}  # noqa: E731

    if model == "sdxl":
        return {
            "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": m["ckpt"]}},
            "2": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": prompt}},
            "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": negative}},
            "4": {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
            "5": {"class_type": "KSampler", "inputs": {
                "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0], "seed": seed,
                "steps": steps, "cfg": cfg, "sampler_name": m["sampler"], "scheduler": m["scheduler"], "denoise": 1.0}},
            "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
            "7": save(["6", 0]),
        }

    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": m["unet"], "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": m["clip"], "type": m["clip_type"], "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": m["vae"]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt}},
        "5": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["4", 0]}},
    }
    if model == "zimage":
        g.update({
            "6": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": m["shift"]}},
            "7": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
            "8": {"class_type": "KSampler", "inputs": {
                "model": ["6", 0], "positive": ["4", 0], "negative": ["5", 0], "latent_image": ["7", 0], "seed": seed,
                "steps": steps, "cfg": cfg, "sampler_name": m["sampler"], "scheduler": m["scheduler"], "denoise": 1.0}},
            "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
            "10": save(["9", 0]),
        })
        return g

    # klein: Referenzbilder als ReferenceLatent an die Bedingung haengen (Stil/Motiv uebernehmen)
    pos = ["4", 0]
    for i, name in enumerate(refs or []):
        n = 20 + i * 4
        g[str(n)] = {"class_type": "LoadImage", "inputs": {"image": name}}
        g[str(n + 1)] = {"class_type": "ImageScaleToTotalPixels",
                         "inputs": {"image": [str(n), 0], "upscale_method": "lanczos", "megapixels": 1.0, "resolution_steps": 16}}
        g[str(n + 2)] = {"class_type": "VAEEncode", "inputs": {"pixels": [str(n + 1), 0], "vae": ["3", 0]}}
        g[str(n + 3)] = {"class_type": "ReferenceLatent", "inputs": {"conditioning": pos, "latent": [str(n + 2), 0]}}
        pos = [str(n + 3), 0]
    g.update({
        "6": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "7": {"class_type": "Flux2Scheduler", "inputs": {"steps": steps, "width": w, "height": h}},
        "8": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "9": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": m["sampler"]}},
        "10": {"class_type": "CFGGuider", "inputs": {"model": ["1", 0], "positive": pos, "negative": ["5", 0], "cfg": cfg}},
        "11": {"class_type": "SamplerCustomAdvanced", "inputs": {
            "noise": ["8", 0], "guider": ["10", 0], "sampler": ["9", 0], "sigmas": ["7", 0], "latent_image": ["6", 0]}},
        "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["3", 0]}},
        "13": save(["12", 0]),
    })
    return g


def graph_upscale(name: str, model_file: str) -> dict:
    return {
        "1": {"class_type": "LoadImage", "inputs": {"image": name}},
        "2": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": model_file}},
        "3": {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["2", 0], "image": ["1", 0]}},
        "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0], "filename_prefix": "swissui-up"}},
    }


REMBG_MODEL = os.environ.get("SWISSUI_REMBG_MODEL", "birefnet-general")


def remove_bg_sync(png: bytes) -> bytes:
    try:
        import torch  # noqa: F401  laedt CUDA/cuDNN aus torch\lib, die onnxruntime-gpu mitbenutzt
        import onnxruntime as ort
        from rembg import new_session, remove  # erst bei Bedarf laden
    except BaseException as e:  # rembg beendet sonst den ganzen Prozess (sys.exit)
        raise web.HTTPServiceUnavailable(text=json.dumps({"error": f"Freistellen nicht verfuegbar: {e!r}"}))
    providers = [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider") if p in ort.get_available_providers()]
    # Pro Auftrag neu laden und danach freigeben: der Grafikspeicher gehoert sonst ComfyUI
    session = new_session(REMBG_MODEL, providers=providers)
    img = Image.open(io.BytesIO(png)).convert("RGBA")
    try:
        out = remove(img, session=session, post_process_mask=True)
    finally:
        del session
        import gc
        gc.collect()
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()


def to_png(data: bytes) -> bytes:
    img = Image.open(io.BytesIO(data))
    if max(img.size) > MAX_SIDE:
        raise web.HTTPRequestEntityTooLarge(max_size=MAX_SIDE, actual_size=max(img.size), text='{"error":"Bild zu gross"}')
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def resize_png(png: bytes, w: int, h: int) -> bytes:
    img = Image.open(io.BytesIO(png))
    if img.size == (w, h):
        return png
    # Seitenverhaeltnis kann minimal abweichen (Vielfache von 64): mittig zuschneiden, dann skalieren
    sw, sh = img.size
    target = w / h
    if sw / sh > target:
        nw = round(sh * target)
        img = img.crop(((sw - nw) // 2, 0, (sw - nw) // 2 + nw, sh))
    else:
        nh = round(sw / target)
        img = img.crop((0, (sh - nh) // 2, sw, (sh - nh) // 2 + nh))
    img = img.resize((w, h), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def make_app(token: str, comfy: Comfy, allow: list) -> web.Application:
    gpu = asyncio.Lock()

    @web.middleware
    async def guard(request: web.Request, handler):
        ip = ipaddress.ip_address(request.remote or "0.0.0.0")
        if not any(ip in net for net in allow):
            return web.json_response({"error": "nicht erlaubt"}, status=403)
        auth = request.headers.get("Authorization", "")
        if not hmac.compare_digest(auth.encode(), f"Bearer {token}".encode()):
            return web.json_response({"error": "Token fehlt oder falsch"}, status=401)
        try:
            return await handler(request)
        except web.HTTPException as e:
            return web.Response(status=e.status, text=e.text or json.dumps({"error": e.reason}), content_type="application/json")

    async def upscale_png(png: bytes, w: int, h: int, anime: bool) -> bytes:
        name = await comfy.upload(png)
        big = await comfy.run(graph_upscale(name, UPSCALER_ANIME if anime else UPSCALER))
        return resize_png(big, w, h)

    async def health(_):
        try:
            st = await comfy.stats()
            have = {f: set(await comfy.models(f)) for f in ("checkpoints", "diffusion_models", "text_encoders", "vae")}
            up = await comfy.models("upscale_models")
        except Exception as e:  # noqa: BLE001
            return web.json_response({"ok": False, "error": f"ComfyUI nicht erreichbar: {e}"}, status=503)

        def ready(m: dict) -> bool:
            if "ckpt" in m:
                return m["ckpt"] in have["checkpoints"]
            return m["unet"] in have["diffusion_models"] and m["clip"] in have["text_encoders"] and m["vae"] in have["vae"]

        dev = (st.get("devices") or [{}])[0]
        return web.json_response({"ok": True, "gpu": dev.get("name"), "vram_free_mb": round(dev.get("vram_free", 0) / 2**20),
                                  "models": {k: ready(m) for k, m in MODELS.items()}, "default_model": DEFAULT_MODEL,
                                  "upscalers": up, "remove_bg": REMBG_MODEL})

    async def generate(request: web.Request):
        a = await request.json()
        prompt = str(a.get("prompt") or "").strip()
        if not prompt:
            return web.json_response({"error": "prompt fehlt"}, status=400)
        model = a.get("model") or DEFAULT_MODEL
        if model not in MODELS:
            return web.json_response({"error": f"model muss {list(MODELS)} sein"}, status=400)
        w, h = int(a.get("width", 1024)), int(a.get("height", 1024))
        if not (64 <= w <= MAX_SIDE and 64 <= h <= MAX_SIDE):
            return web.json_response({"error": f"Groesse 64..{MAX_SIDE}"}, status=400)
        refs_b64 = a.get("reference") or []
        if refs_b64 and model != "klein":
            return web.json_response({"error": "Referenzbilder gehen nur mit model 'klein'"}, status=400)
        if len(refs_b64) > MAX_REFS:
            return web.json_response({"error": f"hoechstens {MAX_REFS} Referenzbilder"}, status=400)
        try:
            refs_png = [to_png(base64.b64decode(r)) for r in refs_b64]
        except (ValueError, OSError):
            return web.json_response({"error": "reference: Liste von PNG/JPG als Base64"}, status=400)
        seed = int(a.get("seed", random.randint(0, 2**31 - 1)))
        gw, gh = fit_size(w, h, 1.0)
        async with gpu:
            t0 = time.time()
            refs = [await comfy.upload(p) for p in refs_png]
            png = await comfy.run(graph_txt2img(model, prompt, a.get("negative") or DEFAULT_NEGATIVE, gw, gh, seed,
                                                a.get("steps"), a.get("cfg"), refs))
            if (w, h) != (gw, gh):
                png = await upscale_png(png, w, h, bool(a.get("anime"))) if w > gw or h > gh else resize_png(png, w, h)
            if a.get("remove_bg"):
                png = await asyncio.to_thread(remove_bg_sync, png)
        return web.Response(body=png, content_type="image/png",
                            headers={"X-Seed": str(seed), "X-Model": model, "X-Seconds": f"{time.time() - t0:.1f}"})

    async def remove_bg(request: web.Request):
        png = to_png(await request.read())
        async with gpu:
            out = await asyncio.to_thread(remove_bg_sync, png)
        return web.Response(body=out, content_type="image/png")

    async def upscale(request: web.Request):
        png = to_png(await request.read())
        scale = float(request.query.get("scale", 4))
        if not 1 <= scale <= 4:
            return web.json_response({"error": "scale 1..4"}, status=400)
        img = Image.open(io.BytesIO(png))
        w, h = round(img.width * scale), round(img.height * scale)
        if max(w, h) > MAX_SIDE * 2:
            return web.json_response({"error": "Ergebnis zu gross"}, status=400)
        async with gpu:
            out = await upscale_png(png, w, h, request.query.get("anime") == "1")
        return web.Response(body=out, content_type="image/png")

    app = web.Application(middlewares=[guard], client_max_size=MAX_BYTES)
    app.router.add_get("/health", health)
    app.router.add_post("/generate", generate)
    app.router.add_post("/remove-bg", remove_bg)
    app.router.add_post("/upscale", upscale)
    return app


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--comfy", default="http://127.0.0.1:8188")
    ap.add_argument("--allow", nargs="*", default=["127.0.0.1/32", "192.168.0.0/16", "10.0.0.0/8"])
    args = ap.parse_args()
    allow = [ipaddress.ip_network(n) for n in args.allow]
    token = load_token()
    print(f"SwissUI Bild-Server auf {args.host}:{args.port}, ComfyUI {args.comfy}, erlaubt: {', '.join(args.allow)}", file=sys.stderr)
    web.run_app(make_app(token, Comfy(args.comfy), allow), host=args.host, port=args.port, access_log=None)


if __name__ == "__main__":
    main()
