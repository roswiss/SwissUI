"""Bereitet die Rohbilder aus assets/raw/ fuer Roblox auf.

    python assets/tools/postprocess.py            # alles, was in raw/ liegt
    python assets/tools/postprocess.py --only icon-atk frame-epic

Icons und Seltenheits-Symbole: freistellen, Ränder säubern, auf den Inhalt
zuschneiden, quadratisch mit gleichem Rand auffüllen, 512 und 256 px.
Rahmen: symmetrisch machen, Kanten zwischen den Ecken vereinheitlichen,
SliceCenter für 9-Slice berechnen (frames/slices.json), 512 und 256 px.
Hintergrund: 1920x1080 und 1280x720 als JPEG.
Zusätzlich: ein weicher Glow-Sprite (prozedural, keine API) und
eine Übersicht preview.png.

Braucht Pillow und numpy.
"""
from __future__ import annotations

import argparse
import json
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
ICON_SIZES = (512, 256)
FRAME_SIZES = (512, 256)
BG_SIZES = ((1920, 1080), (1280, 720))
ALPHA_FLOOR = 8  # darunter gilt ein Pixel als leer
ICON_MARGIN = 0.06  # Rand pro Seite, Anteil der Kantenlänge


# ---------------------------------------------------------------- Hilfen
def premultiplied_resize(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Skaliert ohne dunkle Säume: Farbe vor dem Filtern mit Alpha multiplizieren."""
    a = np.asarray(img.convert("RGBA")).astype(np.float32) / 255.0
    a[..., :3] *= a[..., 3:4]
    chans = [
        np.asarray(Image.fromarray(np.ascontiguousarray(a[..., i]), "F").resize(size, Image.LANCZOS))
        for i in range(4)
    ]
    out = np.clip(np.stack(chans, -1), 0, 1)
    alpha = out[..., 3:4]
    rgb = np.where(alpha > 1e-4, out[..., :3] / np.maximum(alpha, 1e-4), 0)
    res = np.concatenate([np.clip(rgb, 0, 1), alpha], -1)
    return Image.fromarray((res * 255 + 0.5).astype(np.uint8), "RGBA")


def key_out_background(img: Image.Image, tol: int = 40) -> Image.Image:
    """Fallback, falls das Modell keinen transparenten Hintergrund geliefert hat:
    Flutfüllung von den Ecken aus über Pixel, die der Eckfarbe ähneln."""
    arr = np.asarray(img.convert("RGBA")).copy()
    h, w = arr.shape[:2]
    rgb = arr[..., :3].astype(np.int32)
    corners = [rgb[0, 0], rgb[0, w - 1], rgb[h - 1, 0], rgb[h - 1, w - 1]]
    ref = np.median(np.stack(corners), 0)
    dist = np.abs(rgb - ref).sum(-1)
    similar = dist < tol * 3
    seen = np.zeros((h, w), bool)
    q = deque((y, x) for y, x in ((0, 0), (0, w - 1), (h - 1, 0), (h - 1, w - 1)) if similar[y, x])
    for y, x in q:
        seen[y, x] = True
    while q:
        y, x = q.popleft()
        for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
            if 0 <= ny < h and 0 <= nx < w and not seen[ny, nx] and similar[ny, nx]:
                seen[ny, nx] = True
                q.append((ny, nx))
    # weicher Übergang: Abstand zur Hintergrundfarbe als Alpha am Rand
    alpha = np.where(seen, 0, 255).astype(np.float32)
    edge = Image.fromarray(seen.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(3))
    border = (np.asarray(edge) > 0) & ~seen
    alpha[border] = np.clip(dist[border] / (tol * 6) * 255, 0, 255)
    arr[..., 3] = np.minimum(arr[..., 3], alpha.astype(np.uint8))
    return Image.fromarray(arr, "RGBA")


def ensure_transparent(img: Image.Image) -> tuple[Image.Image, bool]:
    img = img.convert("RGBA")
    a = np.asarray(img)[..., 3]
    if (a < 250).mean() < 0.02:  # praktisch deckend: Modell hat Transparenz ignoriert
        return key_out_background(img), True
    return img, False


def clean_alpha(img: Image.Image) -> Image.Image:
    arr = np.asarray(img).copy()
    a = arr[..., 3]
    a[a < ALPHA_FLOOR] = 0
    arr[a == 0, :3] = 0
    # einzelne Streupixel (Rauschen im leeren Bereich) entfernen
    solid = Image.fromarray((a > 0).astype(np.uint8) * 255)
    opened = solid.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(5))
    arr[np.asarray(opened) == 0] = 0
    return Image.fromarray(arr, "RGBA")


def bbox(img: Image.Image) -> tuple[int, int, int, int]:
    a = np.asarray(img)[..., 3] > ALPHA_FLOOR
    ys, xs = np.where(a)
    if not len(xs):
        raise ValueError("Bild ist leer")
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


# ---------------------------------------------------------------- Icons
def process_icon(src: Path, out_dir: Path) -> dict:
    img, keyed = ensure_transparent(Image.open(src))
    img = clean_alpha(img)
    x0, y0, x1, y1 = bbox(img)
    img = img.crop((x0, y0, x1, y1))
    side = max(img.size)
    canvas_side = int(round(side / (1 - 2 * ICON_MARGIN)))
    canvas = Image.new("RGBA", (canvas_side, canvas_side), (0, 0, 0, 0))
    canvas.paste(img, ((canvas_side - img.width) // 2, (canvas_side - img.height) // 2))
    files = []
    for s in ICON_SIZES:
        out = out_dir / f"{src.stem}@{s}.png"
        premultiplied_resize(canvas, (s, s)).save(out, optimize=True)
        files.append(out.name)
    return {"files": files, "keyedFallback": keyed}


# ---------------------------------------------------------------- Rahmen
def symmetrize(img: Image.Image) -> Image.Image:
    """Oberes linkes Viertel spiegeln: garantiert gleiche Ecken und Kanten."""
    w, h = img.size
    side = min(w, h) // 2 * 2
    img = img.crop(((w - side) // 2, (h - side) // 2, (w + side) // 2, (h + side) // 2))
    q = img.crop((0, 0, side // 2, side // 2))
    out = Image.new("RGBA", (side, side))
    out.paste(q, (0, 0))
    out.paste(q.transpose(Image.FLIP_LEFT_RIGHT), (side // 2, 0))
    out.paste(q.transpose(Image.FLIP_TOP_BOTTOM), (0, side // 2))
    out.paste(q.transpose(Image.ROTATE_180), (side // 2, side // 2))
    return out


def regularize_edges(img: Image.Image) -> tuple[Image.Image, int]:
    """Ersetzt die Kanten zwischen den Ecken durch das Profil an der Eckgrenze,
    damit 9-Slice sauber streckt. Gibt Bild und Eckgrösse (px) zurück."""
    arr = np.asarray(img).astype(np.int32)
    n = arr.shape[0]
    mid = n // 2
    a = arr[..., 3]
    # Rahmendicke aus der Mitte der linken Kante: bis das Innere leer wird
    row = a[mid, : n // 2]
    filled = np.where(row > ALPHA_FLOOR)[0]
    if not len(filled):
        raise ValueError("kein Rahmen in der Kantenmitte gefunden")
    first = filled[0]
    gap = np.where(row[first:] <= ALPHA_FLOOR)[0]
    thickness = first + (gap[0] if len(gap) else n // 4)
    depth = min(n // 2 - 1, int(thickness * 1.6) + 4)  # Glow nach innen mitnehmen
    # Ecke endet, wo die Form (Alpha) der Kante dem Profil der Kantenmitte entspricht.
    # Alpha statt Farbe, weil Licht und Verlauf entlang der Kante variieren.
    mid_alpha = a[mid, :depth]
    corner = depth
    for y in range(depth, mid):
        if np.abs(a[y, :depth] - mid_alpha).mean() < 4:
            corner = y
            break
    corner = min(corner + 2, mid - 2)
    # Kanten ab der Eckgrenze mit dem Profil an genau dieser Grenze füllen:
    # nahtloser Übergang zur Ecke und gleichmässige Streckung beim 9-Slice
    left = arr[corner, :depth].copy()
    top = arr[:depth, corner].copy()
    out = arr.copy()
    out[corner:n - corner, :depth] = left
    out[corner:n - corner, n - depth:] = left[::-1]
    out[:depth, corner:n - corner] = top[:, None]
    out[n - depth:, corner:n - corner] = top[::-1][:, None]
    # Innenfläche ausserhalb der Kanten bleibt leer
    out[depth:n - depth, depth:n - depth] = np.where(
        out[depth:n - depth, depth:n - depth, 3:4] > ALPHA_FLOOR,
        out[depth:n - depth, depth:n - depth], 0)
    return Image.fromarray(out.astype(np.uint8), "RGBA"), corner


def process_frame(src: Path, out_dir: Path) -> dict:
    img, keyed = ensure_transparent(Image.open(src))
    img = clean_alpha(img)
    x0, y0, x1, y1 = bbox(img)
    pad = 4
    img = img.crop((max(0, x0 - pad), max(0, y0 - pad), x1 + pad, y1 + pad))
    img = symmetrize(img)
    img, corner = regularize_edges(img)
    n = img.width
    entry = {"keyedFallback": keyed, "sizes": {}}
    for s in FRAME_SIZES:
        out = out_dir / f"{src.stem}@{s}.png"
        premultiplied_resize(img, (s, s)).save(out, optimize=True)
        c = int(np.ceil(corner * s / n))
        entry["sizes"][str(s)] = {
            "file": out.name,
            "SliceCenter": {"$type": "Rect", "value": [c, c, s - c, s - c]},
        }
    return entry


# ---------------------------------------------------------------- Hintergrund
def process_background(src: Path, out_dir: Path) -> dict:
    img = Image.open(src).convert("RGB")
    files = []
    for w, h in BG_SIZES:
        # auf 16:9 zuschneiden, dann skalieren
        sw, sh = img.size
        target = w / h
        if sw / sh > target:
            nw = int(sh * target)
            crop = img.crop(((sw - nw) // 2, 0, (sw + nw) // 2, sh))
        else:
            nh = int(sw / target)
            crop = img.crop((0, (sh - nh) // 2, sw, (sh + nh) // 2))
        out = out_dir / f"{src.stem}-{w}x{h}.jpg"
        crop.resize((w, h), Image.LANCZOS).save(out, quality=90, optimize=True, progressive=True)
        files.append(out.name)
    return {"files": files}


# ---------------------------------------------------------------- Prozedural
def make_glow(out_dir: Path) -> list[str]:
    """Weicher, weisser Glow; Farbe gibt Roblox über ImageColor3."""
    files = []
    for s in (256, 128):
        y, x = np.mgrid[0:s, 0:s].astype(np.float32)
        r = np.hypot(x - (s - 1) / 2, y - (s - 1) / 2) / (s / 2)
        a = np.clip(1 - r, 0, 1) ** 2.2
        arr = np.zeros((s, s, 4), np.uint8)
        arr[..., :3] = 255
        arr[..., 3] = (a * 255).astype(np.uint8)
        out = out_dir / f"glow-soft@{s}.png"
        Image.fromarray(arr, "RGBA").save(out, optimize=True)
        files.append(out.name)
    return files


def make_preview(icon_dir: Path, frame_dir: Path, out: Path) -> None:
    tiles = sorted(icon_dir.glob("*@256.png")) + sorted(frame_dir.glob("frame-*@256.png"))
    if not tiles:
        return
    cols, cell = 6, 160
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGBA", (cols * cell, rows * (cell + 20)), (32, 14, 60, 255))
    d = ImageDraw.Draw(sheet)
    for i, t in enumerate(tiles):
        im = Image.open(t).convert("RGBA").resize((128, 128), Image.LANCZOS)
        cx, cy = (i % cols) * cell, (i // cols) * (cell + 20)
        sheet.alpha_composite(im, (cx + 16, cy + 12))
        d.text((cx + 8, cy + cell - 6), t.stem.replace("@256", ""), fill=(230, 220, 255, 255))
    sheet.save(out)


# ---------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args()

    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    dirs = {k: ROOT / v for k, v in
            {"icon": "icons", "rarity": "icons", "frame": "frames", "background": "backgrounds"}.items()}
    for d in set(dirs.values()):
        d.mkdir(exist_ok=True)

    slices_path = ROOT / "frames" / "slices.json"
    slices = json.loads(slices_path.read_text()) if slices_path.exists() else {}
    report = {}
    for asset in manifest["assets"]:
        if args.only and asset["id"] not in args.only:
            continue
        src = ROOT / "raw" / f"{asset['id']}.png"
        if not src.exists():
            continue
        kind = asset["kind"]
        if kind in ("icon", "rarity"):
            report[asset["id"]] = process_icon(src, dirs[kind])
        elif kind == "frame":
            slices[asset["id"]] = report[asset["id"]] = process_frame(src, dirs[kind])
        elif kind == "background":
            report[asset["id"]] = process_background(src, dirs[kind])
        flag = " (Hintergrund per Farbe entfernt)" if report[asset["id"]].get("keyedFallback") else ""
        print(f"- {asset['id']}{flag}")

    slices_path.write_text(json.dumps(slices, indent=2) + "\n")
    make_glow(ROOT / "frames")
    make_preview(ROOT / "icons", ROOT / "frames", ROOT / "preview.png")
    print(f"{len(report)} Asset(s) aufbereitet")


if __name__ == "__main__":
    main()
