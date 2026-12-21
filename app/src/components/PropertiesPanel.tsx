import { colorOf, findNode, formatValue, matchesId, type RenderResult, type RuiDoc } from "../lib/rui";

interface Props {
  doc: RuiDoc | null;
  selected: string | null;
  result: RenderResult | null;
}

const px = (v: number) => String(Math.round(v * 10) / 10);

export function PropertiesPanel({ doc, selected, result }: Props) {
  const node = selected ? findNode(doc, selected) : null;
  if (!node) {
    return (
      <section className="panel props">
        <h3>Properties</h3>
        <p className="dim pad">Select an item in the tree or preview.</p>
      </section>
    );
  }
  const boxes = (result?.layout ?? []).filter((l) => matchesId(l.id, node.id));
  const props = Object.entries(node.properties ?? {}).sort(([a], [b]) => a.localeCompare(b));
  const tags = (node.tags ?? []).map((t) => formatValue(t));
  return (
    <section className="panel props">
      <h3>Properties</h3>
      <div className="props-body">
        <div className="props-title">
          <strong>{node.name ?? node.className}</strong>
          <span>{node.className}</span>
        </div>
        <div className="props-id">id {node.id}</div>

        <h4>Berechnet (Vorschau)</h4>
        {boxes.length === 0 && <p className="dim">Hidden or not a GuiObject</p>}
        {boxes.length === 1 && (
          <table><tbody>
            <tr><th>Position</th><td>{px(boxes[0].x)}, {px(boxes[0].y)} px</td></tr>
            <tr><th>Size</th><td>{px(boxes[0].w)} × {px(boxes[0].h)} px</td></tr>
          </tbody></table>
        )}
        {boxes.length > 1 && <p className="dim">{boxes.length} Kopien (repeat), erste: {px(boxes[0].w)} × {px(boxes[0].h)} px</p>}

        {tags.length > 0 && (<><h4>Tags</h4><div className="tags">{tags.map((t, i) => <span className="chip" key={i}>{t}</span>)}</div></>)}

        <h4>Set in document</h4>
        {props.length === 0 && <p className="dim">keine (Werte kommen aus StyleRules oder Roblox-Standard)</p>}
        <table><tbody>
          {props.map(([k, v]) => {
            const c = colorOf(v);
            return (
              <tr key={k}>
                <th>{k}</th>
                <td>{c && <span className="swatch" style={{ background: c }} />}{formatValue(v)}</td>
              </tr>
            );
          })}
          {node.styleLink && <tr><th>StyleLink</th><td>{node.styleLink}</td></tr>}
          {node.repeat && <tr><th>repeat</th><td>für jedes {node.repeat.as} in {node.repeat.$state}</td></tr>}
          {node.conditions && Object.entries(node.conditions).map(([k, v]) => <tr key={"c" + k}><th>{k}</th><td>{formatValue(v)}</td></tr>)}
          {node.events && Object.keys(node.events).map((k) => <tr key={"e" + k}><th>Event</th><td>{k}</td></tr>)}
        </tbody></table>
      </div>
    </section>
  );
}
