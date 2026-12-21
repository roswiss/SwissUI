const {test}=require('node:test');
const assert=require('node:assert/strict');
const path=require('node:path');
const {launch,loadPlaywright}=require('../ai/render.js');

test('Thin rounded borders keep their fractional vector centreline and respect alignment',async()=>{
  const browser=await launch(loadPlaywright().chromium);
  try{
    const page=await browser.newPage();
    await page.setContent('<style>.rui{position:absolute;box-sizing:border-box}</style><div id="stage"></div>');
    await page.addScriptTag({path:path.resolve(__dirname,'../renderer/renderer.js')});
    const cases=await page.evaluate(()=>{
      const host=document.getElementById('stage');
      const stroke={id:'line',className:'UIStroke',properties:{Thickness:1.25,Transparency:0.3}};
      const card={id:'card',className:'Frame',properties:{Size:{$type:"UDim2",value:[0,328,0,96]},Rotation:14},
        children:[{id:'corner',className:'UICorner',properties:{CornerRadius:{$type:"UDim",value:[0,18]}}},stroke]};
      const render=()=>{
        window.RobloxUIRenderer.render({root:{id:'root',className:'ScreenGui',children:[card]}},host,{width:600,height:200});
        const s=host.querySelector(".stroke");
        if(!s)return null;
        const rect=s.querySelector("svg rect");
        if(!rect)return s.querySelector("path")?.getAttribute("d")||s.firstElementChild.style.clipPath;
        return [s.style.mask,s.style.transform,...["x","rx","width","stroke-width"].map(k=>Number(rect.getAttribute(k)))];
      };
      const results=['Inner','Center','Outer'].map(value=>{
        stroke.properties.BorderStrokePosition={$type:'Enum',enum:'BorderStrokePosition',value};
        return render();
      });
      stroke.children=[{id:'gradient',className:'UIGradient'}];
      results.push(render());
      stroke.children=[];stroke.properties.BorderStrokePosition.value='Inner';
      stroke.properties.Thickness=56;
      results.push(render());
      stroke.properties.Thickness=0;
      results.push(render());
      return results;
    });
    assert.deepEqual(cases.slice(0,3),[0,.625,1.25].map(o=>['none','rotate(14deg)',.625,17.375+o,326.75+2*o,1.25]));
    assert.match(cases[3],/^path\(evenodd/);
    assert.doesNotMatch(cases[4],/NaN|Infinity/);
    assert.equal(cases[5],null);
  }finally{await browser.close();}
});
