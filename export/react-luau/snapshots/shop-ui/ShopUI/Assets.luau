-- ShopUI/Assets.luau: Asset-URIs.
-- Erzeugt von swissui-studio React-Luau-Export 0.2.0 (jsdotlua/react 17).
-- Quelle: Roblox UI Document "ShopUI", Roblox API 0.749.0.7491426. Hash des Dokuments: Manifest.luau.
-- Nicht von Hand aendern: das Dokument bearbeiten und neu exportieren.

-- Asset-ID -> URI. Ohne URI = noch nicht hochgeladen ('rui assets upload', dann neu exportieren).
-- Fehlende Bilder zeigen in Studio einen sichtbaren Platzhalter, im Spiel bleiben sie leer (Warnung W14).
local RunService = game:GetService("RunService")
local MISSING = if RunService:IsStudio() then "rbxasset://textures/ui/GuiImagePlaceholder.png" else ""

local Assets: { [string]: string } = {
	["icon-close"] = MISSING, -- assets/close.png
	["icon-coin"] = MISSING, -- assets/coin.png
	["spark"] = MISSING, -- assets/spark.png
}

return Assets
