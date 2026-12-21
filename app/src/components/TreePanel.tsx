import { useEffect, useRef, useState } from "react";
import { classBadge, pathTo, rootsOf, type RuiDoc, type RuiNode } from "../lib/rui";

interface Props {
  doc: RuiDoc | null;
  selected: string | null;
  onSelect(id: string): void;
  onHover(id: string | null): void;
}

export function TreePanel({ doc, selected, onSelect, onHover }: Props) {
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const listRef = useRef<HTMLDivElement>(null);

  // Ausgewaehlten Knoten aufklappen und sichtbar machen (z. B. nach Klick in der Vorschau)
  useEffect(() => {
    if (!selected) return;
    const path = pathTo(doc, selected);
    setCollapsed((c) => {
      if (!path.some((p) => c.has(p))) return c;
      const n = new Set(c);
      path.forEach((p) => n.delete(p));
      return n;
    });
    requestAnimationFrame(() => listRef.current?.querySelector(".tree-row.sel")?.scrollIntoView({ block: "nearest" }));
  }, [selected, doc]);

  const toggle = (id: string) => setCollapsed((c) => { const n = new Set(c); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  const row = (n: RuiNode, depth: number): React.ReactNode => {
    const kids = n.children ?? [];
    const open = !collapsed.has(n.id);
    const b = classBadge(n.className);
    return (
      <div key={n.id}>
        <div
          className={"tree-row" + (n.id === selected ? " sel" : "")}
          style={{ paddingLeft: 6 + depth * 14 }}
          onClick={() => onSelect(n.id)}
          onMouseEnter={() => onHover(n.id)}
          onMouseLeave={() => onHover(null)}
          title={`${n.className} · id ${n.id}`}
        >
          <span className="twisty" onClick={(e) => { e.stopPropagation(); if (kids.length) toggle(n.id); }}>{kids.length ? (open ? "▾" : "▸") : ""}</span>
          <span className="badge" style={{ color: b.c, borderColor: b.c + "66" }}>{b.t}</span>
          <span className="tree-name">{n.name ?? n.className}</span>
          {n.name && n.name !== n.className && <span className="tree-cls">{n.className}</span>}
          {n.repeat && <span className="chip" title={`Wiederholt für jedes Element aus ${n.repeat.$state}`}>× {n.repeat.$state}</span>}
        </div>
        {open && kids.map((c) => row(c, depth + 1))}
      </div>
    );
  };

  return (
    <section className="panel tree">
      <h3>Instance tree</h3>
      <div className="tree-list" ref={listRef}>
        {doc ? rootsOf(doc).map((r) => row(r, 0)) : <p className="dim pad">–</p>}
      </div>
    </section>
  );
}
