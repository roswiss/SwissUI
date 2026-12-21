"""Lokaler Vergleich zwischen UI-Piktogrammen und kurzen Motivbeschreibungen."""
import base64
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import urllib.request

import numpy as np
from PIL import Image, ImageOps

STORE = Path(__file__).resolve().parents[2] / "out/models/clip-b32"
REVISION = "6b7c523703ae26e39be4b03774966f8571c7f523"
FILES = {
    "tokenizer.json": ("f7f3b7af117d467b58374797691a6438d3e6b9e9cef800dfd5dced7f697a90cd", 2224119),
    "onnx/vision_model_quantized.onnx": ("583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299", 89117001),
    "onnx/text_model_quantized.onnx": ("73baab855d406190da9faa498cfedf65f15cf309f4cc7385b7b032e6d08e5c3a", 64504507),
}
# Mehrere Vorlagen je Bedeutung, einschliesslich Motiven ohne Navigationsziel.
ICONS = {
    "settings": ["a settings cogwheel", "a gear icon", "a cog wheel with teeth and a hole"],
    "shop": ["a shopping cart", "a shopping basket", "a shopping bag store",
             "a plastic grocery shopping basket with a handle", "a supermarket basket icon"],
    "inventory": ["a backpack", "a school backpack with straps", "an inventory bag"],
    "rewards": ["a gift box with a ribbon", "a wrapped present", "a treasure chest"],
    "codes": ["the Twitter bird logo", "a twitter bird silhouette", "the white Twitter logo"],
    "friends": ["a group of people", "two user silhouettes", "a group of friends",
                "a white silhouette of three people", "add friend user plus symbol"],
    "stats": ["a rising bar chart", "a graph of statistics", "bars with an upwards arrow"],
    "quests": ["a parchment scroll", "a quest scroll with an exclamation mark", "a tasks checklist"],
    "music": ["a music note", "two musical notes", "a musical note symbol",
              "a black stereo speaker cabinet with two woofers", "a boombox radio"],
    "audio": ["a speaker volume symbol", "a speaker with sound waves"],
    "ranking": ["a trophy cup", "a winners podium"],
    "pets": ["an animal paw print", "a pet paw", "a cute cubical pet cat face", "a cube shaped puppy"],
    "map": ["a folded map", "a map location marker", "a compass rose"],
    "help": ["a question mark", "a help symbol"],
    "mail": ["a closed envelope", "an email envelope"],
    "search": ["a magnifying glass", "a search icon", "a blue magnifying glass with a handle"],
    "home": ["a house with a roof", "a home symbol"],
    "other": ["the roblox logo", "a game controller", "a padlock", "a close X button",
              "a plus sign", "a speech bubble", "a star", "a coin", "a gem", "a diamond",
              "a warning triangle", "a heart", "a hamburger menu", "an arrow", "a flag",
              "a play triangle", "a crown", "a skull", "a character face", "a sword", "a shield",
              "the letter i", "a clock", "a calendar", "a door", "a circle", "a check mark",
              "a square", "an abstract shape", "a lightning bolt", "a lock", "a bell"],
}
CONTEXT = ["a blurry patch of scenery", "a fragment of a video game background",
           "a cropped piece of text", "colored rectangles and lines", "a plain texture",
           "letters or numbers", "a low resolution building or tree", "an empty button"]


def install():
    # Ein Modell-Download findet ausschliesslich beim expliziten Einrichten statt.
    STORE.mkdir(parents=True, exist_ok=True)
    for name, (digest, length) in FILES.items():
        dest = STORE / Path(name).name
        if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == digest:
            continue
        url = f"https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/{REVISION}/{name}"
        with urllib.request.urlopen(url, timeout=90) as response:
            data = response.read(length + 1)
        if len(data) != length or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Prüfsumme für {name} stimmt nicht.")
        atomic(dest, data)
    prototypes()


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    Path(tmp.name).replace(path)


def model(kind):
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    opts.inter_op_num_threads = 1
    return ort.InferenceSession(str(STORE / f"{kind}_model_quantized.onnx"),
                                sess_options=opts, providers=["CPUExecutionProvider"])


def normalize(x):
    return x / np.maximum(1e-8, np.linalg.norm(x, axis=-1, keepdims=True))


def prototypes():
    descriptions = [(key, [f"a video game UI icon of {term}", f"{term}, simple button icon"])
                    for key, terms in ICONS.items() for term in terms]
    descriptions.extend(("other", [s]) for s in CONTEXT)
    digest = hashlib.sha256(json.dumps([REVISION, descriptions]).encode()).hexdigest()
    cache = STORE / ("prompts-" + digest[:16] + ".bin")
    if not cache.is_file():
        from tokenizers import Tokenizer
        tokenizer = Tokenizer.from_file(str(STORE / "tokenizer.json"))
        tokenizer.enable_padding(pad_id=49407, pad_token="<|endoftext|>")
        encoder = model("text")
        phrases = [text for _, texts in descriptions for text in texts]
        ids = np.array([row.ids for row in tokenizer.encode_batch(phrases)], dtype=np.int64)
        vectors = normalize(np.concatenate([encoder.run(None, {"input_ids": chunk})[0]
                                            for chunk in np.array_split(ids, (len(ids)+15)//16)]))
        result, offset = [], 0
        for _, texts in descriptions:
            result.append(vectors[offset:offset+len(texts)].mean(0))
            offset += len(texts)
        atomic(cache, normalize(np.array(result, dtype=np.float32)).tobytes())
    return [k for k, _ in descriptions], np.fromfile(cache, dtype=np.float32).reshape(len(descriptions), 512)


def unpack(item):
    w, h = item["w"], item["h"]
    if type(w) is not int or type(h) is not int or not (8 <= w <= 192 and 8 <= h <= 192):
        raise ValueError("Ausschnitt zu klein oder zu gross.")
    raw = base64.b64decode(item["rgb"], validate=True)
    if len(raw) != w*h*3:
        raise ValueError("Ungültige Farbdaten.")
    return Image.frombytes("RGB", (w, h), raw)


def prepare(im):
    im = im.resize((224, 224), Image.Resampling.BICUBIC)
    pixels = np.asarray(im, dtype=np.float32) / 255
    pixels -= np.array([.48145466, .4578275, .40821073], dtype=np.float32)
    pixels /= np.array([.26862954, .26130258, .27577711], dtype=np.float32)
    return pixels.transpose(2, 0, 1)


def cogwheel(image):
    """Hell-dunkel-hell entlang der Speichen, periodische Zähne am Aussenrand."""
    import cv2
    gray = np.asarray(image.convert("L").resize((96, 96), Image.Resampling.BILINEAR))
    edges = cv2.Canny(gray, 12, 36)
    angles = np.arange(96)*2*np.pi/96
    radii = np.arange(46)[:, None]
    for c in cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(c)
        cx, cy = x+w/2-.5, y+h/2-.5
        if not (7<=w<=43 and 7<=h<=43 and .7<w/h<1.4 and
                abs(cx-48)<13 and abs(cy-48)<13 and cv2.contourArea(c)>.48*w*h):
            continue
        d = (w+h)*.25
        px = np.clip(np.rint(cx+radii*np.cos(angles)), 0, 95).astype(int)
        py = np.clip(np.rint(cy+radii*np.sin(angles)), 0, 95).astype(int)
        ring = gray[py, px].astype(float)
        rim = np.median(ring[int(d*1.25):int(d*1.6)])
        background = np.median(ring[43:46] if d>16 else ring[33:45])
        if abs(rim-background)<22:
            continue
        filled = (ring-(rim+background)/2)*np.sign(rim-background)>0
        start = int(d*1.36)
        if filled[start:start+2].mean()<.89:
            continue
        # Bei grossen Piktogrammen reichen einzelne Zähne bis zum Rand.
        # Eine leere letzte Zeile unterscheidet dies von einer Lücke am Start.
        depth = np.argmax(~np.pad(filled[start:], ((0,1),(0,0))),axis=0)
        if (depth==0).mean()>.16:
            continue
        length = start + depth
        radius = np.median(length)
        if not 1.7<radius/d<4.8:
            continue
        wave = np.fft.rfft(np.clip(length,radius*.72,radius*1.28)-radius)
        power = np.abs(wave[6:13])/96
        # Ein regelmässiger Ring mit 6 bis 12 klaren Zähnen. Die Energie
        # muss sich auf eine Frequenz konzentrieren, anders als bei Texturen.
        energy = np.sum(np.abs(wave[3:]/96)**2)
        if max(power) > .03*radius and max(power)**2 > .50*energy:
            return True
    return False


def classify(items):
    if type(items) is not list or not 1 <= len(items) <= 256:
        raise ValueError("Ungültige Anzahl von Symbolen.")
    labels, texts = prototypes()
    encoder = model("vision")
    results = []
    def evaluate(image):
        # Dynamische Quantisierung pro Taste, damit andere Bilder im Import
        # die Klassifikation desselben Motivs nicht verändern.
        pixels = prepare(image)[None, ...]
        vector = encoder.run(None, {"pixel_values": pixels})[0]
        scores = (normalize(vector) @ texts.T)[0]
        best = {}
        for key, value in zip(labels, scores):
            best[key] = max(best.get(key, -1), float(value))
        return sorted(best.items(), key=lambda pair: -pair[1])

    for item in items:
        image = unpack(item)
        ranking = evaluate(image)
        first, second = ranking[:2]
        kind, score = first
        margin = score - second[1]
        # Bei knappen Entscheidungen zwischen Rucksack und Einkaufstasche
        # den Umriss noch einmal mit etwas Platz am Rand betrachten.
        if {kind, second[0]} == {"inventory", "shop"} and second[1] >= .29 and margin < .016:
            padded = ImageOps.expand(image, border=round(.12*image.width), fill=image.getpixel((1, 1)))
            a, b = evaluate(padded)[:2]
            if a[0] in {kind, second[0]} and a[1]-b[1] > max(.018, 1.5*margin):
                kind, score, margin = a[0], min(dict(ranking)[a[0]], a[1]), a[1]-b[1]
        # Bei einem dominanten Rahmen muss die alternative Kategorie bereits
        # im ganzen Bild plausibel sein und im Inneren eindeutig gewinnen.
        if kind == "other" and second[1] >= .29 and margin <= .012:
            w, h = image.size
            x, y = round(w*.1), round(h*.1)
            a, b = evaluate(image.crop((x, y, w-x, h-y)))[:2]
            if a[0] == second[0] and a[1]-b[1] >= .01:
                kind, score, margin = a[0], min(second[1], a[1]), a[1]-b[1]
        gear = dict(ranking[:3]).get("settings", 0)
        if gear >= .27 and cogwheel(image):
            results.append({"kind":"settings", "score":round(gear, 5),
                            "margin":round(gear-max(v for k,v in ranking if k!="settings"), 5), "teeth":True})
        else:
            results.append({"kind":kind, "score":round(score, 5), "margin":round(margin, 5)})
    return results


if __name__ == "__main__":
    if sys.argv[1:] == ["--install"]:
        install()
        print("Lokale Symbolerkennung eingerichtet.")
    else:
        try:
            print(json.dumps(classify(json.load(sys.stdin)), allow_nan=False))
        except Exception:
            print(json.dumps({"error": "Lokales Bildmodell nicht verfügbar."}))
            sys.exit(1)
