"""Erzeugt die Rohbilder aus assets/manifest.json nach assets/raw/.

Bild-Baustein mit austauschbarem Backend:
    openai   offizielle OpenAI-Bild-API, eigener Schlüssel, Kostenlimit pro Lauf (Standard)
    local    eigener Bildgenerator auf dem eigenen PC (selbst installieren, Grafikkarte nötig)
    manual   nichts erzeugen: listet, welche Bilder fehlen, und wo die Prompts zum
             Einfügen in ChatGPT stehen (assets/PROMPTS.md). Bilder dann selbst nach assets/raw/<id>.png.
Die Wahl steht in .env.local (SWISSUI_IMAGE_BACKEND), --backend überschreibt sie für einen Lauf.

    python assets/tools/generate.py --set-backend openai      # Wahl bei der Einrichtung (openai, local oder manual)
    python assets/tools/generate.py --set-key                 # Schlüssel einmalig lokal speichern
    python assets/tools/generate.py --dry-run                 # zeigt, was erzeugt würde, mit Kostenschätzung
    python assets/tools/generate.py --only icon-atk           # ein einzelnes Asset
    python assets/tools/generate.py                           # alles, was in raw/ noch fehlt
    python assets/tools/generate.py --force --only bg-galaxy --max-usd 1
    python assets/tools/generate.py --postprocess             # danach gleich nachbearbeiten

Bereits vorhandene Dateien in assets/raw/ werden übersprungen, damit ein zweiter Lauf
nichts doppelt bezahlt. Stilvorlagen: vorhandene Rohbilder derselben Art (z. B. andere Icons)
gehen als Referenzbilder mit, damit neue Bilder gleich aussehen (--refs 0 schaltet das aus).
"""
from __future__ import annotations

import argparse
import getpass
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import openai_images as oai  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def build_prompt(manifest: dict, asset: dict) -> str:
    style = manifest["styles"][asset["kind"]]
    if asset.get("prompt"):
        return f"{style}\n\nSubject: {asset['prompt']}."
    return style


def style_refs(manifest: dict, asset: dict, raw_dir: Path, count: int) -> list[Path]:
    """Bis zu `count` vorhandene Rohbilder derselben Art (nicht das Asset selbst), in Manifest-Reihenfolge.
    Eine Liste `refs` im Asset überschreibt die Auswahl."""
    if count <= 0:
        return []
    ids = asset.get("refs") or [a["id"] for a in manifest["assets"]
                                if a["kind"] == asset["kind"] and a["id"] != asset["id"]]
    found = [raw_dir / f"{i}.png" for i in ids if (raw_dir / f"{i}.png").exists()]
    return found[:count]


def request_body(manifest: dict, asset: dict, args) -> dict:
    return {
        "model": args.model or manifest["model"],
        "size": asset.get("size", "1024x1024"),
        "quality": args.quality or asset.get("quality", manifest.get("quality", "high")),
        "background": asset.get("background", "transparent"),
    }


# ---------------------------------------------------------------- Backends
def backend_openai(todo, manifest, raw_dir, args) -> int:
    key = oai.load_key()
    if not key:
        raise SystemExit("Kein OpenAI-Schlüssel. Einmalig: python assets/tools/generate.py --set-key "
                         "(oder Umgebungsvariable OPENAI_API_KEY).")
    budget = oai.Budget(args.max_usd)
    done = 0
    for asset, out in todo:
        body = request_body(manifest, asset, args)
        refs = style_refs(manifest, asset, raw_dir, args.refs)
        print(f"- {asset['id']} ({body['size']}, {body['quality']}, {len(refs)} Stilvorlage(n))", flush=True)
        try:
            raw, meta = oai.generate_image(build_prompt(manifest, asset), refs=refs, key=key,
                                           budget=budget, label=asset["id"], **body)
        except oai.CostLimitReached as err:
            print(f"Abbruch: {err}")
            break
        out.write_bytes(raw)
        meta["backend"] = "openai"
        (raw_dir / f"{asset['id']}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        print(f"  {meta['usd']:.3f} USD{' (geschätzt)' if meta['usd_is_estimate'] else ''}, "
              f"Lauf bisher {budget.spent:.3f} von {budget.limit:.2f} USD", flush=True)
        done += 1
    print(f"Kosten dieses Laufs: {budget.spent:.3f} USD")
    return done


def backend_manual(todo, manifest, raw_dir, args) -> int:
    print("Manuell: Prompts aus assets/PROMPTS.md in ChatGPT einfügen und die Bilder so speichern:")
    for asset, out in todo:
        print(f"  {out.relative_to(ROOT.parent)}")
    return 0


try:  # Anbindung an den selbst installierten Bildgenerator (image-server/README.md)
    import local_images  # noqa: E402
except ImportError:
    local_images = None


def backend_local(todo, manifest, raw_dir, args) -> int:
    if local_images is None:
        raise SystemExit("Lokaler Bildgenerator ist nicht eingebunden. Er muss selbst installiert werden "
                         "(eigene Grafikkarte nötig), siehe image-server/README.md. "
                         "Bis dahin: --backend openai oder manual.")
    return local_images.backend_local(todo, manifest, raw_dir, args)


BACKENDS = {"openai": backend_openai, "manual": backend_manual, "local": backend_local}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", choices=sorted(BACKENDS),
                    help="openai, local oder manual; Standard aus .env.local (SWISSUI_IMAGE_BACKEND), sonst openai")
    ap.add_argument("--set-backend", choices=sorted(BACKENDS), help="Wahl dauerhaft in .env.local speichern")
    ap.add_argument("--only", nargs="*", help="nur diese Asset-IDs")
    ap.add_argument("--kind", nargs="*", help="nur diese Arten (icon, rarity, frame, background)")
    ap.add_argument("--force", action="store_true", help="vorhandene Rohbilder neu erzeugen")
    ap.add_argument("--dry-run", action="store_true", help="nichts erzeugen, nur auflisten und Kosten schätzen")
    ap.add_argument("--model", help="Modell aus dem Manifest überschreiben")
    ap.add_argument("--quality", choices=["low", "medium", "high"], help="Qualität überschreiben")
    ap.add_argument("--refs", type=int, default=2, help="Anzahl Stilvorlagen pro Bild (0 = keine)")
    ap.add_argument("--max-usd", type=float, default=2.0, help="Kostenlimit pro Lauf in USD (Standard 2)")
    ap.add_argument("--postprocess", action="store_true", help="danach assets/tools/postprocess.py laufen lassen")
    ap.add_argument("--set-key", action="store_true", help="OpenAI-Schlüssel lokal in .env.local speichern")
    if local_images is not None and hasattr(local_images, "add_arguments"):
        local_images.add_arguments(ap)
    args = ap.parse_args()

    if args.set_backend:
        oai.write_setting("SWISSUI_IMAGE_BACKEND", args.set_backend)
        print(f"Bild-Backend: {args.set_backend} (gespeichert in .env.local)")
        return
    args.backend = args.backend or oai.read_setting("SWISSUI_IMAGE_BACKEND") or "openai"
    if args.backend not in BACKENDS:
        raise SystemExit(f"Unbekanntes Bild-Backend {args.backend!r} in .env.local, erlaubt: {', '.join(BACKENDS)}")

    if args.set_key:
        path = oai.save_key(getpass.getpass("OpenAI-Schlüssel (sk-..., Eingabe bleibt unsichtbar): "))
        print(f"Gespeichert in {path.name} (nur auf diesem Rechner, wird nicht eingecheckt).")
        return

    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    raw_dir = ROOT / "raw"
    raw_dir.mkdir(exist_ok=True)

    todo = []
    for asset in manifest["assets"]:
        if args.only and asset["id"] not in args.only:
            continue
        if args.kind and asset["kind"] not in args.kind:
            continue
        out = raw_dir / f"{asset['id']}.png"
        if out.exists() and not args.force:
            continue
        todo.append((asset, out))

    print(f"{len(todo)} Bild(er) zu erzeugen, Backend {args.backend}")
    if args.dry_run:
        total = 0.0
        for asset, _ in todo:
            body = request_body(manifest, asset, args)
            refs = style_refs(manifest, asset, raw_dir, args.refs)
            est = oai.estimate_usd(body["model"], body["quality"], body["size"], len(refs))
            total += est
            print(f"- {asset['id']}: {body['model']} {body['size']} {body['quality']}, "
                  f"{len(refs)} Stilvorlage(n), höchstens ~{est:.2f} USD")
        print(f"Geschätzt höchstens {total:.2f} USD, Limit {args.max_usd:.2f} USD"
              + (" (Lauf würde vorher stoppen)" if total > args.max_usd else ""))
        return

    done = BACKENDS[args.backend](todo, manifest, raw_dir, args)
    if args.postprocess and done:
        ids = [a["id"] for a, out in todo if out.exists()]
        subprocess.run([sys.executable, str(ROOT / "tools" / "postprocess.py"), "--only", *ids], check=True)
    print("fertig")


if __name__ == "__main__":
    main()
