// node --test e2e/list-layout.test.cjs — echte Browser-Messwerte ohne Screenshots.
const { test, before, after } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { launch, loadPlaywright } = require("../ai/render.js");

let browser, page;
before(async () => {
  browser = await launch(loadPlaywright().chromium);
  page = await browser.newPage();
  await page.setContent('<div id="viewport"></div>');
  await page.addScriptTag({ path: path.resolve(__dirname, "../renderer/renderer.js") });
});
after(async () => { await browser?.close(); });

const dim = (w, h) => ({ $type: "UDim2", value: [0, w, 0, h] });
const node = (id, className, properties, children = []) => ({ id, name: id, className, properties, children });
async function measure(width, height, properties, edit = () => {}) {
  const list = node("list", "UIListLayout", {
    FillDirection: "Horizontal", SortOrder: "LayoutOrder", Padding: { $type: "UDim", value: [0, 12] }, ...properties,
  });
  for (const [name, value] of Object.entries(list.properties)) {
    if (typeof value === "string") list.properties[name] = { $type: "Enum", enum: name.endsWith("Flex") ? "UIFlexAlignment" : name, value };
  }
  const items = ["a", "b", "c"].map((id, i) => node(id, "Frame", { Size: dim(96, 48), LayoutOrder: i + 1 }));
  const container = node("box", "Frame", { Size: dim(width, height) }, [list, ...items]);
  edit(items, container);
  const doc = { root: node("root", "ScreenGui", {}, [container]) };
  return page.evaluate((doc) => {
    const { layout } = window.RobloxUIRenderer.render(doc, document.querySelector("#viewport"), { width: 640, height: 480 });
    return Object.fromEntries(layout.map(({ id, x, y, w, h }) => [id, [x, y, w, h]]));
  }, doc);
}

test("Wraps nutzt die exakte Breite, ohne Wraps bleibt der bisherige Lauf erhalten", async () => {
  assert.deepEqual((await measure(312, 112, { Wraps: true })).c, [216, 0, 96, 48]);
  assert.deepEqual((await measure(311, 112, { Wraps: true })).c, [0, 60, 96, 48]);
  assert.deepEqual((await measure(311, 112, {})).c, [216, 0, 96, 48]);
  assert.deepEqual((await measure(80, 112, { Wraps: true })).a, [0, 0, 96, 48]);
});

test("Vertikale Spalten beachten LayoutOrder und unsichtbare Geschwister", async () => {
  const m = await measure(240, 100, { FillDirection: "Vertical", Wraps: true }, ([a, b, c]) => {
    b.properties.Visible = false;
    c.properties.LayoutOrder = 0;
  });
  assert.deepEqual(m.c, [0, 0, 96, 48]);
  assert.deepEqual(m.a, [108, 0, 96, 48]);
});

for (const [mode, positions] of Object.entries({
  SpaceBetween: [0, 144, 288], SpaceAround: [12, 144, 276], SpaceEvenly: [18, 144, 270], Fill: [0, 132, 264],
})) {
  test(mode + " verteilt 72 freie Pixel mit 12 px Mindestabstand", async () => {
    const m = await measure(384, 96, { HorizontalFlex: mode });
    assert.deepEqual([m.a[0], m.b[0], m.c[0]], positions);
    assert.equal(m.a[2], mode === "Fill" ? 120 : 96);
  });
}

test("Jede Zeile verteilt separat, auch bei einem einzelnen Element", async () => {
  const m = await measure(240, 144, { Wraps: true, HorizontalFlex: "SpaceBetween", VerticalFlex: "SpaceBetween", ItemLineAlignment: "End" },
    ([a]) => { a.properties.Size = dim(96, 24); });
  assert.deepEqual(m.a, [0, 24, 96, 24]);
  assert.deepEqual(m.b, [144, 0, 96, 48]);
  assert.deepEqual(m.c, [0, 96, 96, 48]);
});

test("Fill respektiert MaxSize und verteilt den Rest weiter", async () => {
  const m = await measure(384, 96, { HorizontalFlex: "Fill", VerticalFlex: "Fill" },
    ([a]) => a.children.push(node("max", "UISizeConstraint", { MaxSize: { $type: "Vector2", value: [100, 100] } })));
  assert.deepEqual(m.a, [0, 0, 100, 96]);
  assert.deepEqual(m.b, [112, 0, 130, 96]);
  assert.deepEqual(m.c, [254, 0, 130, 96]);
});

test("UIPadding begrenzt die Zeile und AutomaticSize misst beide Zeilen", async () => {
  const m = await measure(321, 0, { Wraps: true }, (items, box) => {
    box.properties.AutomaticSize = { $type: "Enum", enum: "AutomaticSize", value: "Y" };
    box.children.push(node("pad", "UIPadding", { PaddingLeft: { $type: "UDim", value: [0, 10] } }));
  });
  assert.deepEqual(m.box, [0, 0, 321, 108]);
  assert.deepEqual(m.c, [10, 60, 96, 48]);
});
