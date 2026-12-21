"""Launch the local MCP server in this checkout's virtual environment."""
import os
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent
python = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
if not python.is_file():
    sys.exit("Run python install.py in the SwissUI repository first.")
raise SystemExit(subprocess.call([str(python), "-X", "utf8", str(root / "ai" / "rui_mcp.py")], cwd=root))
