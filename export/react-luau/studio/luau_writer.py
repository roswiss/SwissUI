"""Hilfen, um ModuleScript-Baeume als ausfuehrbare Luau-Skripte (Studio-Befehlsleiste / MCP execute_luau) zu schreiben."""

CHUNK_BYTES = 180_000

PUT_FN = """local function put(path: { string }, className: string, source: string?)
	local parent: Instance = root
	for i = 1, #path - 1 do
		local child = parent:FindFirstChild(path[i])
		if child == nil then
			error("Eltern-Instance fehlt: " .. table.concat(path, "/", 1, i))
		end
		parent = child
	end
	local name = path[#path]
	local inst = parent:FindFirstChild(name)
	if inst and inst.ClassName ~= className then
		inst:Destroy()
		inst = nil
	end
	if inst == nil then
		inst = Instance.new(className)
		inst.Name = name
		inst.Parent = parent
	end
	if source then
		(inst :: any).Source = source
	end
	count += 1
end
"""


def long_string(text):
    level = 0
    while ("]" + "=" * level + "]") in text or text.endswith("]" + "=" * level):
        level += 1
    eq = "=" * level
    # Erster Zeilenumbruch nach [==[ wird von Luau verworfen, deshalb immer einen voranstellen
    return f"[{eq}[\n{text}]{eq}]"


def lua_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def write_chunks(entries, root_expr, title, root_setup=""):
    """entries: Liste (path-tuple, className, source|None), Eltern vor Kindern.
    Gibt eine Liste von Skript-Texten zurueck, jedes unter CHUNK_BYTES (ausser einzelne Riesen-Module)."""
    chunks, cur, size = [], [], 0
    for path, cls, src in entries:
        body = "put({ " + ", ".join(lua_str(p) for p in path) + " }, " + lua_str(cls)
        body += (", " + long_string(src) + ")") if src is not None else ")"
        if cur and size + len(body) > CHUNK_BYTES:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(body)
        size += len(body)
    if cur:
        chunks.append(cur)
    out = []
    for i, ch in enumerate(chunks, 1):
        head = (f"-- {title}, Teil {i}/{len(chunks)}. Nur in einer Testplace ausfuehren (Befehlsleiste oder MCP execute_luau).\n"
                f"-- Teile in Reihenfolge ausfuehren. Erzeugt von swissui-studio.\n")
        text = head + root_setup + f"local root = {root_expr}\nlocal count = 0\n" + PUT_FN + "\n" + "\n".join(ch) + "\n"
        text += f'return string.format("{title} Teil {i}/{len(chunks)}: %d Instances", count)\n'
        out.append(text)
    return out
