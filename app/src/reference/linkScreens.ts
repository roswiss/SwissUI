import { backdrop, defaults, detect, limit } from "./detect.ts";
import { home, type Box } from "./layout.ts";
import type { Project } from "./menus.ts";
import { presets, slice, type Source } from "./model.ts";
import { bound } from "./pixels.ts";
import { iou, type Analysis } from "./scene.ts";
import { linkTabs } from "./tabLinks.ts";
import { category, destination, refineIcon, semanticOption, type Destination, type Prediction } from "./semantics.ts";
import { findSymbols, symbolSimilarity, type SymbolMark as Icon } from "./symbols.ts";

type Line = Box & {text:string};
export type Option = {target:string; score:number; reason:string; match?:Box; semantic?:boolean};
export type Candidate = Box & {name:string; key:string; options:Option[]; value:string; icon?:Icon; manual?:boolean; prediction?:Prediction};
export type Screen = {
  destination?:Destination;
  source:Source; title:string; aliases:string[]; words?:string[]; buttons:Candidate[]; emblems:Icon[]; warning?:string;
};
export type Batch = { screens:Screen[]; start:number };

const area=(b:Box)=>b.w*b.h;
const contains=(box:Box,b:Box)=>b.x+b.w/2>=box.x && b.x+b.w/2<=box.x+box.w &&
  b.y+b.h/2>=box.y && b.y+b.h/2<=box.y+box.h;
const fold=(s:string)=>s.toLowerCase().replace(/ß/g,"ss").normalize("NFD").replace(/\p{M}/gu,"")
  .replace(/[^\p{L}\p{N}]+/gu," ").trim().replace(/\s+/g," ");
const back=/^(?:zuruck|zurueck|back|go back|retour|previous|vorherige seite|schliessen|close|abbrechen|cancel)$/;
const main=/^(?:home|hauptmenu|hauptmenue|main menu|startseite|lobby|startmenu|startbildschirm)$/;
const verb=/\b(?:offnen|oeffnen|anzeigen|ansehen|open|show|view|go to|zum|zur|direkt zu|weiter zu)\b/;
const commands=/\b(?:kaufen|verkaufen|loschen|bestatigen|abmelden|bezahlen|freischalten|buy|sell|purchase|pay|delete|submit|logout|equip|claim|confirm|redeem)\b/;
const groups=[
  ["inventar","inventory","rucksack","backpack","bag"],
  ["shop","store","laden","market","markt"],
  ["einstellungen","settings","optionen","options"],
  ["profil","profile"],["freunde","friends"],["aufgaben","quests","missionen","missions"],
  ["belohnungen","rewards"],["erfolge","achievements"],["haustiere","pets"],
  ["ausrustung","equipment"],["sammlung","collection"],["statistik","stats","statistics"],
  ["hilfe","help"],["rangliste","leaderboard"],["startseite","home","hauptmenu","hauptmenue","main menu"],
];
function canonical(s:string) {
  const label=fold(s).replace(/^(?:direkt |weiter )?(?:zum |zur |zu |go to |open |show |view |back to |zuruck zum |zuruck zur )/,"")
    .replace(/ (?:offnen|oeffnen|ansehen|anzeigen|aufrufen|menu|menue)$/,"").trim();
  if (main.test(fold(s))) return "home";
  return groups.find(g=>g.includes(label))?.[0] ?? label;
}
function filename(source:Source) {
  const text=source.name.replace(/\.[^.]+$/,"").replace(/[_-]+/g," ").replace(/^\s*\d+\s+/,"")
    .replace(/^(?:screenshot|bildschirmfoto|screen|img|aufnahme|capture)\s*/i,"")
    .replace(/\s+\d+(?:x\d+)?$/i,"").trim();
  return /\p{L}{2}/u.test(text) && !/^(?:image|bild|unnamed|clipboard|mockup|codex clipboard|screenshot)\b/i.test(text) ? text.slice(0,64) : "";
}

function lines(data:Analysis) {
  const result:(Line & {line:number})[]=[];
  for (const b of [...data.words??[]].sort((a,b)=>a.line-b.line || a.x-b.x)) {
    if (b.h<6 || b.w<2 || !b.text.trim()) continue;
    // Eine Reihe kreisförmiger Symbole wird gelegentlich als einziges
    // extrem breites Wort erkannt und würde die ganze Leiste verdecken.
    if(b.w>5*b.h && /^[a-z0-9]?[0o]{3,}$/i.test(b.text))continue;
    const last=result.at(-1);
    if (last && b.line===last.line && b.x-last.x-last.w<Math.max(b.h,last.h)*1.4 &&
        Math.abs(last.y-b.y)<Math.max(b.h,last.h)*.8) {
      last.w=Math.max(last.w,b.x+b.w-last.x);
      const bottom=Math.max(last.y+last.h,b.y+b.h);
      last.y=Math.min(last.y,b.y); last.h=bottom-last.y;
      last.text+=" "+b.text;
    } else result.push({...b,text:b.text.trim()});
  }
  for (const r of data.regions??[]) if (r.text && !result.some(l=>contains(r,l)||contains(l,r)))
    result.push({...r,line:-1,text:r.text});
  return result.filter(b=>b.text.length<=100 && !/^(?:fullscreen|vollbild|esc|\d+:\d+)$/i.test(b.text));
}

export function scanScreen(p:Source,data:Analysis,index:number):Screen {
  const text=lines(data);
  const searchMarkers:Box[]=[];
  for(const line of text)if(/^Q (search|suche)\b/i.test(line.text)){
    const marker=data.words?.find(b=>b.line===line.line && b.x===line.x);
    if(marker && marker.w<marker.h*1.6)searchMarkers.push(marker);
  }
  const file=filename(p);
  const shapes:Box[]=[];
  const push=(b:Box)=>{
    if (b.w<18 || b.h<16 || area(b)>.45*p.width*p.height || shapes.some(a=>iou(a,b)>.8)) return;
    shapes.push(bound(b,p));
  };
  for (const b of data.regions??[]) if (["action","label","button","panel","image"].includes(b.kind)) push(b);
  for (const b of detect(p,{...defaults,mode:"edges"})) push(b);
  for (const b of detect(p,defaults,backdrop(p))) push(b);
  const {marks,closes}=findSymbols(p,shapes,text);
  const around=(l:Line)=>shapes.filter(b=>contains(b,l) && b.w>=l.w*.9 && b.h>=l.h*1.25 &&
    b.w<Math.max(l.w*3,l.h*6) && b.h<Math.max(l.h*6,p.height*.12) && b.w>=b.h*.85 && b.h<p.height*.32 &&
    Math.abs(l.y+l.h/2-b.y-b.h/2)<b.h*.32 && !text.some(t=>t!==l && contains(b,t) && Math.abs(l.y-t.y)>l.h))
    .sort((a,b)=>area(a)-area(b))[0];
  const titles=text.filter(l=>l.y<p.height*.46 && /\p{L}{2}/u.test(l.text) &&
    !back.test(fold(l.text)) && !verb.test(fold(l.text)) && !commands.test(fold(l.text)));
  const rank=(l:Line)=>l.h*(1.25-l.y/p.height)*(around(l)?.w ? .68 : 1)*
    (Math.abs((l.x+l.w/2)/p.width-.5)<.15 ? 1.14 : 1);
  const heading=titles.sort((a,b)=>rank(b)-rank(a))[0];
  const title=(heading?.text ?? file) || "Menü "+(index+1);
  const intent=destination(heading?.text,text,p.height,p.width);
  const captions=text.filter(t=>!intent?.housing && t.y<p.height*.42 && fold(t.text)===intent?.kind);
  const aliases=[...new Set([!intent || category(heading?.text??"")===intent.kind ? heading?.text : undefined,
    file,...captions.map(t=>t.text)].filter((s):s is string=>!!s))];
  const buttons:Candidate[]=[], emblems:Icon[]=[];
  function add(b:Box,name:string,confirmed:boolean,glyph?:Icon,manual=false) {
    const box=bound(b,p);
    if (buttons.some(a=>iou(a,box)>.55)) return;
    buttons.push({...box,name,key:index+"-"+buttons.length,options:[],value:confirmed?"action":"skip",icon:glyph,manual});
  }
  if(closes[0])add(closes[0],"Schliessen",true);
  for(const marker of searchMarkers)add(marker,"Suche",false);
  for (const l of text) {
    const arrow=/^(?:←|‹|❮|⟵|«)$/.test(l.text) && l.x<p.width*.25;
    const close=/^[xX×✕]$/.test(l.text) && l.x>p.width*.65;
    if(l.y<p.height*.3 && (arrow || (close && !closes.length))) {
      add(around(l) ?? {x:l.x-8,y:l.y-8,w:l.w+16,h:l.h+16},arrow?"Zurück":"Schliessen",true);
      continue;
    }
    if (!/\p{L}{2}/u.test(l.text))continue;
    if(l===heading && (!intent || !category(l.text) || category(l.text)===intent.kind))continue;
    if(heading && l!==heading && fold(l.text)===fold(heading.text) && iou(l,heading)>.12)continue;
    const box=around(l);
    const label=fold(l.text);
    if (!box && l.text.length>42) continue;
    const h=Math.max(8,Math.ceil(l.h*.62));
    add(box ?? {x:l.x-h,y:l.y-h,w:l.w+2*h,h:l.h+2*h},l.text,
      !!box || back.test(label) || verb.test(label) || main.test(canonical(label)));
  }
  for (const b of shapes) {
    if (!text.length && b.w>=b.h*1.5 && b.w<b.h*12 && b.h<p.height*.25) {
      add(b,"Taste "+(buttons.length+1),false,undefined,true);
      continue;
    }
  }
  for(const mark of marks) {
    const b=mark.box;
    if(mark.cy<.34 && mark.cy>.045) emblems.push(mark);
    if(!buttons.some(a=>a.icon && Math.hypot(a.x+a.w/2-b.x-b.w/2,a.y+a.h/2-b.y-b.h/2)<Math.min(a.w,a.h)*.35)
      && !text.some(l=>l.text.length>1 && contains(l,b) && l.w<b.w*2 && l.h>b.h*.45))
      add(b,"Symbol "+(buttons.length+1),false,mark);
  }
  const words=[...new Set((data.words??[]).map(w=>fold(w.text)).filter(t=>t.length>=3 && /\p{L}/u.test(t)))];
  return {source:p,title:title.slice(0,64),aliases,buttons,emblems,words,destination:intent,
    warning:data.warning ?? (!text.length ? "Kein Text erkannt. Titel und Klickflächen prüfen." : undefined)};
}

function matchLabel(from:string,to:string) {
  const a=canonical(from), b=canonical(to);
  if(a.length<2 || b.length<2 || !/\p{L}/u.test(a) || !/\p{L}/u.test(b)) return 0;
  if(a===b) return 1;
  const [short,long]=a.length<b.length?[a,b]:[b,a];
  if (short.length>=6 && long.length-short.length>=3 && !long.includes(" ") && (long.endsWith(short)||long.startsWith(short)) &&
      short.length/long.length>=.48) return .91;
  if(short.length>=3 && long.split(" ").includes(short)) return .72;
  if(short.length>=5 && Math.abs(a.length-b.length)<=1) {
    let first=0;
    while(first<short.length && a[first]===b[first]) first++;
    if(short.slice(first+(a.length===b.length?1:0))===long.slice(first+1)) return .78;
  }
  return 0;
}

function similarView(a:Screen,b:Screen) {
  // Bei fast gleichem Inhalt auf anderen Gerätebreiten entstehen sonst
  // Querlinks zwischen denselben Filtern, Währungen und Karten.
  const words=a.words ?? [], other=new Set(b.words);
  const shorter=Math.min(words.length,other.size);
  if(shorter<5)return false;
  return words.filter(t=>other.has(t)).length>=shorter*.64;
}

// Bei HUDs steht die Beschriftung oft direkt unter oder rechts vom
// Piktogramm. Die aktive Fläche soll beide Teile der Taste umfassen.
function pairCaptions(s:Screen,buttons:Candidate[]) {
  const union=(a:Box,b:Box)=>bound({
    x:Math.min(a.x,b.x),y:Math.min(a.y,b.y),
    w:Math.max(a.x+a.w,b.x+b.w)-Math.min(a.x,b.x),
    h:Math.max(a.y+a.h,b.y+b.h)-Math.min(a.y,b.y),
  },s.source);
  for(const b of buttons) {
    if(b.icon || b.manual || !category(b.name) || !/^\d+$/.test(b.value))continue;
    const cx=b.x+b.w/2,cy=b.y+b.h/2;
    const edge=Math.min(cx,s.source.width-cx)<1.6*b.w;
    const sameColumn=(a:Box)=>Math.abs(a.x+a.w/2-cx)<b.w*.22;
    const row=s.buttons.some(a=>!a.icon && a.key!==b.key && category(a.name) && a.name!==b.name && sameColumn(a) &&
      Math.abs(a.w/b.w-1)<.32 && Math.abs(a.y-b.y)>b.h*1.4 && Math.abs(a.y-b.y)<b.w*2.7);
    const adjacent=buttons.filter(a=>a!==b && a.value===b.value && a.icon &&
      ((sameColumn(a) && a.y<cy && Math.abs(a.y+a.h-b.y)<b.h*.72 && a.h<b.w*1.6) ||
       (Math.abs(a.y+a.h/2-cy)<b.h*.4 && a.x<cx && Math.abs(a.x+a.w-b.x)<b.h*.56 && a.w<b.h*1.4)));
    if(edge && row && b.w>b.h*1.5 && b.w<b.h*3.2)
      Object.assign(b,bound({...b,y:b.y+b.h-b.w,h:b.w},s.source));
    for(const a of adjacent){
      const stacked=a.y+a.h/2<cy-b.h*.5;
      Object.assign(b,union(b,a));
      if(stacked && edge && b.h>b.w*1.28 && b.h<b.w*2.1)
        Object.assign(b,bound({...b,x:b.x+(b.w-b.h)/2,w:b.h},s.source));
      a.value="skip";a.options=[];
    }
    for(const a of buttons){
      if(a===b || a.value!==b.value)continue;
      if(a.icon){
        if(a.options[0]?.semantic && a.prediction?.kind===category(b.name))a.value="skip";
        continue;
      }
      if(fold(a.name)===fold(b.name) && edge && sameColumn(a) && Math.abs(a.y+a.h/2-cy)<b.w*1.25){
        Object.assign(b,union(a,b));
        a.value="skip";a.options=[];
      }else if(b.options[0]?.score===1 && a.options[0]?.semantic && category(a.name)===category(b.name)){
        a.value="skip";
      }
    }
  }
}

function disambiguate(buttons:Candidate[]) {
  // Bei gleichen Symbolen zählt auch die Zugehörigkeit zu einer Leiste
  // mit weiteren eindeutigen Zielen. Sonst beide zur Prüfung zurückhalten.
  const groups=new Map<string,Candidate[]>();
  for(const b of buttons)if((b.icon || b.prediction) && /^\d+$/.test(b.value)) {
    const list=groups.get(b.value) ?? [];
    list.push(b);groups.set(b.value,list);
  }
  const support=(b:Candidate)=>buttons.filter(a=>a.icon && a!==b && /^\d+$/.test(a.value) &&
    a.value!==b.value && Math.abs(a.w/b.w-1)<.34 &&
    ((Math.abs(a.y-b.y)<b.h*.35 && Math.abs(a.x-b.x)<b.w*6) ||
    (Math.abs(a.x-b.x)<b.w*.35 && Math.abs(a.y-b.y)<b.h*6))).length;
  for (const list of groups.values()) if(list.length>1) {
    // Schwache Texturen im Spielhintergrund können dem Fensterrand ähneln.
    // Ein eindeutiges Motiv mit passendem Menütitel hat dann Vorrang.
    const named=list.filter(b=>b.options[0]?.semantic);
    if(named.length===1 && list.every(b=>b===named[0] || (b.icon?.spread??0)<28 ||
        ((b.options[0]?.score??1)<.96 && (named[0].prediction?.margin??0)>=.008))){
      for(const b of list)if(b!==named[0])b.value="skip";
      continue;
    }
    // Mehrfach gemessene Teile desselben Piktogramms ergeben nur eine Taste.
    if(list.every(b=>b.prediction && b.prediction.kind===list[0].prediction?.kind &&
        iou(b,list[0])>.23 && b.options[0]?.semantic)){
      list.sort((a,b)=>b.prediction!.margin-a.prediction!.margin);
      for(const b of list.slice(1)){b.value="skip";b.options=[];}
      continue;
    }
    // Häuser, Gegenstände usw. sind auch Teil der 3D-Spielwelt.
    // Bevorzuge die einzige Position in einer regelmässigen Randleiste.
    const dock=list.filter(b=>b.icon && b.options[0]?.semantic && Math.abs(b.icon.cx-.5)>.38 &&
      buttons.filter(a=>a!==b && a.icon && Math.abs(a.h/b.h-1)<.2 &&
        Math.abs(a.x-b.x)<b.w*.2 && Math.abs(a.y-b.y)>b.h*.76 &&
        Math.abs(a.y-b.y)<b.h*5.5).length>=2);
    if(dock.length===1){
      for(const b of list)if(b!==dock[0])b.value="skip";
      continue;
    }
    const credible=list.filter(b=>support(b)>=2);
    for(const b of list)if(credible.length!==1 || credible[0]!==b)b.value="skip";
  }
}

export function linkScreens(input:Screen[]):Batch {
  const hasBack=input.map(s=>s.buttons.some(c=>back.test(fold(c.name))));
  const screens=input.map((s,i)=>{
    const same=input.map(other=>other===s || similarView(s,other));
    const buttons=s.buttons.map(b=>{
      const options:Option[]=[];
      const name=fold(b.name);
      if (back.test(name)) options.push({target:"back",score:1,reason:"Zurück-Taste"});
      else if (main.test(canonical(name))) options.push({target:"home",score:1,reason:"Startmenü"});
      else if(!commands.test(name) && (b.icon || name!==fold(s.title) || category(b.name)!==s.destination?.kind)) input.forEach((other,j)=>{
        if (i===j) return;
        const meaning=semanticOption(b,s,other,j);
        if (same[j] && !meaning) return;
        let score=0, reason="", match:Box|undefined;
        if(!b.icon) for (const title of other.aliases) {
          const value=matchLabel(b.name,title);
          if(value>score) {
            score=value;
            reason=(value===1?"Passend zu ":value>.85?"Wortteil von ":"Ähnlich wie ")+"«"+title+"»";
          }
        }
        if(!meaning && b.icon && hasBack[i] && b.icon.cy<.34 && !hasBack[j]) return;
        if(b.icon && (!other.destination || meaning || !b.prediction)) for(const glyph of other.emblems) {
          if (Math.abs(b.icon.cx-glyph.cx)<.04 && Math.abs(b.icon.cy-glyph.cy)<.045) continue;
          if (Math.min(b.icon.spread,glyph.spread)<14) continue;
          if (b.icon.cy<.2 && glyph.cy<.2 && Math.abs(b.y-glyph.box.y)<5 &&
              Math.abs(b.w-glyph.box.w)<5 && Math.abs(b.h-glyph.box.h)<5) continue;
          const sim=symbolSimilarity(b.icon,glyph);
          const extent=Math.min(Math.max(b.w,b.h),Math.max(glyph.box.w,glyph.box.h));
          const small=extent<24 || extent<26 && Math.min(b.icon.spread,glyph.spread)<30;
          const edge=Math.abs(glyph.cx-.5)>.36 || Math.abs(b.icon.cx-.5)>.43;
          if(!other.destination && s.destination && extent<26 && sim<.985)continue;
          if(sim>.79 && sim>score && (!small || sim>.965) && (!edge || sim>.982 || meaning)) {
            score=sim;match=glyph.box;reason="Gleiches Symbol im Kopfbereich";
          }
        }
        if(meaning && meaning.score>score)options.push(meaning);
        else if(score) options.push({target:String(j),score,reason,match});
      });
      options.sort((a,b)=>b.score-a.score);
      const [best,second]=options;
      const safe=best && best.score>=(b.icon ? .885 : .9) && best.score-(second?.score??0)>(b.icon ? .045 : .15);
      const value=safe?best.target:options.length?"skip":b.value;
      return {...b,options,value};
    }).filter(b=>b.options.length || b.value!=="skip" || b.icon || b.manual);
    pairCaptions(s,buttons);
    disambiguate(buttons);
    return {...s,buttons};
  });
  linkTabs(screens);
  for(const s of screens)for(const b of s.buttons){
    const box=refineIcon(s.source,b);
    if(box)Object.assign(b,box);
  }
  const rank=(screen:Screen,i:number)=>{
    const incoming=screens.filter(s=>s.buttons.some(b=>b.value===String(i))).length;
    return (screen.aliases.some(s=>main.test(fold(s))) ? 100 : 0) +
      (screen.buttons.some(b=>["home","back"].includes(b.value))?-15:0) +
      (screen.destination ? -2 : 0) + screen.buttons.filter(b=>/^\d+$/.test(b.value)).length-incoming;
  };
  const start=screens.reduce((best,s,i)=>rank(s,i)>rank(screens[best],best)?i:best,0);
  return {screens,start};
}

export function targetFor(batch:Batch,index:number,button:Candidate) {
  const value=button.value;
  if (value==="skip" || value==="action") return;
  if (value==="back" || value==="home") return index===batch.start ? undefined : value==="back"?"back":home.id;
  const dest=Number(value);
  if (!batch.screens[dest] || dest===index) return;
  return dest===batch.start ? home.id : "menu-"+(dest+1);
}

export function batchProject(batch:Batch):Project {
  const {screens,start}=batch;
  if(!screens[start] || screens.length>32) throw new Error("Ungültige Auswahl der Menüs.");
  const indices=[start,...screens.map((_,i)=>i).filter(i=>i!==start)];
  const sheets=indices.map(i=>{
    const s=screens[i];
    const items=s.buttons.filter(b=>b.value!=="skip").map(b=>({
      ...slice(s.source,b),name:b.name,kind:"button" as const,role:"Taste",origin:"manual" as const,
      link:targetFor(batch,i,b),
    }));
    return {id:i===start?home.id:"menu-"+(i+1),name:s.title.trim().slice(0,64) || "Menü "+(i+1),
      ...(i!==start && {source:s.source}),items};
  });
  const parts=sheets.flatMap(s=>s.items);
  if(parts.length>limit) throw new Error("Mehr als "+limit+" Tasten. Unnötige Flächen auf «Ignorieren» setzen.");
  if(parts.reduce((sum,b)=>sum+area(b),0)>33554432) throw new Error("Klickflächen über 32 Megapixel. Weniger Tasten wählen.");
  return {sheets,current:home.id,source:screens[start].source,
    background:"#101218",adaptive:false,rest:true,gap:12,colors:[],device:presets.length};
}
