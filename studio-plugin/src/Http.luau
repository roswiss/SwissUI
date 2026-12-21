--!strict
-- Verbindung zur lokalen Web-App (app/, Standard http://127.0.0.1:5178).
-- Studio fragt beim ersten Aufruf, ob das Plugin diese Adresse erreichen darf: erlauben.
local HttpService = game:GetService("HttpService")

local Http = {}
Http.session = HttpService:GenerateGUID(false)
Http.base = "http://127.0.0.1:5178"

local function url(path: string, query: { [string]: string }?): string
	local u = Http.base .. path
	if query then
		local parts = {}
		for k, v in query do table.insert(parts, k .. "=" .. HttpService:UrlEncode(v)) end
		table.sort(parts)
		u ..= "?" .. table.concat(parts, "&")
	end
	return u
end

-- Gibt (ok, Daten oder Fehlertext) zurueck, wirft nie
function Http.request(method: string, path: string, query: { [string]: string }?, body: any?): (boolean, any)
	local ok, res = pcall(function()
		return HttpService:RequestAsync({
			Url = url(path, query),
			Method = method,
			Headers = if body ~= nil then { ["Content-Type"] = "application/json", ["X-RUI-Client"] = "studio-plugin" } else nil,
			Body = if body ~= nil then HttpService:JSONEncode(body) else nil,
		})
	end)
	if not ok then return false, tostring(res) end
	local okJ, data = pcall(function() return HttpService:JSONDecode(res.Body) end)
	if not res.Success then
		local msg = if okJ and type(data) == "table" and data.error then data.error else res.StatusMessage
		return false, string.format("HTTP %d: %s", res.StatusCode, tostring(msg))
	end
	if not okJ then return false, "Response is not JSON" end
	return true, data
end

function Http.get(path: string, query: { [string]: string }?): (boolean, any)
	return Http.request("GET", path, query, nil)
end

function Http.post(path: string, query: { [string]: string }?, body: any): (boolean, any)
	return Http.request("POST", path, query, body)
end

return Http
