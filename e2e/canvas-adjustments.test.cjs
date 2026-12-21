const { test, before, after } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { launch, loadPlaywright } = require("../ai/render.js");
let page, browser;
before(async () => {
  browser = await launch(loadPlaywright().chromium);
  page = await browser.newPage({viewport:{width:120,height:88}});
  await page.setContent('<style>body{margin:0}</style><div id="viewport"></div>');
  await page.addScriptTag({ path: path.resolve(__dirname, "../renderer/renderer.js") });
});
after(async () => { await browser?.close(); });
async function sample(adjustments, color="#4080C0") {
  await page.evaluate(({adjustments,color})=>{
    const rect={id:"box",className:"Frame",properties:{
      Size:{$type:"UDim2",value:[0,100,0,80]}, Position:{$type:"UDim2",value:[0,10,0,4]},
      BackgroundColor3:{$type:"Color3",value:color},BorderSizePixel:0}};
    const doc={root:{id:"screen",className:"ScreenGui",children:[rect]},
      extensions:{"swissui.canvas":{stacks:{box:{adjustments}}}}};
    window.RobloxUIRenderer.render(doc,document.getElementById("viewport"),{width:120,height:88});
  },{adjustments,color});
  await page.waitForFunction(()=>Array.from(document.querySelectorAll("feImage")).every(el=>el.getAttribute("href")));
  const png=await page.screenshot();
  return page.evaluate(async data=>{
    const img=new Image();
    img.src="data:image/png;base64,"+data;
    await img.decode();
    const ctx=document.createElement("canvas").getContext("2d");
    ctx.drawImage(img,0,0);
    return [25,60,95].map(x=>[...ctx.getImageData(x,44,1,1).data].slice(0,3));
  },png.toString("base64"));
}
const close=(a,b)=>assert.ok(a.every((v,i)=>Math.abs(v-b[i])<=2),a+" != "+b);
const base=[64,128,192], inverse=[191,127,63];
test("Aspect ratio constrains both axes before centring an anchored object",async()=>{
  for(const [width,height] of [[80,250],[340,125]]){
    const rect=await page.evaluate(({width,height})=>{
      const unit=v=>({$type:"UDim2",value:v});
      const node={id:"disc",className:"Frame",properties:{Size:unit([1,0,1,0]),
        AnchorPoint:{$type:"Vector2",value:[.5,.5]},Position:unit([.5,0,.5,0])},
        children:[{id:"ratio",className:"UIAspectRatioConstraint",properties:{AspectRatio:1}}]};
      return window.RobloxUIRenderer.render({root:{id:"screen",className:"ScreenGui",children:[node]}},
        document.getElementById("viewport"),{width,height}).layout[0];
    },{width,height});
    assert.equal(rect.w,Math.min(width,height));assert.equal(rect.h,rect.w);
    assert.equal(rect.x+rect.w/2,width/2);assert.equal(rect.y+rect.h/2,height/2);
  }
});
test("Auto Dark Mode leaves authored colours intact",async()=>{
  const cdp=await page.context().newCDPSession(page);
  try{
    const neutral=await sample([],"#83F6D2");
    await cdp.send("Emulation.setAutoDarkModeOverride",{enabled:true});
    assert.deepEqual(await sample([],"#83F6D2"),neutral);
    close(neutral[0],[131,246,210]);
  }finally{ await cdp.send("Emulation.setAutoDarkModeOverride",{enabled:false});await cdp.detach(); }
});
test("Colour operations respect order, opacity, visibility, channels and neutral values",async()=>{
  for (const [adjustments,expected] of [
    [[{type:"invert"}],inverse],[[{type:"invert",visible:false}],base],[[{type:"invert",opacity:.5}],[128,128,128]],
    [[{type:"brightness",amount:10},{type:"invert"}],[166,102,38]],
    [[{type:"invert"},{type:"brightness",amount:10}],[217,153,89]],
    [[{type:"contrast",amount:-100}],[128,128,128]], [[{type:"exposure",amount:-1}],[32,64,96]],
    [[{type:"curves",channel:"red",points:[[0,1],[1,0]]}],[191,128,192]],
    [[{type:"levels",gamma:2,channel:"blue"}],[64,128,221]], [[{type:"temperature",amount:100}],[128,128,128]],
    [[{type:"threshold",amount:124}],[0,0,0]], [[{type:"hue",amount:0},{type:"sharpen",amount:25},{type:"blur",amount:2}],base],
  ]) close((await sample(adjustments))[1],expected);
  const grey=(await sample([{type:"grayscale"}]))[1];
  assert.equal(grey[0],grey[2]); close(grey,(await sample([{type:"saturation",amount:-100}]))[1]);
});
for (const selection of [
  {type:"ellipse",bounds:[.25,.1,.5,.8]}, {type:"rectangle",bounds:[.25,.1,.5,.8]},
  {type:"lasso",points:[[.5,.1],[.75,.8],[.25,.8]]},
  {type:"brush",points:[[.45,.5],[.55,.5]],size:.3}, {type:"brush",points:[[.5,.5]],size:.3},
]) test("Isolated "+selection.type+" mask, inverse and feather",async()=>{
  const [left,middle,right]=await sample([{type:"invert",selection}]);
  close(left,base); close(right,base); close(middle,inverse);
  const inv=await sample([{type:"invert",selection:{...selection,invert:true,feather:1}}]);
  close(inv[0],inverse);close(inv[1],base);close(inv[2],inverse);
});
