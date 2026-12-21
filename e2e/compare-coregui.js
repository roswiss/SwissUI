// Play-Vorschau mit CoreGui-Zonen gegen Studio-Messung im Play-Modus
// Aufruf: node compare-coregui.js [dokument.json] [studio-fixtures] [ausgabe]
// Eingaben: fixtures/studio-coregui/measure.txt + <geraet>.jpg ; Ausgaben: out/diff-coregui/<geraet>.png + report.json
const { chromium } = require("playwright-core");
const fs = require("fs"); const path = require("path"); const url = require("url");
const DOC = path.resolve(process.argv[2] || path.join(__dirname, "../schema/examples/shop-ui.json"));
const STUDIO = process.argv[3] || path.join(__dirname, "fixtures/studio-coregui");
const OUT = process.argv[4] || path.join(__dirname, "out/diff-coregui");
const TOL = 0.5;
// Browser-Viewport = physischer Bildschirm (wie die Studio-Aufnahme), notch = Rand je Seite
const DEVICES = [
  { key: "RUI_844x390", img: "desktop844", w: 844, h: 390, notch: 0, touch: false },
  { key: "iphone_6_Plus", img: null, w: 736, h: 414, notch: 0, touch: true },
  { key: "iphone_16_pro", img: "iphone16pro", w: 874, h: 402, notch: 62, touch: true },
  { key: "ipad_10th_generation", img: "ipad10", w: 1180, h: 820, notch: 0, touch: true },
];
// Studio-Zeilen -> Zonen-IDs des Renderers
const MAP = {
  "topbar|menu": "topbar-menu", "topbar|unibar": "topbar-unibar", "chat|appLayout": "chat-window",
  "touch|JumpButton(visible=true)": "touch-jump",
};

function parse() {
  const devs = {}; let cur = null, inShop = false;
  for (const line of fs.readFileSync(STUDIO + "/measure.txt", "utf8").split(/\r?\n/)) {
    if (!line.trim() || line.startsWith("# ")) continue;
    if (line.startsWith("#### ")) { cur = devs[line.slice(5).trim()] = { insets: {}, zones: {}, shop: {} }; inShop = false; continue; }
    if (line.startsWith("== shop")) { inShop = true; continue; }
    const p = line.split("|");
    if (inShop) { cur.shop[p[0]] = { x: +p[1], y: +p[2], w: +p[3], h: +p[4] }; continue; }
    const rect = (s) => { const [x, y, w, h] = s.split(",").map(Number); return { x, y, w, h }; };
    if (p[0] === "insets") cur.insets[p[1]] = rect(p[2]);
    else if (p[0] === "topbar" && p[1].startsWith("healthbar")) cur.zones["topbar-healthbar"] = rect(p[2]);
    else if (p[0] === "touch" && p[1].startsWith("DynamicThumbstickFrame")) {
      // sichtbarer Teil des Rahmens (er ragt 100 px links und unten ueber den Bildschirm)
      const r = rect(p[2]); cur.zones["touch-thumbstick"] = { x: 0, y: r.y, w: r.x + r.w, h: r.h - 100 };
    } else if (MAP[p[0] + "|" + p[1]]) cur.zones[MAP[p[0] + "|" + p[1]]] = rect(p[2]);
  }
  return devs;
}
const diff = (a, b) => ["x", "y", "w", "h"].map((k) => +(a[k] - b[k]).toFixed(2)).filter((v) => Math.abs(v) > TOL).length;

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  require("./prepare")(DOC);
  const studio = parse();
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined, headless: true });
  const report = {};
  for (const d of DEVICES) {
    const st = studio[d.key];
    const page = await browser.newPage({ viewport: { width: d.w, height: d.h }, deviceScaleFactor: 1 });
    const q = `?w=${d.w}&h=${d.h}&play=1&notch=${d.notch}` + (d.touch ? "&input=Touch" : "");
    const base = url.pathToFileURL(path.resolve(__dirname, "../renderer/index.html")).href;
    await page.goto(base + q + "&zones=1");
    await page.waitForFunction(() => window.__ready === true, null, { timeout: 20000 });
    const rui = await page.evaluate(() => window.__rui);
    const res = { insets: [], zones: [], shop: [], log: rui.log.filter((l) => l.includes("CoreGui-Zone")) };
    for (const [k, r] of Object.entries(st.insets)) if (diff(rui.screenInsets[k], r)) res.insets.push({ k, web: rui.screenInsets[k], studio: r });
    for (const [k, r] of Object.entries(st.zones)) {
      // Dokument schaltet die Touch-Steuerung ab (GuiService.TouchControlsEnabled = false, in Studio geprueft): Zone entfaellt
      if (rui.touchControls === false && k.startsWith("touch-")) { res.skipped = (res.skipped || []).concat(k); continue; }
      const z = rui.zones.find((z) => z.id === k); if (!z || diff(z, r)) res.zones.push({ k, web: z, studio: r }); }
    for (const [k, r] of Object.entries(st.shop)) { const e = rui.layout.find((e) => e.id === k); if (!e || diff(e, r)) res.shop.push({ k, web: e && { x: e.x, y: e.y, w: e.w, h: e.h }, studio: r }); }
    res.counts = { insets: Object.keys(st.insets).length, zones: Object.keys(st.zones).length, shop: Object.keys(st.shop).length };
    report[d.key] = res;
    console.log(`${d.key}: ScreenInsets ${res.insets.length}/${res.counts.insets} abweichend, Zonen ${res.zones.length}/${res.counts.zones - (res.skipped || []).length}, Shop ${res.shop.length}/${res.counts.shop}` + (res.skipped ? ` (Touch-Steuerung im Dokument aus: ${res.skipped.join(", ")} entfallen)` : ""));
    res.log.forEach((l) => console.log("   " + l));
    if (d.img) {
      const shot = await page.screenshot({ type: "png" });
      const stJpg = fs.readFileSync(`${STUDIO}/${d.img}.jpg`).toString("base64");
      const img = await page.evaluate(async ({ a, b, W, H }) => {
        const load = (src) => new Promise((r) => { const i = new Image(); i.onload = () => r(i); i.src = src; });
        const [x, y] = await Promise.all([load(a), load(b)]);
        const c = document.createElement("canvas"); c.width = W * 2 + 8; c.height = H; const g = c.getContext("2d");
        g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, H); g.drawImage(x, 0, 0); g.drawImage(y, W + 8, 0, W, H);
        g.font = "bold 14px sans-serif"; g.fillStyle = "#fff"; g.strokeStyle = "#000"; g.lineWidth = 3;
        for (const [t, px] of [["Browser (Play-Vorschau + Zonen)", 8], ["Studio Play-Modus", W + 16]]) { g.strokeText(t, px, H - 8); g.fillText(t, px, H - 8); }
        return c.toDataURL("image/png");
      }, { a: "data:image/png;base64," + shot.toString("base64"), b: "data:image/jpeg;base64," + stJpg, W: d.w, H: d.h });
      fs.writeFileSync(`${OUT}/${d.img}.png`, Buffer.from(img.split(",")[1], "base64"));
    }
    await page.close();
  }
  fs.writeFileSync(OUT + "/report.json", JSON.stringify(report, null, 1));
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
