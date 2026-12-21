#!/usr/bin/env python3
"""SwissUI command line for agents and designers. Run from the repository root.
Use the virtual environment. Most commands return JSON and signal errors with a non-zero exit code.

  python ai/rui.py guide | docs | canvas_help | prompt
  python ai/rui.py new <name> [--template canvas|blank|<path>]
  python ai/rui.py read <file.json>
  python ai/rui.py inspect|canvas|measure|flow|history|fx|model_import|model_maps|animation|critic [<json>]
  python ai/rui.py vector|library|bildstudio|figma_import|fig_file [<json>]
  python ai/rui.py validate <file.json> [--policy [--into <project>]]
  python ai/rui.py patch <file.json> [<operations-json>]
  python ai/rui.py render <file.json> [--devices desktop,phone] [--theme id] [--play] [--zones] [--press id]
  python ai/rui.py lookup <class-or-enum> [--filter text]
  python ai/rui.py design show|gallery <file.json>
  python ai/rui.py design extract <file.json> [--design <path.design.json>] [--into <project>] [--out <new.json>]
  python ai/rui.py matrix <file.json> [--devices desktop,tablet,phone] [--themes a,b] [--locales normal,pseudo]
  python ai/rui.py diff <before.json> [<after.json>] [--devices desktop,phone] [--theme id]
  python ai/rui.py export <file.json> --format react-luau|instances [--out <folder>]
  python ai/rui.py export <file.json> --into <project> [--packages <Luau>] [--asset-map <json>] [--debug-ids] [--fail-on-contract-change] [--runtime embedded|package]
  python ai/rui.py project add <project> [--export-dir src/client/UI]
  python ai/rui.py project list | project remove <project>
  python ai/rui.py watch <project>
  python ai/rui.py binding <file.json> --into <project>
  python ai/rui.py remove <name> --into <project>
  python ai/rui.py live <file.json> --thread "<task>" [--focus id] [--note "..."]
  python ai/rui.py live --thread "<task>" --done
  python ai/rui.py assets status <file.json> [--into <project>]
  python ai/rui.py assets generate <file.json> [--yes] [--only a,b] [--backend openai|local|manual] [--max-usd 2]
  python ai/rui.py assets upload <file.json> --into <project>
  python ai/rui.py assets moderation --into <project>
  python ai/rui.py assets slice <image.png>
  python ai/rui.py studio status|import|push|measure|select|remove [<file.json>] [--target id]
  python ai/rui.py deploy [<json>]

For JSON arguments you can send a single object on standard input. See INSTALL_AI.md and ai/CANVAS.md.
Confirm authorization before paid generation, uploads, project writes or Studio changes."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rui_core as core  # noqa: E402

FLAGS = {"policy", "play", "zones", "done", "debug-ids", "fail-on-contract-change", "yes"}


def parse(argv):
    pos, opt = [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            k = a[2:]
            if k in FLAGS:
                opt[k] = True
            else:
                i += 1
                opt[k] = argv[i] if i < len(argv) else ""
        else:
            pos.append(a)
        i += 1
    return pos, opt


def prompt_pack():
    """Provide an example for a chat assistant without file access."""
    g = core.guide()["guide"]
    with open(os.path.join(core.TEMPLATES_DIR, "blank.json"), encoding="utf-8") as f:
        example = f.read()
    return "\n".join([
        "Build a Roblox UI for SwissUI. Reply with a single JSON code block containing",
        "one complete Roblox UI Document (schemaVersion 2). Write nothing outside the block.",
        "The user will save it as documents/<name>.json and check it in the local editor.",
        "If the user sends validation errors, return a corrected complete document.",
        "",
        g,
        "",
        "## Complete example to use as a starting point",
        "```json",
        example.strip(),
        "```",
    ])


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd, (pos, opt) = argv[0], parse(argv[1:])
    try:
        if cmd == "guide":
            print(core.guide()["guide"])
            return 0
        if cmd == "prompt":
            print(prompt_pack())
            return 0
        if cmd == "docs":
            r = core.documents()
        elif cmd == "read":
            r = core.read(pos[0])
        elif cmd == "new":
            r = core.new(pos[0], opt.get("template", "blank"), opt.get("path"))
            if r.get("ok"):
                import canvas_follow
                canvas_follow.handoff(r["path"], opt.get("thread") or "Studio", new=True)
        elif cmd == "write":
            src = pos[1] if len(pos) > 1 else "-"
            text = sys.stdin.read() if src == "-" else open(src, encoding="utf-8").read()
            r = core.write(pos[0], text)
        elif cmd == "validate":
            r = core.validate(pos[0], bool(opt.get("policy")), opt.get("into"))
        elif cmd == "critic":
            import rui_review
            args = json.loads(pos[0] if pos else sys.stdin.read())
            r,_ = rui_review.dispatch("rui_critic", args, args.get("thread","CLI"))
        elif cmd in ("canvas", "fx", "model_import", "model_maps", "animation", "inspect", "canvas_help", "history", "measure", "vector", "bildstudio", "figma_import", "fig_file", "library", "flow"):
            import rui_canvas
            args = {} if cmd=="canvas_help" else json.loads(pos[0] if pos else sys.stdin.read())
            r,_ = rui_canvas.dispatch("rui_"+cmd, args, args.get("thread","CLI"))
            if cmd == "canvas_help":
                print(r)
                return 0
        elif cmd == "patch":
            r = core.patch(pos[0], json.loads(pos[1] if len(pos) > 1 else sys.stdin.read()))
        elif cmd == "render":
            r = core.render(pos[0], opt.get("devices"), opt.get("theme"), opt.get("play", False),
                            opt.get("zones", False), opt.get("press"))
        elif cmd == "assets":
            import rui_assets
            sub = pos[0] if pos else "status"
            only = opt.get("only").split(",") if opt.get("only") else None
            if sub == "status":
                r = rui_assets.status(pos[1], opt.get("into"))
            elif sub == "generate":
                r = rui_assets.generate(pos[1], bool(opt.get("yes")), only, opt.get("backend"), opt.get("max-usd"))
            elif sub == "upload":
                if not opt.get("into"):
                    print("Missing --into <project> for the asset lock file", file=sys.stderr)
                    return 2
                r = rui_assets.upload(pos[1], opt["into"])
            elif sub == "moderation":
                r = rui_assets.refresh_moderation(opt.get("into") or pos[1])
            elif sub == "slice":
                r = {"sliceCenter": rui_assets.suggest_slice(core.resolve(pos[1]))}
            else:
                print(f"assets status|generate|upload|moderation|slice\n{__doc__}", file=sys.stderr)
                return 2
        elif cmd == "resolved":
            # Dokument mit eingebundener Design-Datei und eingesetzten Komponenten (fuer Web-App und Werkzeuge)
            p = os.path.realpath(pos[0])
            doc, errs = core._design().resolve(core._load_json(p), p)
            r = {"ok": not errs, "errors": errs, "document": doc}
        elif cmd == "design":
            import rui_design
            sub = pos[0] if pos else ""
            if sub == "show" and len(pos) > 1:
                r = rui_design.show(pos[1])
            elif sub == "gallery" and len(pos) > 1:
                r = rui_design.gallery(pos[1])
            elif sub == "extract" and len(pos) > 1:
                r = rui_design.extract(pos[1], opt.get("design"), opt.get("into"), opt.get("out"), opt.get("name"))
            else:
                print(f"design show|gallery|extract <file.json>\n{__doc__}", file=sys.stderr)
                return 2
        elif cmd == "matrix":
            import rui_visual
            r = rui_visual.matrix(pos[0], opt.get("devices"), opt.get("themes"), opt.get("locales"), opt.get("scenarios"))
        elif cmd == "diff":
            import rui_visual
            r = rui_visual.diff(pos[0], pos[1] if len(pos) > 1 else None, opt.get("devices"), opt.get("theme"))
        elif cmd == "lookup":
            r = core.lookup(pos[0], opt.get("filter"))
        elif cmd == "export":
            r = core.export(pos[0], opt.get("format", "react-luau"), opt.get("out"), into=opt.get("into"),
                            packages=opt.get("packages"), asset_map=opt.get("asset-map"),
                            debug_ids=True if opt.get("debug-ids") else None,
                            fail_on_contract_change=bool(opt.get("fail-on-contract-change")),
                            runtime=opt.get("runtime"))
        elif cmd == "deploy":
            import canvas_delivery
            r = canvas_delivery.deliver(json.loads(pos[0] if pos else sys.stdin.read()))
        elif cmd == "studio":
            r = core.studio(pos[0], pos[1] if len(pos) > 1 else None, opt.get("target"))
        elif cmd == "project":
            sub = pos[0] if pos else "list"
            if sub == "add":
                r = core.project_add(pos[1], opt.get("export-dir"))
            elif sub == "remove":
                r = core.project_remove(pos[1])
            elif sub == "list":
                r = core.project_list()
            else:
                print(f"project add|list|remove\n{__doc__}", file=sys.stderr)
                return 2
        elif cmd == "watch":
            core.watch(pos[0], float(opt.get("interval", 1.0)))
            return 0
        elif cmd == "binding":
            if not opt.get("into"):
                print("Missing --into <project>", file=sys.stderr)
                return 2
            r = core.binding(pos[0], opt["into"])
        elif cmd == "remove":
            if not opt.get("into"):
                print("Missing --into <project>", file=sys.stderr)
                return 2
            r = core.remove(pos[0], opt["into"])
        elif cmd == "live":
            r = core.live(opt.get("thread"), pos[0] if pos else None, opt.get("focus"), opt.get("note"), opt.get("done", False))
        else:
            print(f"Unknown command '{cmd}'.\n{__doc__}", file=sys.stderr)
            return 2
    except core.RuiError as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False, indent=1))
        return 1
    except IndexError:
        print(f"Missing argument.\n{__doc__}", file=sys.stderr)
        return 2
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 1 if isinstance(r, dict) and r.get("ok") is False else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
