import type { Candidate, Screen, Option } from "./linkScreens.ts";
import { bound, type Pixels } from "./pixels.ts";
import { symbolSimilarity } from "./symbols.ts";
import type { Box } from "./layout.ts";

const meanings = {
  settings: ["Zahnrad", "Einstellungen", /^(settings|options|preferences|einstellungen|optionen|konfiguration)$/],
  shop: ["Einkaufswagen", "Shop", /^(shop|store|market|marketplace|laden|markt|marktplatz|boutique)$/],
  inventory: ["Rucksack", "Inventar", /^(backpack|inventory|items|rucksack|inventar|gegenstande)$/],
  rewards: ["Geschenk oder Truhe", "Belohnungen", /^(rewards?|gifts?|prizes?|belohnungen?|geschenke?|daily login|login bonus)$/],
  codes: ["Twitter-Vogel", "Codes", /^(?:twitter |redeem |promo |gift |enter )?codes?(?: einlosen)?$/],
  friends: ["Personengruppe", "Freunde", /^(friends|freunde|social|party|people|players|spieler|invite friends|freunde einladen)$/],
  stats: ["Balkendiagramm", "Statistik", /^(statistik|statistiken|stats|statistics)$/],
  quests: ["Schriftrolle", "Aufgaben", /^(aufgaben|quests?|missions?|missionen|tasks?|challenges)$/],
  music: ["Musiknote", "Musik", /^(music|musik|radio|playlist|songs)$/],
  audio: ["Lautsprecher", "Ton", /^(audio|volume|lautstarke|sound|ton)$/],
  ranking: ["Pokal", "Rangliste", /^(leaderboards?|rankings?|rangliste|highscores|bestenliste)$/],
  pets: ["Pfote", "Haustiere", /^(pets?|haustiere|tiere|companions)$/],
  map: ["Karte", "Karte", /^(world map|map|karte|weltkarte|locations)$/],
  help: ["Fragezeichen", "Hilfe", /^(help|hilfe|tutorial|faq|anleitung|guide)$/],
  mail: ["Briefumschlag", "Post", /^(mail|mailbox|inbox|postfach|nachrichten|messages)$/],
  search: ["Lupe", "Suche", /^(search|suche|suchen)$/],
  home: ["Haus", "Startmenü", /^(home|lobby|startseite|hauptmenu|main menu)$/],
} as const;
export type Meaning = keyof typeof meanings;
export type Prediction = {kind:Meaning; score:number; margin:number; teeth?:boolean; shape?:boolean};
export type Destination = {kind:Meaning; evidence:string; housing?:boolean};
type Line = Box & {text:string};

export function motifName(prediction:Prediction) {
  return meanings[prediction.kind][0];
}

const clean=(s:string)=>s.toLowerCase().replace(/ß/g,"ss").normalize("NFD").replace(/\p{M}/gu,"")
  .replace(/[^\p{L}\p{N}]+/gu," ").trim();
export function category(text:string) {
  const label=clean(text).replace(/^o (?=players|people|settings|help)/,"").replace(/^(?:[a-z]{1,2} )?(?:(?:my|your|meine?|dein|deine|daily|tagliche|weekly|exclusive|premium|item|game|player|special) )+/,"")
    .replace(/ (?:menu|menue|window|panel|fenster)$/,"");
  return (Object.keys(meanings) as Meaning[]).find(key=>meanings[key][2].test(label));
}

// Ein beliebiges Wort in der Seitenleiste darf kein Ziel definieren.
// Zuerst die Überschrift nutzen, dann mehrere zusammengehörige Hinweise.
export function destination(heading:string|undefined, lines:Line[], height:number, width?:number):Destination|undefined {
  const kind=category(heading??"");
  const captions=lines.filter(b=>b.y<height*.43 && category(b.text)).sort((a,b)=>b.h-a.h);
  const words=clean(lines.map(l=>l.text).join(" "));
  const has=(test:RegExp)=>test.test(words);
  // Die aktive Registerkarte ist in älteren Roblox-Menüs nicht immer
  // grösser als ihre Nachbarn. Die Tastentabelle ist eindeutiger.
  if(has(/\b(character movement|camera movement|kamerasteuerung)\b/) && has(/\b(mouse|maus|keyboard|tastatur)\b/))
    return {kind:"help",evidence:"Tastenbelegung"};
  if(has(/\b(add friend|freund hinzufugen)\b/) && has(/\b(invite friends|people|players|spieler)\b/))
    return {kind:"friends",evidence:"Spielerliste"};
  if(kind && heading)return {kind,evidence:heading};
  const cues:Destination[]=[];
  // Auf vollständigen Screenshots bleiben Navigation und Währungen sichtbar.
  // Mehrere zusammengehörige Inhalte belegen das offene Fenster zuverlässiger.
  const cue=(kind:Meaning,evidence:string,...patterns:RegExp[])=>{
    if(patterns.every(has))cues.push({kind,evidence});
  };
  cue("mail","Posteingang",/\b(mail|mails|inbox|postfach)\b/,/\b(from|von|nachrichten|today|heute|unread)\b/);
  if(cues.length && has(/\b(mails|unread|from|ungelesen)\b/))return cues[0];
  cue("music","Wiedergabeliste",/\b(song list|songs|playlist|wiedergabeliste)\b/,/\b(volume|bass|lautstarke|distortion)\b/);
  cue("pets","Haustiere",/\b(pets|haustiere)\b/,/\b(owned|hatch|eggs|unequip|equip|ausrusten|eier)\b/);
  cue("inventory","Inventar mit Suche",/\b(all items|alle gegenstande|alle objekte)\b/,/\b(search|suche|suchen)\b/);
  cue("stats","Spielerstatistik",/\b(stats|statistik)\b/,/\b(speed|strength|health|starke|jumps|clicks|time played)\b/);
  cue("rewards","Geschenke",/\b(gifts|rewards|geschenke|belohnungen)\b/,/\b(claimed|claim all|abgeholt|alle abholen)\b/);
  cue("map","Karte und Navigation",/\b(navigation|navigate|directions)\b/,/\b(location|standort|destination|directions|route)\b/);
  cue("shop","Shop und Pässe",/\b(store|shop|buy|kaufen)\b/,/\b(gamepasses|game passes|bundles|exclusive|angebote)\b/);
  cue("help","Tastenbelegung",/\b(character movement|steuerung|move forward|movement)\b/,/\b(camera|mouse|maus|keyboard|tastatur)\b/);
  cue("music","Musik-ID",/\b\w?enter (?:roblox|song|audio|music)\b/,/\b\d{7,12}\b/);
  if(has(/\b(change house|select a house|choose a house|haus auswahlen)\b/))
    return {kind:"home",evidence:"Hausauswahl",housing:true};
  const toggles=words.match(/\b(on|off|ein|aus|toggle|oggle)\b/g)?.length??0;
  const settings=[/\b(graphics|grafik|quality|qualitat)\b/,/\b(audio|volume|sound|ton|music|musik)\b/,
    /\b(controls|steuerung|screen shake|sensitivity)\b/,/\b(gameplay|spieloptionen|invites)\b/].filter(has).length;
  const preferences=[/\b(vibrations?|vibrieren)\b/,/\b(low detail|reduced motion|effekte)\b/,
    /\b(mute|stumm|sounds|ambience)\b/,/\b(trade requests|handelsanfragen)\b/].filter(has).length;
  if(settings>=3 || settings>=1 && toggles>=2 || toggles>=3 || preferences>=3 && has(/\b(settings|einstellungen)\b/))
    return {kind:"settings",evidence:"Ton, Grafik oder Schalter"};
  if(has(/\b(?:enter|redeem|type|insert|find|fur|for|how to|wie) (?:your |a |den |promo )?codes?\b|\bcode einlosen\b/) &&
      has(/\b(?:codes|redeem|submit|twitter|einlosen|discord)\b/) ||
      has(/\bcodes\b/) && has(/\b(join our server|discord server|twitter)\b/))
    cues.push({kind:"codes",evidence:"Code-Eingabe"});
  if(has(/\b(day 1|tag 1)\b/) && has(/\b(day 2|tag 2)\b/) && has(/\b(claim|abholen|streak)\b/))
    cues.push({kind:"rewards",evidence:"Täglicher Bonus"});
  if(has(/\b(equip|ausrusten)\b/) && has(/\b(sort|sortieren|capacity|unequip|ablegen)\b/))
    cues.push({kind:"inventory",evidence:"Ausrüstung und Sortierung"});
  if(cues.length && cues.every(q=>q.kind===cues[0].kind))return cues[0];
  if(cues.length)return;
  const first=captions.find(l=>!width || Math.abs((l.x+l.w/2)/width-.5)<.3);
  if(first && first.h>=Math.max(...lines.map(t=>t.h))*.85 &&
      !captions.slice(1).some(l=>l.h>=first.h*.85 && category(l.text)!==category(first.text)))
    return {kind:category(first.text)!,evidence:first.text};
}

// CLIP liefert Ähnlichkeiten, keine Wahrscheinlichkeiten. Der Abstand zum
// zweitbesten Motiv entscheidet mit. Unklare Fälle bleiben Vorschläge.
export function semanticOption(b:Candidate,source:Screen,target:Screen,index:number):Option|undefined {
  const p=b.prediction,goal=target.destination;
  if(!goal || source.destination?.kind===goal.kind)return;
  const label=category(b.name);
  // In Spielen sind der direkte Shop und der Spielermarkt getrennte Ziele.
  const market=/^(market|marketplace|marktplatz|markt)$/;
  const differentMarket=goal.kind==="shop" && market.test(clean(b.name))!==market.test(clean(goal.evidence));
  if(label==="shop" && differentMarket)return;
  if(!b.icon && !b.manual && label===goal.kind && !goal.housing &&
    !(source.destination?.kind==="mail" && label==="rewards"))
    return {target:String(index),score:.98,semantic:true,reason:b.name+" → "+goal.evidence};
  if(!p || p.kind!==goal.kind)return;
  const [motif,name]=meanings[p.kind];
  // Im Inneren eines Shops sind Tier- und Geschenkabbildungen
  // meist Produkte. Ohne weitere Evidenz nur einen Vorschlag anbieten.
  const product=source.destination?.kind==="shop" && b.icon && Math.abs(b.icon.cx-.5)<.27 &&
    Math.abs(b.icon.cy-.5)<.28 && (p.kind==="pets" || p.kind==="rewards");
  const certain=!differentMarket && !product && (p.shape || p.teeth || p.score>=.3 && p.margin>=.005 || p.score>=.288 && p.margin>=.017 ||
    p.score>=.288 && p.margin>=.006 && b.manual && goal.evidence===target.title);
  return {target:String(index),score:certain?.93:.82,semantic:true,
    reason:motif+" → "+(goal.housing?goal.evidence:name+" · "+goal.evidence)};
}

// Beim Vogelsymbol können der Rahmen, ein Zeiger oder ein benachbarter
// Rand zur ersten Messung gehören. Die kompakte Silhouette zentriert das
// Klickziel. In einer schmalen Leiste an der Bildkante bleiben wir im Bild.
export function refineIcon(p:Pixels,b:Candidate):Box|undefined {
  if(b.prediction?.kind!=="codes" || !b.options[0]?.semantic || b.value==="skip")return;
  const {x,y,w,h}=b;
  for(const white of [true,false]){
    const xs:number[]=[],ys:number[]=[];
    for(let dy=0;dy<h;dy++)for(let dx=0;dx<w;dx++){
      const i=4*((y+dy)*p.width+x+dx);
      const r=p.data[i],g=p.data[i+1],blue=p.data[i+2];
      if(white ? Math.min(r,g,blue)>215 : blue>145 && blue-r>85 && g-r>50){
        xs.push(dx);ys.push(dy);
      }
    }
    if(xs.length<Math.max(18,w*h*.04) || xs.length>w*h*.69)continue;
    const range=(v:number[])=>{
      v.sort((a,b)=>a-b);
      const trim=Math.floor(v.length*.02);
      return [v[trim],v[v.length-1-trim]];
    };
    const [l,r]=range(xs),[t,d]=range(ys),size=Math.max(r-l+1,d-t+1);
    if(size>Math.min(r-l+1,d-t+1)*1.9 || size<Math.max(w,h)*.21)continue;
    const side=Math.max(Math.min(26,Math.max(w,h)),.63*Math.max(w,h),Math.min(size*1.85,Math.min(w,h)*1.82));
    return bound({x:x+(l+r+1-side)/2,y:y+(t+d+1-side)/2,w:side,h:side},p);
  }
}

function crop(image:Pixels,b:Box) {
  const scale=Math.min(1,192/Math.max(b.w,b.h));
  const w=Math.round(scale*b.w),h=Math.round(scale*b.h);
  let rgb="";
  for(let y=0;y<h;y++)for(let x=0;x<w;x++){
    const px=b.x+Math.floor((x+.5)*b.w/w),py=b.y+Math.floor((y+.5)*b.h/h);
    const i=(py*image.width+px)*4;
    rgb+=String.fromCharCode(image.data[i],image.data[i+1],image.data[i+2]);
  }
  return {w,h,rgb:btoa(rgb)};
}

type Entry = {button:Candidate; screen:Screen};
type Ambiguous = Entry & {kind:Meaning};
function proposals(s:Screen) {
  const priority=(b:Candidate)=>b.icon?.motif ? 120 : Math.min(110,Math.min(b.w,b.h))*(b.icon ? Math.min(1,b.icon.spread/40) : .68);
  return s.buttons.filter(b=>b.icon || b.manual && b.w<2*b.h)
    .sort((a,b)=>priority(b)-priority(a)).slice(0,48);
}

async function predict(entries:Entry[],signal:AbortSignal,ambiguous:Ambiguous[]) {
  const response=await fetch("/api/reference/symbols",{method:"POST",signal,
    headers:{"Content-Type":"application/json","X-RUI-Client":"reference"},
    body:JSON.stringify(entries.map(({screen,button})=>crop(screen.source,button)))});
  if(!response.ok)throw new Error("Symbolerkennung nicht verfügbar");
  const rows:unknown=await response.json();
  if(!Array.isArray(rows) || rows.length!==entries.length)throw new Error("Unvollständige Symbolanalyse");
  for(const [i,{button}] of entries.entries()){
    const p=rows[i] as Prediction | (Omit<Prediction,"kind"> & {kind:"other"});
    const motif=button.icon?.motif;
    if(!p || !Number.isFinite(p.score) || !Number.isFinite(p.margin))continue;
    if(motif && (p.kind===motif || p.kind==="other" || p.margin<.016)){
      // Reiner Formtreffer erhält keinen erfundenen CLIP-Wert.
      button.prediction={kind:motif,shape:true,score:p.kind===motif?p.score:0,margin:p.kind===motif?p.margin:0};
      continue;
    }
    if(p.kind==="other" || !Object.hasOwn(meanings,p.kind))continue;
    if(!(p.teeth && p.kind==="settings") && (p.score<.276 || p.margin<.0025)){
      if(p.score>=.29 && button.icon)ambiguous.push({...entries[i],kind:p.kind});
      continue;
    }
    button.prediction=p;
  }
}

export async function recognizeIcons(screens:Screen[],signal:AbortSignal) {
  let group:Entry[]=[],pixels=0;
  const ambiguous:Ambiguous[]=[];
  for(const screen of screens){
    signal.throwIfAborted();
    for(const button of proposals(screen)){
      if(group.length>=256 || pixels+button.w*button.h>1700000){
        await predict(group,signal,ambiguous);
        group=[];pixels=0;
      }
      group.push({button,screen});
      pixels+=button.w*button.h;
    }
  }
  if(group.length)await predict(group,signal,ambiguous);
  // Eine offene Karte kann den Hintergrund hinter demselben Symbol ändern.
  // Nur gleich platzierte, optisch bestätigte Erstplatzierte übernehmen.
  for(const {screen,button,kind} of ambiguous){
    const mark=button.icon!;
    for(const peer of screens){
      if(screen===peer)continue;
      const match=peer.buttons.find(b=>b.icon && b.prediction?.kind===kind &&
        b.prediction.score>=.3 && b.prediction.margin>=.008 &&
        Math.abs(mark.cx-b.icon.cx)<.015 && Math.abs(mark.cy-b.icon.cy)<.018 &&
        symbolSimilarity(mark,b.icon)>.82);
      if(match){button.prediction=match.prediction;break;}
    }
  }
}
