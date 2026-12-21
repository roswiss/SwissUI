# Install SwissUI for an AI assistant

## 1. Prepare a clean workspace

Use an authorized GitHub account with access to the private repository. Keep the checkout outside any game project. Use Python 3.11–3.12, Node.js 22.12+ and npm. Windows with Python 3.12 and Node.js 24 is the tested setup. On systems without a `python` command use `python3` or `py -3`.

```sh
git clone https://github.com/roswiss/SwissUI.git
cd SwissUI
python --version
node --version
npm --version
python install.py
python install.py --check --build
```

The installer creates `.venv`, installs [Python dependencies](requirements.txt), runs `npm ci` in `app` and `e2e`, then checks the packages and exercises the MCP server. Use a fresh directory because npm replaces dependency folders during installation. The optional build compiles the web app and writes `studio-plugin/build/AIRobloxUIStudio.rbxmx` locally. It does not install the plugin.

A successful check reports available tools, English guides and local document discovery. To repeat just the protocol check run `python verify.py`. No model key, Roblox login, game code, project registration or external MCP service is needed for these checks.

## 2. Connect the assistant

Choose **one** method. Run the local server over standard input and output. It starts when an MCP client connects. The launcher selects the Python interpreter from this checkout's virtual environment.

**Workspace settings.** If the client accepts repository settings, review the appropriate file in [the root](.mcp.json), [Cursor](.cursor/mcp.json), [Gemini CLI](.gemini/settings.json) or [VS Code](.vscode/mcp.json). Open the repository root as the workspace. Confirm that `python` resolves to a supported interpreter. Approve only this checkout's local server.

**Manual client configuration.** Replace both absolute paths below. Keep each argument separate. For an MCP client that uses a JSON server map, merge this entry into the existing map without replacing unrelated servers.

```json
{
  "mcpServers": {
    "swissui-studio": {
      "command": "/absolute/path/to/python3",
      "args": ["/absolute/path/to/SwissUI/mcp_stdio.py"]
    }
  }
}
```

For a client using Codex-style TOML, a Windows example is

```toml
[mcp_servers.swissui-studio]
command = "python"
args = ["D:/Tools/SwissUI/mcp_stdio.py"]
```

Reload the client after registering the server. Call `rui_guide`, `rui_documents` and `rui_canvas_help` with empty arguments. The list should include sample documents. If no tools appear, run `python install.py --check`, confirm the absolute interpreter and script paths, then inspect the client's error log. A stdio server waits for JSON-RPC messages when launched directly.

## 3. Preview the first design

```sh
npm --prefix app run dev
```

Open the exact loopback URL that Vite prints. Keep the process running while editing. Preview images require Chrome or Chromium. If discovery fails, set `CHROME_PATH` to an installed browser executable in the assistant's environment. The editor can request web fonts. Use local assets for reproducible designs.

Try this request with your assistant.

> Read AGENTS.md and the canvas guide. Create a new Welcome card with one button. Dry-run the operations, apply them with the current revision, validate and render desktop and phone layouts. Show both previews. Export the Instances version to the local output directory. Keep Studio and remote services disconnected.

### Without MCP

Activate the checkout's environment with `.venv\Scripts\Activate.ps1` on Windows or `. .venv/bin/activate` on macOS/Linux. If shell activation is unavailable, replace `python` with `.venv/Scripts/python.exe` or `.venv/bin/python` below.

```sh
python ai/rui.py guide
python ai/rui.py docs
python ai/rui.py new Welcome --template canvas
python ai/rui.py canvas_help
```

Use a unique name if Welcome already exists. Send `{"path":"documents/welcome.json"}` to `python ai/rui.py inspect` on standard input. Follow [the canvas example](ai/CANVAS.md) using the returned path. After applying the operations run

```sh
python ai/rui.py validate documents/welcome.json
python ai/rui.py render documents/welcome.json --devices desktop,phone
python ai/rui.py export documents/welcome.json --format instances
```

Review the returned paths. Open both previews. A successful render alone cannot confirm a usable touch layout.

## 4. Optional Studio bridge

1. With permission, run `python studio-plugin/build.py --install` on Windows or macOS. To build only, omit `--install`. For manual installation copy the generated RBXMX into Studio's local Plugins folder. Back up any conflicting plugin outside the folder first.
2. Save existing work before reloading plugins. Open a blank local test place in Edit mode and use **Plugins → UI Studio**. Set the URL to the running app's address. Allow only the intended local connection if prompted.
3. Verify the target with `python ai/rui.py studio status` from the virtual environment. Check the document, place and session. Use **Import** for the test document. Keep live synchronization off until the target has been verified. Writing changes back to a document is a separate operation.
4. Test in Studio across device sizes and interaction states. Close the preview or remove the test import and discard the temporary place. The build command never publishes anything.

## 5. Troubleshooting and maintenance

- When the editor and agent see different designs, check the checkout, URL, selected page, `RUI_WATCH`, `PYTHON` and `SWISSUI_PROJECTS`. Never point them to an unrelated project.
- If a revision changes, inspect the document again and reapply only the intended operations.
- The optional image service requires independent setup. Leave image, upload and remote access credentials unset for normal editing. Never paste secrets into prompts or commit them.
- Run `python -X utf8 -m pytest -q` in the virtual environment and `node --test app/tests/*.test.mjs` for development checks. Set `PYTHONUTF8=1` for subprocesses on Windows. StyLua and a Luau interpreter enable optional checks.
- For removal stop the editor, unregister the MCP entry and remove only the matching local plugin after inspection. Back up untracked designs, project data and artwork before removing a checkout.
