// Render-Server fuer ref2ui: haelt eine Browserseite mit dem Renderer offen und rendert viele
// Dokumente schnell hintereinander (eine JSON-Zeile pro Auftrag auf stdin, Antwort auf stdout).
// Auftrag: {"doc": <pfad>, "w": 1920, "h": 1080, "out": <png>, "layout": <json|optional>}
// Braucht Chrome (CHROME_PATH) oder ein von Playwright installiertes Chromium.
const { chromium } = require(require.resolve("playwright-core", { paths: [require("path").join(__dirname, "../e2e")] }));
const path = require("path"); const fs = require("fs"); const url = require("url"); const readline = require("readline");

(async () => {
  // Seite mit leerem Dokument vorbereiten (Fonts + Metriken wie im E2E)
  // Startseite mit leerem Dokument (die eigentlichen Dokumente kommen per page.evaluate)
  const prep = require("../e2e/prepare");
  const empty = path.join(require("os").tmpdir(), "ref2ui-empty-doc.json");
  fs.writeFileSync(empty, JSON.stringify({ schemaVersion: 2, target: "roblox", meta: { name: "Empty" }, stylesheets: [], assets: [],
    root: { id: "empty", className: "ScreenGui", name: "Empty", properties: {}, children: [] } }));
  prep(empty);
  // Lokale Roblox-Schriften finden (nur Schnitte, die Studio als Datei mitliefert; Cloud-Schnitte fehlen)
  function robloxFonts() {
    const dirs = [];
    if (process.env.ROBLOX_FONTS_DIR) dirs.push(process.env.ROBLOX_FONTS_DIR);
    const vers = path.join(process.env.LOCALAPPDATA || "", "Roblox", "Versions");
    if (fs.existsSync(vers)) for (const v of fs.readdirSync(vers).sort()) dirs.push(path.join(vers, v, "content", "fonts"));
    const dir = dirs.find((d) => fs.existsSync(path.join(d, "families")));
    if (!dir) return { css: "", map: {}, faces: [] };
    let css = ""; const map = {}; const faces = [];
    for (const f of fs.readdirSync(path.join(dir, "families"))) {
      if (!f.endsWith(".json")) continue;
      let fam; try { fam = JSON.parse(fs.readFileSync(path.join(dir, "families", f), "utf8")); } catch (e) { continue; }
      const cssName = "RBX " + f.replace(".json", "");
      for (const face of fam.faces || []) {
        const m = /^rbxasset:\/\/fonts\/(.+)$/.exec(face.assetId || "");
        if (!m || face.style !== "normal") continue;
        const file = path.join(dir, m[1]);
        if (!fs.existsSync(file)) continue;
        css += `@font-face{font-family:'${cssName}';src:url('${url.pathToFileURL(file).href}');font-weight:${face.weight};font-style:normal;font-display:block}
`;
        map[`rbxasset://fonts/families/${f}|${face.weight}`] = cssName;
        faces.push([cssName, face.weight]);
      }
    }
    return { css, map, faces };
  }
  const RBX = robloxFonts();
  process.stderr.write(`[render] ${RBX.faces.length} lokale Roblox-Schriftschnitte
`);
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined, headless: true });
  const pages = {};
  async function pageFor(w, h) {
    const k = `${w}x${h}`;
    if (pages[k]) return pages[k];
    const page = await browser.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
    await page.goto(url.pathToFileURL(path.resolve(__dirname, "../renderer/index.html")).href + `?w=${w}&h=${h}`);
    await page.waitForFunction(() => window.__ready === true, null, { timeout: 30000 });
    // lokale Roblox-Schriften registrieren und laden
    if (RBX.css) {
      await page.addStyleTag({ content: RBX.css });
      await page.evaluate(async ({ map, faces }) => {
        window.RUI_LOCAL_FONTS = map;
        await Promise.all(faces.map(([f, wt]) => document.fonts.load(`${wt} 40px '${f}'`).catch(() => null)));
      }, { map: RBX.map, faces: RBX.faces });
    }
    // alle Vorschau-Schriften laden, damit das erste Rendering stimmt
    await page.evaluate(async () => {
      const fams = ["Fredoka", "Montserrat", "Luckiest Guy", "Bangers", "Nunito", "Oswald", "Ubuntu", "Titillium Web"];
      await Promise.all(fams.flatMap((f) => [400, 600, 700, 800, 900].map((wt) => document.fonts.load(`${wt} 40px '${f}'`).catch(() => null))));
    });
    pages[k] = page;
    return page;
  }
  const rl = readline.createInterface({ input: process.stdin });
  for await (const line of rl) {
    if (!line.trim()) continue;
    let job;
    try {
      job = JSON.parse(line);
      const page = await pageFor(job.w, job.h);
      const doc = JSON.parse(fs.readFileSync(job.doc, "utf8"));
      const res = await page.evaluate(async ({ doc, w, h }) => {
        const vp = document.getElementById("viewport");
        RobloxUIRenderer.render(doc, vp, { width: w, height: h, useFontMetrics: true, preferredInput: "KeyboardAndMouse" });
        // Bilder abwarten
        const imgs = [...vp.querySelectorAll("i")].map((el) => (el.style.backgroundImage || el.style.borderImageSource || "").match(/url\("(.*)"\)/)).filter(Boolean).map((m) => m[1]);
        await Promise.all([...new Set(imgs)].map((src) => new Promise((ok) => { const im = new Image(); im.onload = im.onerror = ok; im.src = src; })));
        await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
        return window.__rui ? { log: window.__rui.log } : {};
      }, { doc, w: job.w, h: job.h });
      await page.locator("#viewport").screenshot({ path: job.out });
      if (job.layout) {
        const data = await page.evaluate(() => window.__rui);
        fs.writeFileSync(job.layout, JSON.stringify(data, null, 1));
      }
      process.stdout.write(JSON.stringify({ ok: true, out: job.out, log: (res.log || []).slice(0, 20) }) + "\n");
    } catch (e) {
      process.stdout.write(JSON.stringify({ ok: false, error: String(e && e.stack || e) }) + "\n");
    }
  }
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
