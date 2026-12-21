# Canvas commands

Create a canvas with `rui_new` using `{"name":"Welcome","template":"canvas"}`. Read the returned path and use `rui_inspect` to verify its current page, root and revision. This example assumes an empty canvas with root ID `main-gui`. Change the path for any other document.

```json
{
  "path": "documents/welcome.json",
  "dryRun": true,
  "ops": [
    {"op":"create","id":"card","parent":"main-gui","type":"frame","size":[0.9,0,0,180],"maxSize":[184,180],"position":[0.5,0,0.5,0],"anchor":[0.5,0.5],"fill":"#14253A","radius":20,"layout":{"mode":"column","padding":20,"gap":12}},
    {"op":"create","id":"title","parent":"card","type":"text","size":[1,0,0,56],"text":"Welcome","ink":"#F6F9FF","fontSize":24,"weight":"Bold","layoutOrder":1},
    {"op":"create","id":"open","parent":"card","type":"button","size":[1,0,0,52],"text":"Explore","fontSize":17,"fill":"#75E6C3","ink":"#112233","radius":12,"layoutOrder":2}
  ]
}
```

Send the object to `rui_canvas`. In a terminal, pass it to `python ai/rui.py canvas` on standard input. Check that the preview has no errors and `written` is false. To commit, add the **exact** returned `revision` and set `dryRun` to false. Do not repeat a committed create operation. Inspect again before making more edits.

Two-number positions and sizes use pixel offsets. Four-number arrays use Roblox UDim2 order, X scale, X offset, Y scale, Y offset. Anchor values are fractions of the layer itself. Use stable unique IDs. The example has a button but no action. To add interaction, attach an action and verify its behavior with `rui_flow`.

For an existing design, inspect layer properties and the selected page before issuing operations. Use `rui_library` for reusable elements, `rui_vector` for local artwork and `rui_lookup` for Roblox properties. Run `rui_validate` followed by `rui_measure` on desktop and phone. Check resolved positions, text wrapping and the actual rendered images. If the working revision changed, inspect the new state before retrying.
