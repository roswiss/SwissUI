// Browser-Treffer und begrenzte Breitensuche für den lokalen SwissUI-Prototyp.
// Der Renderer legt Geschwister und Kinder teils flach ab. Wie Stage.tsx laufen
// wir von der getroffenen Ebene im Dokumentbaum bis zum nächsten Button.
const path = require("node:path");

function installProbe() {
  const owners = new Map(), controls = new Map();
  function visit(node, owner) {
    if (/^(ImageButton|TextButton|TextBox)$/.test(node.className)) {
      owner = node.id;
      controls.set(owner, node);
    }
    owners.set(node.id, owner);
    for (const child of node.children || []) visit(child, owner);
  }
  for (const root of window.RUI_DOC.screens || [window.RUI_DOC.root]) visit(root, null);
  const pick = el => el?.closest("[data-rui-id]")?.dataset.ruiId;
  window.addEventListener("pointerdown", e => {
    const key = pick(e.target);
    window.lastProbe = {id: owners.get(key) || key, input: e.pointerType};
  }, true);
  window.hitProbe = () => {
    const hits = [];
    for (const el of document.querySelectorAll(".TextButton,.ImageButton,.TextBox")) {
      if (!el.getClientRects().length) continue;
      const id = el.dataset.ruiId, props = controls.get(id)?.properties;
      const disabled = props?.Interactable === false;
      const r = el.getBoundingClientRect(), blocked = new Map();
      let reached = 0, point = null, distance = Infinity;
      for (let iy=0; iy<10; iy++) for (let ix=0; ix<10; ix++) {
        const x = r.left + r.width * (ix+.5)/10, y = r.top + r.height * (iy+.5)/10;
        const key = pick(document.elementFromPoint(x,y));
        if (!disabled && owners.get(key) === id) {
          reached++;
          const d = (ix-4.5)**2+(iy-4.5)**2;
          if (d < distance) { point = {x,y}; distance = d; }
        } else {
          const reason = disabled ? "deaktiviert" : key || "Viewport";
          blocked.set(reason, (blocked.get(reason)||0)+1);
        }
      }
      const blocker = [...blocked].sort((a,b)=>b[1]-a[1])[0]?.[0] || null;
      hits.push({id, reached, ratio: reached/100, blocker, point});
    }
    return hits;
  };
}

function nextState(current, events, variables, actions) {
  const state = {...current, values:{...current.values}};
  for (const name of events) {
    const a = actions.get(name);
    if (a?.kind === "setTheme") { state.theme = a.theme; continue; }
    const v = a && Object.hasOwn(variables,a.variable) && variables[a.variable];
    if (!v || (v.source || "local")!=="local") return null;
    if (a.kind==="toggleState" && typeof state.values[a.variable]==="boolean")
      state.values[a.variable] = !state.values[a.variable];
    else if (a.kind==="setState" && ["boolean","number","string"].includes(typeof a.value))
      state.values[a.variable] = a.value;
    else return null;
  }
  return state;
}

async function paint(page, s, state) {
  await page.evaluate(async ({w,h,input,play,state}) => {
    const doc = structuredClone(window.RUI_DOC);
    for (const [key,value] of Object.entries(state.values)) {
      const v=doc.state.variables[key];
      delete v.mock;
      v.default=value;
    }
    window.RobloxUIRenderer.render(doc, document.querySelector("#viewport"), {
      width:w, height:h, editSources:true, preferredInput:input || "KeyboardAndMouse", touch:input==="Touch",
      theme:state.theme, play, manualInput:true, useFontMetrics:true
    });
    await document.fonts.ready;
    await Promise.all([...document.images].map(img=>img.decode().catch(()=>{})));
  },{w:s.w,h:s.h,input:s.input,play:s.play,state});
}

module.exports = async function interactionCheck(page, doc, s) {
  await page.evaluate(installProbe);
  const hitTest = await page.evaluate(()=>window.hitProbe());
  if (!s.interaction.maxStates) return {hitTest};
  const variables = doc.state?.variables || {};
  const actions = new Map((doc.actions||[]).map(a=>[a.id,a]));
  const controls = new Map();
  function visit(node) {
    if (node.events?.Activated?.length) controls.set(node.id,node.events.Activated);
    for(const child of node.children||[]) visit(child);
  }
  for(const root of doc.screens||[doc.root]) visit(root);
  const used = new Set([...actions.values()].map(a=>a.variable));
  const values = Object.fromEntries(Object.entries(variables)
    .filter(([k,v])=>used.has(k) && (v.source||"local")==="local")
    .map(([k,v])=>[k,v.mock ?? v.default]));
  const initial = {values, theme:s.theme||null};
  const pending=[{state:initial, steps:[]}], visited=new Map([[JSON.stringify(initial),0]]);
  const nodes=[], edges=[], problems=[];
  let limited=false, clicks=0;
  for(let i=0; i<pending.length; i++) {
    const {state,steps}=pending[i];
    await paint(page,s,state);
    const hits = await page.evaluate(()=>window.hitProbe());
    const file = i===0 ? s.out : s.out.slice(0,-4)+"-state-"+i+".png";
    if (i) await page.locator("#viewport").screenshot({path:file});
    nodes.push({index:i,steps,values:state.values,theme:state.theme,image:path.basename(file),
      visible:hits.map(h=>h.id)});
    for(const h of hits) {
      const events=controls.get(h.id);
      if(!events) continue;
      const route=[...steps,h.id], edge={from:i,id:h.id,ratio:h.ratio};
      edges.push(edge);
      if(!h.point) {
        edge.status="blocked";
        problems.push({steps:route,kind:"blocked",blocker:h.blocker});
        continue;
      }
      if(clicks>=400) {limited=true;edge.status="limit";continue;}
      const {x,y}=h.point;
      await page.evaluate(()=>{window.lastProbe=null;});
      if(s.input==="Touch") await page.touchscreen.tap(x,y);
      else await page.mouse.click(x,y);
      clicks++;
      const actual=await page.evaluate(()=>window.lastProbe);
      if(actual?.id!==h.id) {
        edge.status="miss";
        problems.push({steps:route,kind:"miss",blocker:actual?.id||null});
        continue;
      }
      edge.input=actual.input;
      const next=nextState(state,events,variables,actions);
      if(!next) { edge.status="unsupported"; continue; }
      const key=JSON.stringify(next);
      if(!visited.has(key)){
        if(pending.length>=s.interaction.maxStates){limited=true;edge.status="limit";continue;}
        visited.set(key,pending.length);
        pending.push({state:next,steps:route});
      }
      edge.to=visited.get(key);
      edge.status="tested";
    }
  }
  const unresolved=edges.some(e=>e.status==="unsupported");
  const reachable=new Set([0]);
  for(let i=0;i<nodes.length;i++) for(const e of edges) if(reachable.has(e.to)) reachable.add(e.from);
  const noReturn=nodes.filter(n=>!reachable.has(n.index)).map(n=>n.index);
  return {hitTest, exploration:{nodes,edges,clicks,limited,unresolved,problems,
    noReturn:limited||unresolved?[]:noReturn,unconfirmedReturn:limited||unresolved?noReturn:[]}};
};
