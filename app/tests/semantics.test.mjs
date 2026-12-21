import test from "node:test";
import assert from "node:assert/strict";
import { destination, recognizeIcons } from "../src/reference/semantics.ts";
import { linkScreens, batchProject } from "../src/reference/linkScreens.ts";

function screen(name, heading=name) {
  return {title:name, aliases:[name], words:[], buttons:[], emblems:[],
    source:{width:300,height:250,data:new Uint8ClampedArray(300*250*4),name:"123.png",url:""},
    destination:destination(heading,[],250)};
}
function withIcon(kind, score=.321, margin=.04) {
  const page=screen("Hauptmenü");
  page.buttons.push({x:14,y:150,w:32,h:32,key:"i",name:"Symbol",value:"skip",options:[],
    icon:{spread:60,cx:.1,cy:.66},prediction:{kind,score,margin}});
  return page;
}

for (const [kind,title] of [["rewards","Daily Rewards"],["inventory","Inventar"],["shop","Exclusive Shop!"],
  ["settings","Einstellungen"],["codes","Redeem Codes"],["friends","Friends"],["quests","Aufgaben"],
  ["stats","Statistik"],["music","Musik"],["audio","Lautstärke"],["ranking","Rangliste"],
  ["pets","My Pets"],["map","World Map"],["help","Hilfe"],["mail","Postfach"],["search","Suche"]]) {
  test("Ziel ohne eigenes Symbol aus dem Titel erkennen – "+title,()=>{
    const batch=linkScreens([screen("Profil"),withIcon(kind),screen(title)]);
    const button=batch.screens[1].buttons[0];
    assert.equal(button.value,"2");
    assert.equal(button.options[0].semantic,true);
    assert.equal(batch.start,1);
    assert.equal(batchProject(batch).sheets[0].items[0].link,"menu-3");
  });
}

test("Zwei inhaltlich passende Ziele setzen keinen automatischen Link",()=>{
  const b=linkScreens([withIcon("rewards"),screen("Belohnungen"),screen("Gifts")]).screens[0].buttons[0];
  assert.equal(b.value,"skip");
  assert.equal(b.options.length,2);
});

test("Unsicheres Motiv, falsche Seite und leere Zielseite bleiben offen",()=>{
  const b=linkScreens([withIcon("shop",.28,.003),screen("Shop")]).screens[0].buttons[0];
  assert.equal(b.value,"skip");
  assert.equal(b.options.length,1);
  for(const other of [screen(""),screen("Inventar"),screen("Buy"),screen("Bestätigen")])
    assert.equal(linkScreens([withIcon("shop"),other]).screens[0].buttons[0].value,"skip");
});

test("Fensterinhalt liefert Hinweise, einzelne Aktionswörter reichen nicht",()=>{
  const body=(...texts)=>destination(undefined,texts.map((text,i)=>({text,y:128+i*28,h:20})),250);
  assert.equal(body("Day 1","Day 2","Claim").kind,"rewards");
  assert.equal(body("Equip","Sort").kind,"inventory");
  assert.equal(body("Music","Graphics","On","Off").kind,"settings");
  assert.equal(body("Enter code here","Redeem").kind,"codes");
  assert.equal(body("Claim"),undefined);
  assert.equal(body("Kaufen"),undefined);
});

test("Vollbilder unterscheiden das offene Fenster von der sichtbaren Navigation",()=>{
  const panel=(title,...words)=>destination(title,words.map((text,i)=>({x:55,y:70+i*23,w:150,h:18,text})),300,400);
  assert.equal(panel("People","Character Movement","Left Mouse Button","Backpack").kind,"help");
  assert.equal(panel("Settings","People","Invite friends","Add Friend").kind,"friends");
  assert.equal(panel("Update","Mail","Today","From","Rewards","Claim all").kind,"mail");
  assert.equal(panel("Titel","Song List","Volume","Bass Boost").kind,"music");
  assert.equal(panel("Titel","All Items","Search").kind,"inventory");
  assert.equal(panel("Titel","Change house").housing,true);
  assert.equal(panel("Titel","Pets","Owned","Gifts","Claimed"),undefined);
  assert.equal(panel("Titel","Song List"),undefined);
  assert.equal(panel("Sounds","SETTINGS","Vibrations","Low Detail","Ambience","CODES").kind,"settings");
  assert.equal(panel("Sounds","Vibrations","Low Detail","Ambience"),undefined);
});

test("Shop ist kein Spielermarkt und eine Tierabbildung im Shop bleibt ein Vorschlag",()=>{
  const page=screen("Ansicht");
  const caption={key:"text",name:"Shop",x:14,y:80,w:70,h:30,value:"skip",options:[]};
  page.buttons.push(caption);
  assert.notEqual(linkScreens([page,screen("Marktplatz")]).screens[0].buttons[0]?.value,"1");
  assert.equal(linkScreens([withIcon("shop"),screen("Marktplatz")]).screens[0].buttons[0].value,"skip");
  assert.equal(linkScreens([page,screen("Store")]).screens[0].buttons[0].value,"1");
  const store=screen("Shop");
  const icon=withIcon("pets").buttons[0];
  store.buttons.push({...icon,icon:{...icon.icon,cx:.48,cy:.56}});
  assert.equal(linkScreens([store,screen("Pets")]).screens[0].buttons[0].value,"skip");
});

test("Beschriftung und Symbol ergeben nur eine Klickfläche und genau einen Export",()=>{
  const source=withIcon("map");
  source.buttons.push({key:"caption",name:"Karte",x:12,y:184,w:36,h:22,value:"skip",options:[]});
  const batch=linkScreens([source,screen("World Map")]);
  const links=batch.screens[0].buttons.filter(b=>b.value==="1");
  assert.equal(links.length,1);
  assert.ok(links[0].y<=150 && links[0].y+links[0].h>=206);
  assert.equal(source.buttons[1].h,22);
  assert.equal(batchProject(batch).sheets[0].items.filter(b=>b.link==="menu-2").length,1);
});

test("Ein schwaches Symbol braucht Bildähnlichkeit und dieselbe Position auf der anderen Seite",async t=>{
  const detail=Float32Array.from({length:324},(_,i)=>i%7*20);
  const run=async dx=>{
    const pages=[withIcon("shop"),withIcon("shop")];
    for(const [i,s] of pages.entries()){
      delete s.buttons[0].prediction;
      Object.assign(s.buttons[0].icon,{color:[10,50,95],detail,smooth:detail,cx:.12+i*dx});
    }
    await recognizeIcons(pages,new AbortController().signal);
    return pages[0].buttons[0].prediction?.kind;
  };
  t.mock.method(globalThis,"fetch",async()=>Response.json([
    {kind:"shop",score:.3,margin:.0001},{kind:"shop",score:.33,margin:.015}
  ]));
  assert.equal(await run(0),"shop");
  assert.equal(await run(.15),undefined);
});

test("Ein Haus kann zur Hausauswahl führen, auch wenn die Lobby sichtbar bleibt",()=>{
  const start=screen("Spiel");
  start.buttons.push(...withIcon("home").buttons);
  const goal=screen("Haustyp");
  goal.destination=destination(undefined,[{text:"Choose a house",x:20,y:44,w:137,h:26}],250,300);
  const batch=linkScreens([start,goal]);
  assert.equal(batch.start,0);
  assert.equal(batch.screens[0].buttons[0].value,"1");
});

test("Die Erkennung sendet nur die Pixel der Taste an den lokalen Endpunkt",async t=>{
  const a=withIcon("home"), b=screen("Einstellungen");
  delete a.buttons[0].prediction;
  const signal=new AbortController().signal;
  t.mock.method(globalThis,"fetch",async(url,opts)=>{
    assert.equal(url,"/api/reference/symbols");
    assert.equal(opts.signal,signal);
    const items=JSON.parse(opts.body);
    assert.equal(items.length,1);
    assert.equal(atob(items[0].rgb).length,32*32*3);
    assert.deepEqual(Object.keys(items[0]),["w","h","rgb"]);
    return Response.json([{kind:"settings",score:.298,margin:-.001,teeth:true}]);
  });
  await recognizeIcons([a,b],signal);
  assert.equal(linkScreens([a,b]).screens[0].buttons[0].value,"1");
});
