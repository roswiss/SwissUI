"""Bericht als Markdown (deutsch), aus report.json."""
from __future__ import annotations


def pct(v):
    return f"{v * 100:.1f} %" if v is not None else "–"


def write_markdown(r, path):
    st = r["stages"]
    sc = st["score"]
    L = []
    L.append(f"# Referenz-Nachbau: {r['image']}")
    L.append("")
    L.append(f"Gate: **{'bestanden' if r['gate']['passed'] else 'nicht bestanden'}** "
             f"(UI-Treue ≥ {pct(r['gate']['thresholds']['ui_fidelity'])}, Geometrie ≤ {r['gate']['thresholds']['geometry_px']} px). "
             f"Dauer {r['seconds']} s, {r['renders']} Renderings, ref2ui {r['version']}.")
    L.append("")
    L.append("## Treue je Bereich")
    L.append("Gleiche Pixel = Farbabstand dE < 8 (Lab). Messmodus: UI über Messhintergrund, Bild-Slots aus der Referenz.")
    L.append("")
    L.append("| Bereich | gleiche Pixel | mittleres dE |")
    L.append("|---|---|---|")
    L.append(f"| **UI gewertet ({sc.get('ui_source', 'native (fit)')})** | {pct(sc['ui']['fidelity'])} | {sc['ui']['mean_de']} |")
    if sc.get("ui_native") and sc.get("ui_source", "").startswith("export"):
        L.append(f"| UI rein nativ (ohne Bild-Stücke) | {pct(sc['ui_native']['fidelity'])} | {sc['ui_native']['mean_de']} |")
    for k, v in sorted(sc["areas"].items(), key=lambda kv: -kv[1]["pixels"]):
        L.append(f"| {k} | {pct(v['fidelity'])} | {v['mean_de']} |")
    L.append(f"| Bild-Slots (Export mit Ersatzbildern) | {pct((sc.get('slots_export') or {}).get('fidelity'))} | {(sc.get('slots_export') or {}).get('mean_de')} |")
    L.append(f"| Hintergrund (Export, Farbfeld + Sterne) | {pct((sc.get('background_export') or {}).get('fidelity'))} | {(sc.get('background_export') or {}).get('mean_de')} |")
    L.append(f"| Gesamtbild (Export) | {pct(sc['export_full']['fidelity'])} | {sc['export_full']['mean_de']} |")
    L.append("")
    L.append(f"Geometrie: Median {sc['geometry_px']} px, Mittel {sc['geometry_px_mean']} px (Tintenbox der Texte, Kanten der Flächen).")
    L.append("")
    fit = st["fit"]
    L.append("## Ablauf")
    L.append(f"- Vision: {st['vision']['nodes']} Bausteine, Quelle {st['vision']['source']}")
    L.append(f"- Schrift (Font-Matching): {fit['font']['family']} {fit['font']['weight']}; Kandidaten: " +
             ", ".join(f"{c['family']} {c['weight']} ({c['mean_de']})" for c in fit["font_candidates"][:5]))
    L.append(f"- Diff-Schleife: Fehler {fit['start']} → {fit['end']} in {len(fit['history'])} Runden")
    L.append(f"- Effekte: {st['effects']['count']} (gebackene Glows/Schatten)")
    hy = st.get("hybrid") or {}
    if hy.get("active"):
        L.append(f"- Hybrid: {len(hy['rasterized'])} von {hy['total']} Bausteinen als Bild-Stück (Schwelle {pct(hy['threshold'])}): " +
                 ", ".join(f"{i['id']} ({pct(i['native_fidelity'])})" for i in hy["rasterized"][:20]))
    else:
        L.append(f"- Hybrid: aus ({hy.get('reason', '–')})")
    L.append(f"- Bild-Slots: {st['slots']['count']}, Methoden {', '.join(st['slots']['methods'])}, eigene Grafik: {st['slots']['own_assets']}")
    L.append("")
    L.append("## Befunde (Prüfliste)")
    for c in st["critic"]:
        L.append(f"- [{c['severity']}] {c['node'] or '–'}: {c['message']}")
    L.append("")
    L.append("![Vergleich: Referenz | Export / Messmodus | Heatmap](compare.png)")
    open(path, "w", encoding="utf8").write("\n".join(L) + "\n")
