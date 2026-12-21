import { useLayoutEffect, useRef, useState } from "react";
import { arrange, backgroundBox, home, interactive, isAsset, isSurface, isText, navigate, page, restKey, type Design, type Item } from "./layout";
import "./mockup.css";

export type PartProps = {
  item: Item;
  src?: string;
  onAction?: (id: string) => void;
};

export function Part({ item, src, onAction }: PartProps) {
  const { id, name, ink, color, radius } = item;
  const content = isText(item) ? name : isAsset(item) ?
    <img draggable={false} src={src} alt={interactive(item) ? "" : name} /> : null;
  const fill=item.gradient?"linear-gradient("+(item.gradient.axis==="x"?90:180)+"deg,"+color+","+item.gradient.end+")":color;
  const style = { color: ink, background: isSurface(item) ? fill : "transparent",
    boxShadow: isSurface(item)&&item.outline?"inset 0 0 0 "+item.outline.width+"px "+item.outline.color:undefined,
    fontWeight:item.weight,fontFamily:item.family,opacity:(item.opacity??100)/100,
    ...(isText(item) && item.align ? {textAlign:item.align,justifyItems:item.align} : {}),
    borderRadius: isSurface(item) ? radius : 0, ...(item.fontSize ? {fontSize:item.fontSize,lineHeight:1.2,padding:0} : {}) };
  return interactive(item)
    ? <button type="button" className="sui-part" style={style} aria-label={name}
        onClick={() => onAction?.(id)}>{content}</button>
    : <div className="sui-part" style={style}>{content}</div>;
}

export type MockupProps = {
  design: Design;
  images: Record<string, string>;
  onAction?: (id: string) => void;
  onSelect?: (id: string) => void;
  active?: string;
  path?: string[];
  onPath?: (path: string[]) => void;
};

export function Mockup({ design: all, images, onAction, onSelect, active, path, onPath }: MockupProps) {
  const [route, setRoute] = useState([home.id]);
  const current = path ?? route;
  const id = all.menus?.find(m => m.id === current.at(-1))?.id ?? home.id;
  const design = all.menus ? page(all, id) : all;
  const ref = useRef<HTMLDivElement>(null);
  const go = (link: string) => {
    ref.current?.focus({preventScroll:true});
    (onPath ?? setRoute)(navigate(current, link));
  };
  function activate(key: string) {
    const link = design.items.find(b => b.id === key)?.link;
    if (link) go(link);
    onAction?.(key);
  }
  useLayoutEffect(() => {
    const el = ref.current!;
    el.scrollTop = 0;
  }, [id]);
  const [size, setSize] = useState({ width: design.width, height: design.height });
  useLayoutEffect(() => {
    const el = ref.current!;
    const measure = () => setSize({ width: el.clientWidth, height: el.clientHeight });
    measure();
    const watcher = new ResizeObserver(measure);
    watcher.observe(el);
    return () => watcher.disconnect();
  }, []);
  const layout = arrange(design, size.width, size.height);
  const bg = backgroundBox(design, size.width, size.height);
  return <div ref={ref} className="sui-mockup" tabIndex={-1} aria-label={all.menus?.find(m=>m.id===id)?.name}
    role="region" style={{ background: design.background }}
    onKeyDown={e => {
      if (!onSelect && e.key === "Escape" && current.length > 1) {
        e.preventDefault(); e.stopPropagation(); go("back");
      }
    }}>
    <div key={id} style={{ position: "relative", height: layout.height }}>
      {design.rest && !design.adaptive && <img alt="" draggable={false} src={images[restKey(id)]}
        style={{ position: "absolute", left: bg.x, top: bg.y, width: bg.w, height: bg.h }} />}
      {layout.items.map(item => (
        <div key={item.id} data-part={item.id} data-group={item.group || undefined} data-parent={item.parent}
          style={{ position: "absolute", left: item.x, top: item.y, width: item.w, height: item.h,
            pointerEvents: !onSelect && !interactive(item) ? "none" : undefined,
            outline: active === item.id ? "2px solid #4adee3" : undefined }}
          onClick={onSelect ? () => onSelect(item.id) : undefined}>
          <Part item={item} src={images[item.id]} onAction={onSelect ? undefined : activate} />
        </div>
      ))}
    </div>
  </div>;
}
