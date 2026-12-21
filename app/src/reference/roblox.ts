import { historyLimit, home, page, restKey, validateMenus, arrange, backgroundBox, interactive, isAsset, isSurface, isText, validateTree, type Design, type Item } from "./layout.ts";

const dim = (...value: number[]) => ({ $type: "UDim2", value });
const color = (value: string) => ({ $type: "Color3", value: value.toUpperCase() });
const typeOf = { image: "ImageLabel", button: "ImageButton", text: "TextLabel", label: "TextButton",
  panel: "Frame", action: "TextButton" };
const tag = (b: Item) => "Ref" + b.id.slice(5);
// UIGradient multipliziert die Grundfarbe. Für Flächen die hellste
// Grundfarbe je Kanal und den relativen Verlauf ausgeben.
function panelGradient(start: string, end: string) {
  const rgb = (s:string) => [1,3,5].map(i=>parseInt(s.slice(i,i+2),16));
  const hex = (values:number[]) => "#"+values.map(v=>Math.round(v).toString(16).padStart(2,"0")).join("").toUpperCase();
  const a=rgb(start), b=rgb(end), base=a.map((v,i)=>Math.max(v,b[i]));
  const relative=(c:number[])=>hex(c.map((v,i)=>base[i] ? 255*v/base[i] : 255));
  return {base:hex(base),start:relative(a),end:relative(b)};
}
type Props = Record<string, unknown>;
type Rule = { id: string; selector: string; priority: number; properties: Props };

// An den Stützbreiten neu umbrechen. Dazwischen bleiben Touch-Flächen in
// Pixeln stabil. Die Scrollfläche wächst mit der tatsächlich benötigten Höhe.
export function variants(design: Design, width: number, canvas = "RefCanvas") {
  const rules: Rule[] = [];
  const queries: object[] = [];
  if (design.adaptive) {
    const sizes = [...new Set([256, 320, 390, 520, 640, 768, 844, 1024, 1440, Math.max(256, width)])].sort((a,b)=>a-b);
    for (const [i,w] of sizes.entries()) {
      const plan = arrange(design, w, 1);
      const name = "Width" + w;
      const vec = (x:number,y:number) => ({ $type:"Vector2", value:[x,y] });
      queries.push({ id:"query-"+w, className:"StyleQuery", name, conditions:{
        MinSize: vec(i ? w : 0,0), MaxSize: vec(sizes[i+1] ?? 100000,100000) } });
      function add(key:string, properties:Props) {
        rules.push({ id:"r-"+w+"-"+key.toLowerCase(), selector:"@"+name+" >> ."+key, priority:10, properties });
      }
      add(canvas, { CanvasSize:dim(1,0,0,Math.ceil(plan.height)) });
      for (const b of plan.items) {
        const parent = plan.items.find(v=>v.id===b.parent);
        const pos = parent ? dim(0,Math.round(b.x-parent.x),0,Math.round(b.y-parent.y)) :
          dim(0.5,Math.round(b.x-w/2),0.5,Math.round(b.y-plan.height/2));
        add(tag(b), { Position:pos, Size:dim(0,Math.round(b.w),0,Math.round(b.h)),
          ...(isText(b)?{TextSize:b.fontSize??16}:{}) });
      }
    }
  }
  return {rules,queries};
}

function navigation(d: Design) {
  const variables: Record<string, {type:string;default:string}> = {};
  const actions: {id:string;kind:string;variable:string;value:unknown}[] = [];
  const key = (i: number) => i === 0 ? "activeMenu" : "previousMenu" + i;
  const read = (i: number) => ({ $state: key(i) });
  const assign = (id: string, i: number, value: unknown) => {
    actions.push({ id, kind:"setState", variable:key(i), value });
    return id;
  };
  const push: string[] = [], back: string[] = [], reset: string[] = [];
  // Reihenfolge funktioniert mit sofortigen und mit gebündelten State-Updates.
  for (let i = 0; i < historyLimit; i++) {
    variables[key(i)] = {type:"string", default:home.id};
    if (i > 0) push.unshift(assign("push-"+i, i, read(i-1)));
    back.push(assign("back-"+i, i, i+1 < historyLimit ? read(i+1) : home.id));
    reset.push(assign("reset-"+i, i, home.id));
  }
  const links = new Map<string,string[]>([["back",back],[home.id,reset]]);
  for (const m of d.menus ?? []) if (m.id !== home.id)
    links.set(m.id, [...push, assign("open-"+m.id, 0, m.id)]);
  return { state:{variables}, actions, links };
}

export function roblox(design: Design, width: number, height: number, folder: string) {
  validateMenus(design);
  if (!design.menus || design.menus.length === 1) return single(design, width, height, folder);
  const {state, actions, links} = navigation(design);
  const pages = design.menus.map((m,i) => single(page(design,m.id),width,height,folder,"RefCanvas"+i,links,restKey(m.id)));
  const first = pages[0];
  const frames = pages.map((p,i) => {
    const m = design.menus![i];
    const frame = p.root.children[0] as {properties:Props};
    return {...frame, id:"content-"+m.id, name:m.name, properties:{...frame.properties, ZIndex:i+1,
      Visible:{$state:"activeMenu",map:{cases:[{when:m.id,value:true}], default:false}}}};
  });
  return {...first, state, actions, assets:pages.flatMap(p => p.assets),
    ...(first.stylesheets && {stylesheets:[{...first.stylesheets[0],rules:pages.flatMap(p=>p.stylesheets![0].rules)}]}),
    root:{...first.root,children:[...frames,...first.root.children.slice(1)]}};
}

function single(design: Design, width: number, height: number, folder: string,
    canvas = "RefCanvas", links?: Map<string,string[]>, background = "rest") {
  validateTree(design.items);
  const layout = arrange(design, width, height);
  const assets: { id: string; kind: string; source: { file: string } }[] = [];
  const { rules, queries } = variants(design,width,canvas);
  if (design.rest && !design.adaptive) {
    layout.items.unshift({ ...backgroundBox(design, width, height), id: background, kind: "image",
      name: "Hintergrund", color: design.background, ink: "#ffffff", radius: 0, group: 0 });
  }
  function childrenOf(parent?: Item): object[] {
    return layout.items.filter(b=>b.parent===parent?.id).map((b,i)=>{
      const asset = "img-"+b.id;
      if (isAsset(b)) assets.push({id:asset, kind:"image",source:{file:folder+"/"+b.id+".png"}});
      const size = parent ?? {x:0,y:0,w:width,h:layout.height};
      const children = childrenOf(b);
      const transparency=1-(b.opacity??100)/100;
      if(isSurface(b) && b.outline) children.push({id:"stroke-"+b.id,className:"UIStroke",name:"Kontur",
        properties:{Thickness:b.outline.width,Color:color(b.outline.color),ApplyStrokeMode:{$type:"Enum",enum:"ApplyStrokeMode",value:"Border"}}});
      const tint = b.gradient && b.kind==="panel" ? panelGradient(b.color,b.gradient.end) : undefined;
      if(isSurface(b) && b.gradient) children.push({id:"gradient-"+b.id,className:"UIGradient",name:"Verlauf",
        properties:{Rotation:b.gradient.axis==="x"?0:90,Color:{$type:"ColorSequence",
          keypoints:[{time:0,color:tint?.start ?? b.color.toUpperCase()},{time:1,color:tint?.end ?? b.gradient.end.toUpperCase()}]}}});
      if (isSurface(b) && b.radius) children.unshift({id:"corner-"+b.id,className:"UICorner",name:"Rundung",
        properties:{CornerRadius:{$type:"UDim", value:[0,b.radius]}}});
      return {id:b.id,name:b.name,className:typeOf[b.kind],tags:[tag(b)],children,
        ...(b.link && links ? {events:{Activated:links.get(b.link)}} : {}),properties:{
        ZIndex:i+1, BorderSizePixel:0, BackgroundTransparency:isSurface(b)?transparency:1,
        ...(isAsset(b) && transparency ? {ImageTransparency:transparency} : {}),
        ...(isText(b) && transparency ? {TextTransparency:transparency} : {}),
        ...(isText(b) && b.align ? {TextXAlignment:{$type:"Enum",enum:"TextXAlignment",value:b.align[0].toUpperCase()+b.align.slice(1)}} : {}),
        ...(design.adaptive ? {} : {Position:dim((b.x-size.x)/size.w,0,(b.y-size.y)/size.h,0),
          Size:dim(b.w/size.w,0,b.h/size.h,0)}),
        ...(isSurface(b) ? {BackgroundColor3:color(tint?.base ?? (b.gradient?"#ffffff":b.color))} : {}),
        ...(isAsset(b) ? { Image: { $type:"Content",asset }, ScaleType:{ $type:"Enum",enum:"ScaleType",value:"Fit" }} : {}),
        ...(isText(b) ? {Text:b.name, ...(design.adaptive?{}:{TextSize:b.fontSize??16}), TextWrapped:true, TextColor3:color(b.ink)} : {}),
        ...(b.kind==="action" ? {Text:""} : {}),
      }};
    });
  }
  const children=childrenOf();
  return { schemaVersion:2, target:"roblox", meta:{name:"ReferenzUI",designViewport:{$type:"Vector2",value:[width,height]}},
    assets,
    ...(design.adaptive ? {stylesheets:[{id:"responsive",name:"Responsive",role:"design",rules}]} : {}),
    root:{id:"screen",className:"ScreenGui",name:"ReferenzUI",
      ...(design.adaptive ? {styleLink:"responsive"} : {}),
      properties:{ScreenInsets:{$type:"Enum",enum:"ScreenInsets",value:design.items.some(interactive)?"CoreUISafeInsets":"None"}},
      children:[{className:"ScrollingFrame",id:"content",name:"Inhalt",tags:[canvas],
        properties:{Size:dim(1,0,1,0),...(design.adaptive?{}:{CanvasSize:dim(1,0,layout.height/height,0)}),
          BackgroundColor3:color(design.background),BorderSizePixel:0,ScrollBarThickness:design.adaptive?4:0},children},...queries]},
  };
}
