// node --test e2e/canvas-paints.test.cjs — no screenshots or output files.
const { test, before, after } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { launch, loadPlaywright } = require("../ai/render.js");

let page, browser;
before(async () => {
  browser = await launch(loadPlaywright().chromium);
  page = await browser.newPage();
  await page.setContent('<div id="viewport"></div>');
  await page.addScriptTag({ path: path.resolve(__dirname, "../renderer/renderer.js") });
});
after(async () => { await browser?.close(); });

const gradient = {
  angle: 0, scale: [1, 1], center: [.5, .5],
  stops: [{ at: 0, color: "#ff0000" }, { at: 1, color: "#0000ff", opacity: .5 }],
};
const css = (g) => page.evaluate((paint) => window.RobloxUIRenderer.paintCss(paint, 200, 100), g);

test("Linear axis, stop order, hard edges, legacy colors and placement", async () => {
  assert.match(await css(gradient), /^linear-gradient\(90deg, rgba\(255,0,0,1\) 0%, rgba\(0,0,255,0.5\) 100%\)$/);
  assert.match(await css({ colors: ["#ffffff", "#000000"] }), /^linear-gradient\(180deg/);
  assert.match(await css({ ...gradient, center: [.3,.5], scale: [.5,1] }), / 5%, .* 55%\)$/);
  const hard = await css({ stops: [{ at: .5, color: "#aa0000" }, { at: .5, color: "#00aa00" }] });
  assert.match(hard, /170,0,0,1\) 50%, rgba\(0,170,0,1\) 50%/);
});

test("Inspector and rendered backgrounds agree for every shape and in-place updates", async () => {
  const result = await page.evaluate((paint) => {
    const api = window.RobloxUIRenderer;
    const node = { id: "box", className: "Frame", properties: { Size: { $type: "UDim2", value: [0,200,0,100] } },
      children: [{ id: "native", className: "UIGradient" }] };
    const doc = { root: { id: "root", className: "ScreenGui", children: [node] },
      extensions: { "swissui.canvas": { paints: { box: paint } } } };
    const host = document.querySelector("#viewport");
    const preview = document.createElement("div");
    const cases = [];
    for (const type of ["linear","radial","angular","diamond"]) {
      for (const angle of [0, 40]) {
        Object.assign(paint, { type, angle, center: [.3,.4], scale: [.8,.5] });
        api.render(doc, host, { width: 360, height: 240 });
        preview.style.backgroundImage = api.paintCss(paint, 200, 100);
        const bg = host.querySelector('[data-rui-id="box"]').style.backgroundImage;
        cases.push(!!bg && bg !== "none" && bg === preview.style.backgroundImage);
      }
    }
    return cases;
  }, gradient);
  assert.deepEqual(result, Array(8).fill(true));
});

// Browser decodes the actual vector paint entirely in memory. A sharp square
// corner at (149,74) is outside the diamond but still inside the ellipse.
async function pixels(g) {
  return page.evaluate(async (background) => {
    const image = new Image();
    image.src = background.slice(5, -2);
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = 200;
    canvas.height = 100;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(image, 0, 0, 200, 100);
    return [[100,50],[149,74],[150,50],[100,75]].map(([x,y]) => Array.from(ctx.getImageData(x,y,1,1).data));
  }, await css(g));
}
test("Diamond uses Manhattan distance and preserves opacity through the centre", async () => {
  const [center, corner, right, bottom] = await pixels({ ...gradient, type: "diamond" });
  assert.ok(center[0] > 240 && center[3] > 245, JSON.stringify(center));
  assert.ok(corner[2] > 240 && Math.abs(corner[3] - 128) < 8, JSON.stringify(corner));
  assert.ok(Math.abs(right[3] - bottom[3]) < 5 && Math.abs(right[3] - 191) < 5);
});
test("A quarter turn swaps elliptical radii in physical pixel coordinates", async () => {
  const [center, , right, bottom] = await pixels({ ...gradient, type: "radial", angle: 90 });
  assert.ok(center[0] > 240);
  assert.ok(right[2] > 245 && right[3] < 132, JSON.stringify(right));
  assert.ok(bottom[0] > 180 && bottom[3] > 215, JSON.stringify(bottom));
});
