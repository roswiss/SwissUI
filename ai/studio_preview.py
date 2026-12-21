"""Local-only pixel transport for Studio edit sessions. No network upload or document changes."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

import rui_canvas as canvas
import rui_core as core

EXTENSION = "swissui.localPreview"
MAX_BYTES = 48 * 1024 * 1024
MAX_IMAGES = 64


def prepare(doc, assets, safe_image, *, write=False):
    """Give the plugin only hashes and dimensions. Keep the raw RGBA outside document storage."""
    images, warnings, cache = {}, [], {}
    remaining = MAX_BYTES
    for asset in assets:
        if asset["uri"]:
            continue
        key = asset["id"]
        canvas.require(asset["exists"], f"Lokale Bilddatei für {key} fehlt.")
        canvas.require(len(images) < MAX_IMAGES, "Maximal 64 lokale Bilder in einer Studio-Vorschau.")
        if asset["sha256"] in cache:
            images[key] = cache[asset["sha256"]]
            continue
        data = safe_image(asset["file"]).read_bytes()
        canvas.require(sha256(data).hexdigest() == asset["sha256"], "Bild seit der Prüfung geändert.")
        try:
            with Image.open(BytesIO(data)) as src:
                canvas.require(src.width * src.height <= 24000000 and not getattr(src,"is_animated",False),
                               f"{key} benötigt ein statisches Bild bis 24 Megapixel.")
                image = ImageOps.exif_transpose(src).convert("RGBA")
                before = image.size
                image.thumbnail((1024,1024), Image.Resampling.LANCZOS)
                if image.size != before:
                    warnings.append(f"{key} · Vorschau {image.width} × {image.height}, Original {before[0]} × {before[1]}.")
                pixels = image.tobytes()
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as error:
            raise core.RuiError(f"{key} ist kein lesbares Bild.") from error
        remaining -= len(pixels)
        canvas.require(remaining >= 0, "Studio-Vorschau überschreitet 48 MiB Bilddaten.")
        digest = sha256(pixels).hexdigest()
        info = {"hash":digest, "width":image.width, "height":image.height}
        images[key] = cache[asset["sha256"]] = info
        if write:
            folder = Path(core.STUDIO_DIR) / "pixels"
            target = folder / (digest + ".rgba")
            canvas.require(not folder.is_symlink() and not target.is_symlink()
                           and target.resolve().parent == Path(core.STUDIO_DIR).resolve() / "pixels",
                           "Ungültiger Pixelordner.")
            if not target.is_file() or target.read_bytes() != pixels:
                canvas.atomic(target, pixels)
    if images:
        doc.setdefault("extensions", {})[EXTENSION] = images
    return images, warnings
