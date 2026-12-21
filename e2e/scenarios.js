// Testszenarien je Dokument: gleiche Namen wie die Studio-Aufnahmen in fixtures/<lauf>/
// Auswahl per Umgebungsvariable RUI_SET (Standard: shop).
// Studio-Seite: Device Simulator Custom Devices RUI_<w>x<h> (Desktop), "iPhone 6 Plus" fuer Touch.
const SETS = {
  shop: {
    doc: "../schema/examples/shop-ui.json", fixtures: "fixtures/studio-react-pr3", roi: "shop-container",
    scenarios: [
      { name: "1920x1080", w: 1920, h: 1080 },
      { name: "1280x720", w: 1280, h: 720 },
      { name: "1024x768", w: 1024, h: 768 },
      { name: "844x390", w: 844, h: 390 },
      { name: "736x414-touch", w: 736, h: 414, query: "&input=Touch" },
      { name: "1280x720-light", w: 1280, h: 720, query: "&theme=theme-light" },
      { name: "1280x720-press", w: 1280, h: 720, query: "&press=buy-btn" }, // Studio nur Geometrie (Play-Modus)
    ],
  },
  inventory: {
    doc: "../schema/examples/inventory-ui.json", fixtures: "fixtures/studio-inventory", roi: "backdrop",
    scenarios: [
      { name: "1920x1080", w: 1920, h: 1080 },
      { name: "1280x720", w: 1280, h: 720 },
      { name: "1024x768", w: 1024, h: 768 },
      { name: "844x390", w: 844, h: 390 },
      { name: "736x414-touch", w: 736, h: 414, query: "&input=Touch" },
    ],
  },
};
const SET = SETS[process.env.RUI_SET || "shop"];
if (!SET) throw new Error(`RUI_SET unbekannt: ${process.env.RUI_SET} (${Object.keys(SETS).join(", ")})`);
exports.SETS = SETS;
exports.SET = SET;
exports.SCENARIOS = SET.scenarios;
