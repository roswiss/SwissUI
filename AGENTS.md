# Agent instructions for SwissUI

## Start here

Read [INSTALL_AI.md](INSTALL_AI.md), [ai/GUIDE.md](ai/GUIDE.md) and [ai/CANVAS.md](ai/CANVAS.md). Use the checked-out editor, renderer and CLI or the local `swissui-studio` MCP server. No adjacent game project is assumed.

1. Determine whether the request is for a design, an export or a change to the editor itself. Identify the exact document, devices, language, states and expected output. Preserve unrelated edits.
2. Run `python install.py --check` on an existing installation. On a fresh checkout use the installer first. Verify `rui_guide` and `rui_documents`. Use the virtual environment for Python commands.
3. For a new design create a unique document with `rui_new` and template `canvas`. Use an existing document only by explicit selection. Leave bundled examples intact.
4. Call `rui_inspect` and record the page, parent IDs and current revision. Use a named `rui_live` thread. Read `rui_canvas_help`. Use native controls, editable text and stable IDs. Separate artwork from interactive elements. Avoid using a screenshot as a functional interface.
5. Submit `rui_canvas` operations with `dryRun: true`. Resolve errors before committing with the current revision and `dryRun: false`. Inspect again if a conflict occurs. Never discard a teammate's edits or retry a committed create blindly.
6. Validate with `rui_validate`. Use `rui_lookup` for Roblox properties. Render desktop and phone layouts with `rui_render` or `rui_measure`. Inspect the images, including safe areas, text fit, touch targets, contrast, clipping and scrolling. Test populated, empty and disabled states, close/reopen behavior and changes of selection. Use `rui_flow` for interactions.
7. Export locally with `rui_export` using the specified format. Confirm the destination and approval before writing into any external project or Studio session. Never enable synchronization, publish, purchase, upload or generate paid images merely to run a test. Keep credentials and private project data out of source control.
8. End the live thread with `done: true`. Report the document and export paths, visual checks, automated results and anything that still needs Studio testing.

## Changes to the tool

For authorized maintenance, keep the editor independent of game-specific services, account IDs and developer paths. Use English for labels, guides and agent messages. Do not change the license. Preserve command names, data formats and user data across changes.

Run `python install.py --check --build` and the relevant Python and Node tests in [INSTALL_AI.md](INSTALL_AI.md). Inspect the staged files for credentials, session state, generated output and private artwork. Only ship files intended for this repository.
