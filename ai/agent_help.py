"""Short English instructions for MCP discovery. Argument names stay stable."""

HELP = {
    "animation": "Inspect or edit animation tracks for a canvas layer.",
    "model_maps": "Set or inspect texture maps by role on a model layer.",
    "model_import": "Import a local 3D model and optional textures into a canvas.",
    "fx": "List supported effects without a path, or preview an effect change on a layer.",
    "fig_file": "Read a local Figma file for import planning.",
    "flow": "Replay interaction steps and verify expected UI state.",
    "library": "Browse or insert reusable UI components.",
    "figma_import": "Convert a Figma node under the requested parent.",
    "canvas_help": "Read the canvas command guide and a minimal working example.",
    "inspect": "Read layer IDs, geometry and the current revision before editing.",
    "canvas": "Apply native UI operations. Preview with dryRun, then commit with revision.",
    "measure": "Render and measure layout on selected devices. Inspect the images as well.",
    "history": "Inspect or change document history. Confirm before discarding edits.",
    "vector": "Draw vector artwork from a scene definition.",
    "bildstudio": "Inspect and edit the artwork associated with a document.",
    "tasks": "Coordinate editing tasks and track leases on shared layers.",
    "lighting": "Plan lighting operations for the selected layer IDs.",
    "material": "Plan surface material operations for the selected layer IDs.",
    "reconstruct": "Analyze supplied reference images and propose a layout.",
    "fidelity": "Check reconstruction fidelity against the current reference.",
    "to_canvas": "Plan conversion of a reference scene into native canvas operations.",
    "deploy": "Check, export or import the current page. Confirm the target and revision before writing.",
    "evidence": "Inspect stored previews and verification evidence.",
    "critic": "Review a page and identify visual issues.",
    "design_audit": "Audit consistency, layout and design rules.",
    "pixel_diff": "Compare rendered output against supplied references.",
    "verify": "Compare candidate edits using the current document as the baseline.",
    "auto_fix": "Propose fixes for detected issues. Inspect changes before applying.",
    "sweep": "Check responsive layouts across a range of widths.",
    "explore": "Explore interactive states and flag inaccessible routes.",
    "guide": "Read the agent workflow before creating or editing UI.",
    "documents": "List local UI documents, examples and available templates.",
    "read": "Read a UI document as JSON.",
    "new": "Create a named document. Choose the canvas template for a new design.",
    "write": "Replace a document with validated JSON. Prefer canvas operations for small edits.",
    "patch": "Apply targeted operations to the document.",
    "validate": "Validate the document schema and report errors and warnings.",
    "render": "Render previews for desktop, phone or other supported profiles.",
    "assets": "Inspect asset status. Generation and uploads require separate authorization.",
    "design": "Inspect shared tokens, themes and components.",
    "matrix": "Render combinations of device, theme, locale and data scenario.",
    "diff": "Compare documents or compare a tracked document with its Git revision.",
    "lookup": "Look up a Roblox class or enum before using an unfamiliar property.",
    "export": "Export instances or React Luau. Use local output unless another destination is authorized.",
    "studio": "Inspect the Studio bridge or issue an authorized command to a specific test session.",
    "live": "Report progress to the local editor. Mark the thread done when finished.",
    "image": "Prepare a graphic from a prompt using the configured image workflow. Check costs first.",
}


def localize_tools(tools):
    for tool in tools:
        key = tool["name"].removeprefix("rui_")
        if key in HELP:
            tool["description"] = HELP[key]
        # Keep parameter types, examples, constraints, defaults and required fields intact.
        def visit(schema):
            if isinstance(schema, dict):
                if "description" in schema and isinstance(schema["description"], str):
                    schema.pop("description")
                for value in schema.values():
                    visit(value)
            elif isinstance(schema, list):
                for value in schema:
                    visit(value)
        visit(tool.get("inputSchema"))
