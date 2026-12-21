# SwissUI

Design editable Roblox interfaces in a local browser canvas or through an AI assistant. SwissUI stores designs as JSON, renders device previews, validates the layout and exports Roblox Instances or React Luau.

The editor, command line, MCP server, renderer and Studio plugin builder are included. Start in an empty folder with no game checkout, Studio installation, API key or Moon Animator. Studio is only needed to test inside Roblox or use the optional bridge.

## Start the editor

Use Python 3.11 or 3.12 and Node.js 22.12+ with npm. From the repository root run

```sh
python install.py
npm --prefix app run dev
```

Open the local URL printed by Vite, normally [127.0.0.1:5178](http://127.0.0.1:5178). Windows users can later launch with `start.cmd`. On macOS and Linux use `./start.sh` with Python 3. Stop the server with Ctrl+C.

See [INSTALL_AI.md](INSTALL_AI.md) for setup, MCP registration, smoke tests, the optional Studio plugin and troubleshooting. AI agents should read [AGENTS.md](AGENTS.md) first.

## Build a first screen

1. Create a new document in the editor or call `rui_new` with the `canvas` template.
2. Inspect the root ID and revision. Follow [the working canvas example](ai/CANVAS.md) to add a card, title and button. Preview changes before committing.
3. Validate the document. Compare phone and desktop renders. Test actions, long text and safe areas.
4. Export locally as `instances` or `react-luau`. Inspect the generated files before integrating them. Opening the editor does not publish a place.

## What's included

| Directory | Purpose |
| --- | --- |
| [app](app/) | Local Vite editor and preview server |
| [ai](ai/) | Command line, MCP server and [agent workflow](ai/GUIDE.md) |
| [schema/examples](schema/examples/) | Inventory and shop examples |
| [assets](assets/) | Generic frames, backgrounds and icons |
| [renderer](renderer/) and [export](export/) | Preview and Roblox code generation |
| [studio-plugin](studio-plugin/) | Optional Roblox Studio integration |
| [tests](tests/) and [e2e](e2e/) | Validation, renderer and integration checks |

Local designs in `documents/`, generated output, local session data and credentials are excluded from version control. Back up your designs separately. The project approval list is stored in the user's `swissui-standalone` configuration folder. Leave external project and watch settings unset for a self-contained workspace.

## Access

This repository is private and proprietary. The original [license](LICENSE) is preserved. Use an authorized copy and only assets you have permission to use. Image generation, external uploads and Studio synchronization are optional.
