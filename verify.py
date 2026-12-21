"""Smoke-test MCP discovery, documentation and document listing without modifying a design."""
import json
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent
requests = [
    {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                 "clientInfo": {"name": "local-check", "version": "1"}}},
    {"method": "notifications/initialized"},
    {"id": 2, "method": "tools/list", "params": {}},
]
for index, tool in enumerate(("rui_guide", "rui_documents", "rui_canvas_help"), 3):
    requests.append({"id": index, "method": "tools/call", "params": {"name": tool, "arguments": {}}})
payload = "".join(json.dumps({"jsonrpc": "2.0", **r}) + "\n" for r in requests)
proc = subprocess.run([sys.executable, "mcp_stdio.py"], input=payload, cwd=root, timeout=60,
                      stdout=subprocess.PIPE, text=True, encoding="utf-8", check=True)
messages = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
responses = {m["id"]: m["result"] for m in messages if "result" in m and "id" in m}
if set(responses) != set(range(1, 6)) or responses[1]["serverInfo"]["name"] != "swissui-studio":
    raise RuntimeError("Unexpected initialization or missing MCP response")
tools = {t["name"] for t in responses[2]["tools"]}
required = {"rui_canvas", "rui_inspect", "rui_new", "rui_render", "rui_validate", "rui_export"}
if required - tools:
    raise RuntimeError(f"Missing tools: {sorted(required - tools)}")
for i, word in ((3, "Agent workflow"), (4, "inventory-ui"), (5, "Canvas commands")):
    if responses[i].get("isError") or word not in json.dumps(responses[i]["content"]):
        raise RuntimeError(f"Unexpected response from {requests[i]['params']['name']}")
print(f"Verified stdio, {len(tools)} tools, English guides and local document discovery.")
