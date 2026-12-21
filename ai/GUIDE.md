# Agent workflow for SwissUI

1. Read the request and identify the destination, supported devices and interaction states. Use `rui_documents` to find the right source. Leave the sample documents alone.
2. For a new page call `rui_new` with a unique name and template `canvas`. Open `rui_canvas_help` for a complete example. Call `rui_inspect` with the returned path. Use stable layer IDs and the current revision.
3. Set `rui_live` to a short thread name and report progress as you edit. Prefer native UI operations in `rui_canvas`. Use `dryRun` before writing and supply the returned revision for the commit. Use `rui_lookup` for uncertain class names, properties and enums.
4. Use local, authorized assets. Keep reference images separate from deliverables. Avoid embedding screenshots as interactive surfaces. Never request secrets in messages. Do not initiate paid generation, remote uploads or changes to a Studio place without the owner's authorization.
5. Run `rui_validate` and inspect warnings. Use `rui_measure` or `rui_render` on desktop and phone. Inspect both images. Test hit targets, safe areas, localization, empty and populated states, disabled actions, dismissal and repeated opening. Use `rui_flow` to exercise state changes. A passing schema alone does not establish visual correctness.
6. Save the editable document. For an authorized export, start with `rui_export` and format `instances` in local output. Test the exported result in an empty Studio place. Use React Luau only when the destination supports that runtime. The Studio bridge is optional.
7. Finish the thread with `rui_live` and `done: true`. Report changes, exact output paths, test results and limitations. Never claim a deployment from a local build.

Without MCP use the same commands through `ai/rui.py`. See [installation](../INSTALL_AI.md) and [canvas commands](CANVAS.md).
