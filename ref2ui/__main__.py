"""CLI: python -m ref2ui <befehl>

  run <bild> [--out DIR] [--vision SZENE.json] [--own-assets] [--refresh-vision] [--rounds N]
      Der ganze feste Ablauf. Exit-Code 0 = Gate bestanden, 2 = Gate nicht bestanden.
  prompt <bild>
      Gibt die drei Vision-Prompts samt Schema aus (für Claude-Instanzen ohne API-Zugang).
  validate <szene.json>
      Prüft eine Szene gegen das Schema.
"""
import argparse
import json
import sys
from pathlib import Path


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m ref2ui")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("image")
    r.add_argument("--out")
    r.add_argument("--vision")
    r.add_argument("--own-assets", action="store_true", help="Grafik gehört der Person: Bild-Slots 1:1 ausschneiden")
    r.add_argument("--refresh-vision", action="store_true")
    r.add_argument("--rounds", type=int)
    r.add_argument("--thread", help="Name für den Live-Heartbeat der Web-App (Standard: RUI_THREAD bzw. Bildname)")
    p = sub.add_parser("prompt")
    p.add_argument("image")
    v = sub.add_parser("validate")
    v.add_argument("scene")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        from . import pipeline
        out = a.out or str(Path("ref2ui-out") / Path(a.image).stem)
        res = pipeline.run(a.image, out, a.vision, a.own_assets, a.refresh_vision, a.rounds, thread=a.thread)
        print(json.dumps({"out": res["out"], "gate": res["gate"], "ui_fidelity": res["stages"]["score"]["ui"]["fidelity"]}, ensure_ascii=False))
        return 0 if res["gate"]["passed"] else 2
    if a.cmd == "prompt":
        from PIL import Image
        from . import vision, config
        im = Image.open(a.image)
        w, h = im.size
        W = config.TARGET_WIDTH
        print(vision.prompt_bundle(W, int(round(h * W / w))))
        return 0
    if a.cmd == "validate":
        from . import vision
        vision.validate(json.loads(Path(a.scene).read_text(encoding="utf8")))
        print("ok")
        return 0


if __name__ == "__main__":
    sys.exit(main())
