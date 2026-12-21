# Vergleicht Tinte (Textpixel) pro Textobjekt: Bounding Box, Glyphhoehe, Tintenmenge
import json, sys
from PIL import Image
web_dir = sys.argv[1] if len(sys.argv) > 1 else "out/web"
studio_dir = sys.argv[2] if len(sys.argv) > 2 else "fixtures/studio-v2b"
for size in ["1920x1080", "844x390"]:
    W = Image.open(f"{web_dir}/{size}.png").convert("L")
    S = Image.open(f"{studio_dir}/{size}.jpg").convert("L")
    lay = json.load(open(f"{web_dir}/{size}.json"))["layout"]
    print("==", size)
    for e in lay:
        if not e.get("text"): continue
        box = (int(e["x"]), int(e["y"]), int(e["x"] + e["w"]), int(e["y"] + e["h"]))
        res = []
        for im in (W, S):
            c = im.crop(box); px = c.load(); bg = sorted(c.getdata())[len(c.getdata())//2]
            xs, ys, mass = [], [], 0.0
            for y in range(c.height):
                for x in range(c.width):
                    v = px[x, y] - bg
                    if v > 60: xs.append(x); ys.append(y)
                    if v > 0: mass += v / 255
            res.append((min(xs), max(xs), min(ys), max(ys), mass) if xs else None)
        (wx0, wx1, wy0, wy1, wm), (sx0, sx1, sy0, sy1, sm) = res
        print(f"{e['id']:18s} ink web w={wx1-wx0+1:3d} h={wy1-wy0+1:2d} top={wy0:2d} mass={wm:7.1f} | studio w={sx1-sx0+1:3d} h={sy1-sy0+1:2d} top={sy0:2d} mass={sm:7.1f} | mass studio/web={sm/wm:.2f}")
