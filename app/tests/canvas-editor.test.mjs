import test from "node:test";
import assert from "node:assert/strict";
import {activeRules, axisSnap, existingPaint, moveOp, paintOp, resizeOp, simulate, tree, typed} from "../src/canvas/model.ts";
import {linkPoints,simplify,vectorOps} from "../src/canvas/paths.ts";

const node={id:"a",className:"Frame",properties:{
 Size:typed("UDim2",[.4,20,.2,10]), Position:typed("UDim2",[.5,-3,.25,4]),
 AnchorPoint:typed("Vector2",[.5,1]), BackgroundTransparency:.25
}};
const design={root:{id:"main",className:"ScreenGui",children:[node]}};
const gradient={type:"linear",angle:0,center:[.5,.5],scale:[1,1],
 stops:[{at:0,color:"#040508",opacity:.25},{at:1,color:"#FF9977",opacity:1}]};

test("Anker und relative Grössen bleiben beim Ziehen erhalten",()=>{
 const before={x:10,y:12,w:120,h:90};
 const op=resizeOp(node,before,{x:6,y:4,w:124,h:98});
 assert.deepEqual(op.size,[.4,24,.2,18]);
 assert.deepEqual(op.position,[.5,-5,.25,4]);
 assert.deepEqual(simulate(design,[op]).root.children[0].properties.Size.value,op.size);
});
test("Positionen aus Stilregeln behalten beim ersten Ziehen ihren lokalen Ursprung",()=>{
 const styled={...node,properties:{AnchorPoint:node.properties.AnchorPoint}};
 const b={x:190,y:70,w:100,h:50},parent={x:120,y:40,w:300,h:200};
 assert.deepEqual(moveOp(styled,-5,6,b,parent).position,[0,115,0,86]);
 const op=resizeOp(styled,b,{x:180,y:63,w:110,h:57},parent);
 assert.deepEqual(op.position,[0,115,0,80]);
 assert.deepEqual(op.size,[0,110,0,57]);
 assert.equal(moveOp(node,3,2,b,parent).op,"move");
});
test("Die aktive Handyregel hält Positions- und Grössenänderungen zusammen",()=>{
 const styled={...node,tags:["Hero"],properties:{}};
 const src={sheet:"ui",id:"mobile"};
 const b={x:8,y:15,w:60,h:80,scale:.5,sources:{Position:{...src,value:[.5,-4,0,30]},Size:{...src,value:[0,120,0,160]}}};
 const active={id:"mobile",selector:"ScreenGui@Narrow >> .Hero",properties:{Size:typed("UDim2",b.sources.Size.value),Visible:true}};
 const doc={root:{...design.root,children:[styled]},stylesheets:[{id:"ui",rules:[{...active,id:"base"},active]}]};
 const op=resizeOp(styled,b,{x:7,y:15,w:61,h:82},{scale:.5});
 const boxes=new Map([["a",b]]);
 const batch=activeRules(doc,boxes,[op]);
 assert.equal(batch.length,1);
 assert.equal(batch[0].value.id,"mobile");
 assert.deepEqual(batch[0].value.properties.Position.value,[.5,-6,0,30]);
 assert.deepEqual(batch[0].value.properties.Size.value,[0,122,0,164]);
 assert.equal(batch[0].value.properties.Visible,true);
 assert.equal(active.properties.Position,undefined);
 doc.root.children.push({...styled,id:"b"});
 assert.throws(()=>activeRules(doc,boxes,[op]),/geteilt/);
});
test("Verschieben mit negativem Koordinatenwert ändert die Quelle nicht",()=>{
 const next=simulate(design,[{op:"move",id:"a",dx:-4000,dy:15}]);
 assert.deepEqual(next.root.children[0].properties.Position.value,[.5,-4003,.25,19]);
 assert.equal(node.properties.Position.value[1],-3);
});
test("Hilfslinien rasten nur am nächsten Ziel innerhalb der Toleranz ein",()=>{
 assert.deepEqual(axisSnap(10,12,[7,15,26],4),{delta:-1,guide:15});
 assert.deepEqual(axisSnap(10,12,[40,50],4),{delta:0,guide:undefined});
});
test("Verlaufsvorschau erhält Deckkraft und ersetzt die alte Farbe nur lokal",()=>{
 const doc={...design,extensions:{"swissui.canvas":{paints:{a:gradient}}}};
 const next=simulate(doc,[paintOp(node,{...gradient,type:"angular"})]);
 assert.equal(existingPaint(next,next.root.children[0]).type,"angular");
 assert.equal(next.root.children[0].properties.BackgroundTransparency,.25);
 assert.equal(existingPaint(doc,node).type,"linear");
 const solid=simulate(next,[paintOp(node,"#113355")]);
 assert.equal(existingPaint(solid,solid.root.children[0]),null);
 assert.equal(solid.root.children[0].properties.BackgroundColor3.value,"#113355");
});
test("Sperren wirken auf alle Nachkommen",()=>{
 const doc={...design,extensions:{"swissui.canvas":{locked:{main:true}}}};
 assert.equal(tree(doc).get("a").blocked,true);
 assert.equal(tree(design).get("a").blocked,false);
});
test("Vektoren halten die Auflösungsgrenze ein und speichern die Punkte",()=>{
 const pts=[{x:-500,y:0},{x:600,y:720},{x:4000,y:0}];
 const [image,vector]=vectorOps("pen","main",pts,true);
 assert.equal(vector.id,image.id);
 assert.equal(vector.scene.width,2048);
 assert.equal(image.size[0],4508);
 assert.equal(image.position[0],-504);
 assert.equal(vector.scene.layers[0].d.endsWith(" Z"),true);
 assert.equal(linkPoints(pts),"M -500 0 L 600 720 L 4000 0");
});
test("Freihand behält Eckpunkte und reduziert gerade Segmente",()=>{
 const pts=Array.from({length:101},(_,x)=>({x,y:Math.abs(50-x)}));
 assert.deepEqual(simplify(pts,.01),[pts[0],pts[50],pts[100]]);
});
