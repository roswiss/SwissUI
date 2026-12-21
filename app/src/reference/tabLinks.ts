import type { Candidate, Screen } from "./linkScreens.ts";
import { symbolSimilarity } from "./symbols.ts";

// Die Farbe entlang der vier Seiten in drei Abständen messen. Abzeichen
// an einzelnen Ecken und der wechselnde Fensterinhalt liegen ausserhalb.
function rim(s:Screen,b:Candidate) {
  const {width,height,data}=s.source;
  const values:number[]=[];
  for (const distance of [.39,.46,.5,.54]) {
    for(const edge of [-1,1])for(const vertical of [true,false]){
      const rgb=[0,0,0];
      for(let j=-3;j<=3;j++){
        const u=vertical ? distance*edge : j*.09, v=vertical ? j*.09 : distance*edge;
        const x=Math.min(width-1,Math.max(0,Math.floor(b.x+b.w*(.5+u))));
        const y=Math.min(height-1,Math.max(0,Math.floor(b.y+b.h*(.5+v))));
        for (let c=0;c<3;c++)rgb[c]+=data[4*(y*width+x)+c]/7;
      }
      values.push(...rgb);
    }
  }
  return values;
}
type Match = {screen:number; mark:Candidate; border:number[]};
const distance=(a:Match,b:Match)=>Math.sqrt(a.border.reduce((sum,v,i)=>sum+(v-b.border[i])**2,0)/a.border.length);

function selected(peers:Match[]) {
  if(peers.length<3)return;
  // Nur ein Reiter darf klar von allen übrigen abweichen.
  const closest=peers.map(a=>({a,d:Math.min(...peers.filter(b=>a!==b).map(b=>distance(a,b)))}))
    .sort((a,b)=>b.d-a.d);
  const [first,second]=closest;
  if(first.d<22 || first.d<second.d*2.4)return;
  return first.a;
}

function neighbours(a:Candidate,b:Candidate,vertical:boolean) {
  const x=Math.abs((a.x+a.w/2)-(b.x+b.w/2))/a.w,y=Math.abs((a.y+a.h/2)-(b.y+b.h/2))/a.h;
  return (vertical?x:y)<.26 && (vertical?y:x)<8 &&
    Math.abs(1-b.w/a.w)<.32 && Math.abs(1-b.h/a.h)<.32;
}
export function linkTabs(screens:Screen[]) {
  if (screens.length<3)return;
  const marks=screens.map((s,screen)=>s.buttons.filter(b=>b.icon).map(mark=>({screen,mark,border:rim(s,mark)})));
  for (const [i,list] of marks.entries()) {
    const winners=new Map<Candidate,Match>();
    for(const a of list) {
      const seed=a.mark.icon!;
      const similar=marks.map((others,j)=>{
        if(i===j)return a;
        const source=screens[j].source;
        const w=a.mark.w/screens[i].source.width,h=a.mark.h/screens[i].source.height;
        return others.find(({mark:b})=>Math.abs(seed.cx-b.icon!.cx)<w*.16 && Math.abs(seed.cy-b.icon!.cy)<h*.16 &&
          Math.abs(1-b.w/source.width/w)<.24 && Math.abs(1-b.h/source.height/h)<.24 &&
          symbolSimilarity(seed,b.icon!)>.68);
      }).filter((m):m is Match=>!!m);
      const target=selected(similar);
      if (target!==undefined)winners.set(a.mark,target);
    }
    // Für einen Menüwechsel sind mindestens drei gleich ausgerichtete
    // Piktogramme mit drei unterschiedlichen aktiven Zuständen nötig.
    for(const [b,winner] of winners) {
      const dest=winner.screen;
      const supported=[false,true].some(vertical=>{
        const row=[...winners].filter(([other])=>neighbours(b,other,vertical));
        const states=new Set(row.map(([,target])=>target.screen));
        return states.size>=3 && states.has(i) && states.size===row.length;
      });
      if(!supported)continue;
      const {x,y,w,h}=winner.mark;
      b.options=dest===i?[]:[{target:String(dest),score:1,reason:"Aktiver Reiter in gleicher Symbolleiste",match:{x,y,w,h}}];
      b.value=dest===i?"skip":String(dest);
    }
  }
}
