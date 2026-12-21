// Rendert ein Roblox-UI-Dokument im Browser in mehreren Szenarien: PNG + Layout-JSON
// Aufruf: [RUI_SET=inventory] node shoot-web.js [dokument.json] [ausgabeordner]
//   Standard: Dokument des Sets (scenarios.js) -> out/web bzw. out/web-<set>
// Braucht Chrome (CHROME_PATH) oder ein von Playwright installiertes Chromium.
const { chromium } = require("playwright-core");
const path = require("path"); const fs = require("fs"); const url = require("url");
const { SCENARIOS, SET } = require("./scenarios");
const SUFFIX = process.env.RUI_SET && process.env.RUI_SET !== "shop" ? "-" + process.env.RUI_SET : "";
const DOC = path.resolve(process.argv[2] || path.join(__dirname, SET.doc));
const OUT = path.resolve(process.argv[3] || path.join(__dirname, "out/web" + SUFFIX));
const RENDERER = path.resolve(__dirname, "../renderer/index.html");

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  // Dokument und Schriftmetriken fuer die Seite bereitstellen (generiert, nicht eingecheckt)
  require("./prepare")(DOC);
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined, headless: true });
  let lastLog = [];
  for (const s of SCENARIOS) {
    const page = await browser.newPage({ viewport: { width: s.w, height: s.h }, deviceScaleFactor: 1 });
    await page.goto(url.pathToFileURL(RENDERER).href + `?w=${s.w}&h=${s.h}` + (s.query || ""));
    await page.waitForFunction(() => window.__ready === true, null, { timeout: 20000 });
    await page.locator("#viewport").screenshot({ path: `${OUT}/${s.name}.png` });
    const data = await page.evaluate(() => window.__rui);
    fs.writeFileSync(`${OUT}/${s.name}.json`, JSON.stringify(data, null, 1));
    console.log(s.name, "queries:", data.activeQueries.join(",") || "-", "rounds:", data.rounds);
    lastLog = data.log;
    await page.close();
  }
  console.log(lastLog.join("\n"));
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
