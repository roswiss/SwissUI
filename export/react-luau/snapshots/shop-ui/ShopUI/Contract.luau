-- ShopUI/Contract.luau: Vertrag zwischen UI und Spiel: Variablen, Signale, Beta-Features.
-- Erzeugt von swissui-studio React-Luau-Export 0.2.0 (jsdotlua/react 17).
-- Quelle: Roblox UI Document "ShopUI", Roblox API 0.749.0.7491426. Hash des Dokuments: Manifest.luau.
-- Nicht von Hand aendern: das Dokument bearbeiten und neu exportieren.

-- contract-json: {"features":["particle-emitter-2d:studio-beta"],"hash":"4bc54ccfdd18098a6b2466082256fb319131612c4f20368bfee70be2c6856ad5","signals":{"PurchaseRequested":null},"variables":{"coins":{"required":false,"type":"number"},"items":{"itemShape":{"icon":"Content","id":"string","name":"string","price":"number"},"required":false,"type":"list"}}}
return {
	hash = "4bc54ccfdd18098a6b2466082256fb319131612c4f20368bfee70be2c6856ad5",
	variables = {
		coins = { type = "number", required = false },
		items = { type = "list", required = false, itemShape = { icon = "Content", id = "string", name = "string", price = "number" } },
	},
	signals = {
		PurchaseRequested = false, -- nicht deklariert (untypisiert)
	},
	features = { "particle-emitter-2d:studio-beta" },
}
