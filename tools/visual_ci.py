#!/usr/bin/env python3
"""Visueller Diff in der CI (Ausbaustufe 14).

  python tools/visual_ci.py --base <ordner mit dem Stand der Basis> [--allow-renderer-change]

1. Renderer-Pruefung: Aendert der PR den Renderer (renderer/, ai/render.js, e2e/calibration/), werden alle
   Beispiele mit dem alten und dem neuen Renderer gerendert und verglichen. Weicht ein Bild ab, endet das
   Skript mit Code 1, ausser der PR traegt das Label "visuelle-aenderung" (--allow-renderer-change).
   Beide Fassungen laufen im selben Browser, Referenzbilder haengen deshalb nicht an der Browser-Version.
2. Dokument-Diffs: Fuer jedes im PR geaenderte UI-Dokument eine Diff-Seite (alt | neu | Unterschiede).

Ergebnis: out/visual-ci/ (als Artefakt hochladen) und eine Zusammenfassung in $GITHUB_STEP_SUMMARY.
"""
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ai"))
import rui_core as core  # noqa: E402
import rui_visual as visual  # noqa: E402

OUT = os.path.join(ROOT, "out", "visual-ci")
RENDERER_PATHS = ("renderer/", "ai/render.js", "e2e/calibration/")
DEVICES = ["desktop", "phone"]


def changed_files(base):
    """Dateien, die sich zwischen Basis-Stand und diesem Stand unterscheiden (nur die fuer uns relevanten Ordner)."""
    out = set()
    for top in ("renderer", "ai", "e2e/calibration", "schema/examples", "documents"):
        for d in (ROOT, base):
            for dirpath, dirs, files in os.walk(os.path.join(d, top)):
                dirs[:] = [x for x in dirs if x not in ("node_modules", "__pycache__")]
                for f in files:
                    rel = os.path.relpath(os.path.join(dirpath, f), d).replace(os.sep, "/")
                    if rel not in out and _differs(base, rel):
                        out.add(rel)
    return sorted(out)


def _differs(base, rel):
    a, b = os.path.join(base, rel), os.path.join(ROOT, rel)
    if not (os.path.exists(a) and os.path.exists(b)):
        return True
    with open(a, "rb") as fa, open(b, "rb") as fb:
        return fa.read() != fb.read()


def render_with(base_dir, doc_path, out_dir, theme):
    """Rendert mit dem Renderer eines anderen Stands (Basis)."""
    tmp = os.path.join(base_dir, "out", "tmp")
    os.makedirs(tmp, exist_ok=True)
    target = os.path.join(tmp, os.path.basename(doc_path))
    shutil.copy(doc_path, target)
    code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import rui_core as c; "
            "print(json.dumps(c.render(sys.argv[2], sys.argv[3].split(','), sys.argv[4] or None, out_dir=sys.argv[5])))")
    r = subprocess.run([sys.executable, "-c", code, os.path.join(base_dir, "ai"), target, ",".join(DEVICES), theme or "", out_dir],
                       capture_output=True, text=True, encoding="utf-8", cwd=base_dir)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-1500:])
    return json.loads(r.stdout)["images"]


def main(argv):
    base = None
    allow = "--allow-renderer-change" in argv
    if "--base" in argv:
        base = os.path.realpath(argv[argv.index("--base") + 1])
    if not base or not os.path.isdir(base):
        print(__doc__)
        return 2
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT)
    changed = changed_files(base)
    summary = ["## Vorschau-Diff", ""]
    failed = False

    renderer_changed = [f for f in changed if f.startswith(RENDERER_PATHS)]
    if renderer_changed:
        summary.append(f"Renderer geaendert ({', '.join(renderer_changed[:6])}). Beispiele mit altem und neuem Renderer:")
        summary.append("")
        for ex in sorted(os.listdir(os.path.join(ROOT, "schema", "examples"))):
            if not ex.endswith(".json"):
                continue
            p = os.path.join(ROOT, "schema", "examples", ex)
            doc = core._load_json(p)
            for th in visual._themes(doc):
                name = ex[:-5] + (f"-{th}" if th else "")
                old = render_with(base, p, os.path.join(base, "out", "visual-ci-alt", name), th)
                new = core.render(p, DEVICES, th, out_dir=os.path.join(OUT, "renderer", name, "neu"))["images"]
                for a, b in zip(old, new):
                    pa = a["out"] if os.path.isabs(a["out"]) else os.path.join(base, a["out"])
                    pb = b["out"] if os.path.isabs(b["out"]) else os.path.join(ROOT, b["out"])
                    r = visual.pixel_diff(pa, pb, os.path.join(OUT, "renderer", name, f"diff-{a['device']}.png"), threshold=2)
                    mark = "gleich" if not r["changedPixels"] else f"**{r['ratio'] * 100:.2f} % anders**"
                    summary.append(f"- {name} {a['device']}: {mark}")
                    if r["changedPixels"]:
                        failed = True
        if failed:
            summary += ["", "Der Renderer aendert Beispielbilder." + (" Erlaubt durch Label `visuelle-aenderung`." if allow else
                        " Ist das gewollt, Label `visuelle-aenderung` setzen.")]
    else:
        summary.append("Renderer unveraendert.")

    docs = [f for f in changed if f.endswith(".json") and f.startswith(("schema/examples/", "documents/"))]
    summary += ["", "### Geaenderte Dokumente", ""] if docs else []
    for rel in docs:
        new_p = os.path.join(ROOT, rel)
        old_p = os.path.join(base, rel)
        if not os.path.exists(new_p):
            summary.append(f"- {rel}: entfernt")
            continue
        if not os.path.exists(old_p):
            summary.append(f"- {rel}: neu")
            continue
        tmp = os.path.join(ROOT, "out", "tmp", "base-" + os.path.basename(rel))
        os.makedirs(os.path.dirname(tmp), exist_ok=True)
        shutil.copy(old_p, tmp)
        try:
            r = visual.diff(tmp, new_p, DEVICES, out_dir=os.path.join(OUT, "docs", os.path.basename(rel)[:-5]))
        except Exception as e:  # ein ungueltiges Dokument soll die anderen Diffs nicht verhindern
            summary.append(f"- {rel}: Diff nicht moeglich ({str(e)[:200]})")
            continue
        px = ", ".join(f"{i['device']} {i['ratio'] * 100:.2f} %" for i in r["images"])
        summary.append(f"- {rel}: {len(r['changes'])} Aenderung(en), Pixel: {px}")
        for c in r["changes"][:15]:
            summary.append(f"  - {c}")

    summary += ["", "Bilder: Artefakt `vorschau-diff`."]
    text = "\n".join(summary) + "\n"
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text)
    return 1 if failed and not allow else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
