// Verification-Prototyp: Geometrie-Diff + Pixel-Diff Browser vs. Studio
// Eingaben: <web>/<szenario>.json|png (Browser), <studio>/measure.txt + <szenario>.jpg (Studio)
// Ausgaben: <diff>/<szenario>.png (Browser | Studio | Heatmap), <diff>/report.json
const { chromium } = require("playwright-core");
const fs = require("fs"); const path = require("path");
// Aufruf: [RUI_SET=inventory] node compare.js [web-ordner] [studio-ordner] [diff-ordner]
//   Standard (Set shop): out/web, fixtures/studio-v2b, out/diff; andere Sets: out/web-<set>, Fixtures des Sets, out/diff-<set>
const { SCENARIOS, SET } = require("./scenarios");
const SUFFIX = process.env.RUI_SET && process.env.RUI_SET !== "shop" ? "-" + process.env.RUI_SET : "";
const WEB = process.argv[2] || path.join(__dirname, "out/web" + SUFFIX);
const STUDIO = process.argv[3] || path.join(__dirname, SET.fixtures);
const DIFF = process.argv[4] || path.join(__dirname, "out/diff" + SUFFIX);
const SIZES = SCENARIOS.map((s) => s.name);
const GEO_TOL = 0.5, TEXT_TOL = 1;

function parseStudio() {
  const out = {}; let cur = null;
  for (const line of fs.readFileSync(STUDIO + "/measure.txt", "utf8").split(/\r?\n/)) {
    if (line.startsWith("#") || !line.trim()) continue;
    if (line.startsWith("==")) { cur = line.split(" ")[1]; out[cur] = {}; continue; }
    const [id, x, y, w, h, bg, bgT, textSize, tbW, tbH, textColor, corner] = line.split("|");
    out[cur][id] = { id, x: +x, y: +y, w: +w, h: +h, bg, bgT: +bgT, textSize: textSize ? +textSize : undefined, tbW: tbW ? +tbW : undefined, tbH: tbH ? +tbH : undefined, textColor: textColor || undefined, corner: corner || undefined };
  }
  return out;
}

(async () => {
  fs.mkdirSync(DIFF, { recursive: true });
  const studio = parseStudio();
  const report = {};
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined, headless: true });
  const page = await browser.newPage();
  for (const size of SIZES) {
    const [W, H] = size.split("-")[0].split("x").map(Number);
    const web = JSON.parse(fs.readFileSync(`${WEB}/${size}.json`, "utf8"));
    const st = studio[size];
    const geo = [];
    for (const e of web.layout) {
      const s = st[e.id];
      if (!s && !fs.existsSync(`${STUDIO}/${size}.jpg`)) continue;
      if (!s) { geo.push({ id: e.id, issue: "fehlt in Studio" }); continue; }
      const d = { dx: e.x - s.x, dy: e.y - s.y, dw: e.w - s.w, dh: e.h - s.h };
      const bad = Object.entries(d).filter(([, v]) => Math.abs(v) > GEO_TOL);
      if (bad.length) geo.push({ id: e.id, kind: "geometrie", ...Object.fromEntries(bad.map(([k, v]) => [k, +v.toFixed(2)])) });
      if (e.bgT < 1 && s.bgT < 1 && e.bg !== s.bg) geo.push({ id: e.id, kind: "farbe", web: e.bg, studio: s.bg });
      if (s.textSize !== undefined && e.text) {
        if (e.textSize !== s.textSize) geo.push({ id: e.id, kind: "textSize", web: e.textSize, studio: s.textSize });
        if (Math.abs(e.tbW - s.tbW) > TEXT_TOL || Math.abs(e.tbH - s.tbH) > TEXT_TOL)
          geo.push({ id: e.id, kind: "textBounds", web: [e.tbW, e.tbH], studio: [s.tbW, s.tbH], faktor: +(s.tbW / e.tbW).toFixed(3) });
      }
    }
    if (!fs.existsSync(`${STUDIO}/${size}.jpg`)) {
      // nur Geometrie (z. B. Press im Play-Modus gemessen): nur die in Studio gemessenen Objekte
      const g2 = geo.filter((x) => st[x.id]);
      report[size] = { geometrie: g2, queries: web.activeQueries };
      console.log(`${size}: nur Geometrie, Abweichungen ${g2.length}`, JSON.stringify(g2));
      continue;
    }
    for (const id of Object.keys(st)) if (!web.layout.find((e) => e.id === id)) geo.push({ id, issue: "fehlt im Browser" });

    // Pixel-Diff nur innerhalb des ROI-Elements des Sets (ausserhalb zeigt Studio den 3D-Himmel)
    const roi = st[SET.roi];
    const webPng = "data:image/png;base64," + fs.readFileSync(`${WEB}/${size}.png`).toString("base64");
    const stJpg = "data:image/jpeg;base64," + fs.readFileSync(`${STUDIO}/${size}.jpg`).toString("base64");
    const textBoxes = web.layout.filter((e) => e.text).map((e) => [e.x, e.y, e.w, e.h]);
    const res = await page.evaluate(async ({ webPng, stJpg, W, H, roi, textBoxes }) => {
      const load = (src) => new Promise((r) => { const i = new Image(); i.onload = () => r(i); i.src = src; });
      const [a, b] = await Promise.all([load(webPng), load(stJpg)]);
      const ctx = (img) => { const c = document.createElement("canvas"); c.width = W; c.height = H; const x = c.getContext("2d"); x.drawImage(img, 0, 0, W, H); return x.getImageData(0, 0, W, H).data; };
      const A = ctx(a), B = ctx(b);
      const out = document.createElement("canvas"); out.width = W * 3; out.height = H;
      const o = out.getContext("2d"); o.drawImage(a, 0, 0, W, H); o.drawImage(b, W, 0, W, H);
      const heat = o.createImageData(W, H);
      const inText = (x, y) => textBoxes.some(([bx, by, bw, bh]) => x >= bx && x < bx + bw && y >= by && y < by + bh);
      let n = 0, bad = 0, nText = 0, badText = 0;
      const x0 = Math.floor(roi.x), y0 = Math.floor(roi.y), x1 = Math.ceil(roi.x + roi.w), y1 = Math.ceil(roi.y + roi.h);
      for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
        const i = (y * W + x) * 4;
        const inside = x >= x0 && x < x1 && y >= y0 && y < y1;
        const d = Math.sqrt((A[i] - B[i]) ** 2 + (A[i + 1] - B[i + 1]) ** 2 + (A[i + 2] - B[i + 2]) ** 2);
        const g = (A[i] + A[i + 1] + A[i + 2]) / 3 * 0.25;
        let r = g, gg = g, bb = g;
        if (inside) {
          const t = inText(x, y); const isBad = d > 30; // Toleranz fuer JPEG-Artefakte und Antialiasing
          if (t) { nText++; if (isBad) badText++; } else { n++; if (isBad) bad++; }
          if (isBad) { r = 255; gg = t ? 180 : 40; bb = 40; }
        }
        heat.data[i] = r; heat.data[i + 1] = gg; heat.data[i + 2] = bb; heat.data[i + 3] = 255;
      }
      o.putImageData(heat, W * 2, 0);
      o.strokeStyle = "#fff"; o.lineWidth = 2; o.strokeRect(W - 1, 0, 2, H); o.strokeRect(2 * W - 1, 0, 2, H);
      o.font = "bold 20px sans-serif"; o.fillStyle = "#fff";
      o.fillText("Browser", 12, 28); o.fillText("Studio (nativ)", W + 12, 28); o.fillText("Abweichung (rot: Flaeche, orange: Text)", 2 * W + 12, 28);
      return { png: out.toDataURL("image/png"), flaechePx: n, flaecheAbw: bad, textPx: nText, textAbw: badText };
    }, { webPng, stJpg, W, H, roi, textBoxes });
    fs.writeFileSync(`${DIFF}/${size}.png`, Buffer.from(res.png.split(",")[1], "base64"));
    report[size] = {
      queriesBrowser: web.activeQueries,
      geometrie: geo,
      pixel: { flaecheAbweichendProzent: +(100 * res.flaecheAbw / res.flaechePx).toFixed(2), textAbweichendProzent: +(100 * res.textAbw / Math.max(1, res.textPx)).toFixed(2) },
    };
    const g = geo.filter((x) => x.kind === "geometrie").length, t = geo.filter((x) => x.kind === "textBounds").length;
    console.log(`${size}: Geometrie-Abweichungen ${g}, TextBounds ${t}, Flaeche ${report[size].pixel.flaecheAbweichendProzent}%, Text ${report[size].pixel.textAbweichendProzent}%`);
  }
  fs.writeFileSync(DIFF + "/report.json", JSON.stringify(report, null, 1));
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
