"""Prepare the local SwissUI editor. Does not change Studio or any connected project."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True, env={**os.environ, "PYTHONUTF8": "1"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify an existing installation without installing dependencies.")
    parser.add_argument("--build", action="store_true", help="Compile the web app and build a local Studio plugin package.")
    args = parser.parse_args()
    npm, node = shutil.which("npm"), shutil.which("node")
    if sys.version_info < (3, 11) or not npm or not node:
        raise SystemExit("Install Python 3.11+ and Node.js 22.12+ with npm first.")
    run(node, "-e", "const [m,n]=process.versions.node.split('.').map(Number);if(m<22||(m===22&&n<12))throw Error('Use Node.js 22.12+');")
    if not args.check:
        if not PYTHON.is_file():
            if ENV.exists():
                raise SystemExit("A conflicting .venv directory exists. Inspect it before installing.")
            venv.create(ENV, with_pip=True)
        run(PYTHON, "-m", "pip", "install", "-r", "requirements.txt")
        for package in ("app", "e2e"):
            run(npm, "ci", "--prefix", package, "--no-audit", "--no-fund")
    if not PYTHON.is_file():
        raise SystemExit("Missing local virtual environment. Run python install.py first.")
    for package, module in (("app", "vite"), ("e2e", "playwright-core")):
        if not (ROOT / package / "node_modules" / module / "package.json").is_file():
            raise SystemExit(f"Missing {module}. Run python install.py first.")
    run(PYTHON, "-m", "pip", "check")
    run(PYTHON, "verify.py")
    if args.build:
        run(npm, "--prefix", "app", "run", "build")
        run(PYTHON, "studio-plugin/build.py")
    print("SwissUI is ready. Run npm --prefix app run dev to open the local editor.")


if __name__ == "__main__":
    main()
