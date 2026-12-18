"""Run the readability analysis on a schematic and write report.json, report.md and renders."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from ..kicad import cli as kcli
from ..kicad import schematic as ksch
from . import metrics as rm


from .score_v02 import score_v02  # noqa: E402


def run(sch_path: Path, out_dir: Path, render: bool = True, dpi: int = 100, tiles: int = 2,
        cfg: dict | None = None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    sch = ksch.load(sch_path)
    net_path = out_dir / "netlist.net"
    code, msg = kcli.export_netlist(sch_path, net_path)
    netlist = kcli.read_netlist(net_path) if code == 0 and net_path.is_file() else None
    rep = rm.analyse(sch, netlist, cfg)
    renders: list[str] = []
    pdf = out_dir / "schematic.pdf"
    if render:
        code_pdf, _ = kcli.export_pdf(sch_path, pdf)
        if code_pdf == 0:
            renders = [str(p.relative_to(out_dir)) for p in kcli.rasterize_pdf(pdf, out_dir / "png", dpi=dpi,
                                                                                tiles=tiles)]
    data = {
        "schematic": sch_path.name,
        "score": rep.score,
        "score_v02": score_v02(rep.metrics),
        "categories": rep.categories,
        "metrics": rep.metrics,
        "subscores": rep.subscores,
        "per_sheet": rep.per_sheet,
        "findings": [f.as_dict() for f in rep.findings],
        "netlist": netlist is not None,
        "pdf": "schematic.pdf" if pdf.is_file() else None,
        "renders": renders,
        "parse_errors": sch.errors,
        "page_order": [s.name for s in sch.sheets],
    }
    (out_dir / "report.json").write_text(json.dumps(data, indent=1, default=str) + "\n")
    (out_dir / "report.md").write_text(markdown(data))
    return data


def _fmt(v):
    if isinstance(v, float):
        return f"{v:.3g}"
    return str(v)


def markdown(d: dict, max_per_kind: int = 25) -> str:
    L = [f"# Schematic readability report: {d['schematic']}", "",
         f"**Score: {d['score']} / 100** (deterministic metrics; the visual review of the renders is separate)", "",
         "| category | score |", "|---|---|"]
    L += [f"| {c} | {s} |" for c, s in d["categories"].items()]
    L += ["", "## Scored metrics", "", "| metric | value | sub-score | good | bad | weight |", "|---|---|---|---|---|---|"]
    for k, cat, w, good, bad in rm.SCORING:
        if k in d["subscores"]:
            L.append(f"| {k} | {_fmt(d['metrics'].get(k))} | {d['subscores'][k]} | {good} | {bad} | {w} |")
    L += ["", "## Counts", ""]
    keys = ["sheets", "hierarchy_depth", "symbols", "power_symbols", "wires", "labels_local", "labels_global",
            "labels_hierarchical", "sheet_pins", "pins_wired_to_part", "pins_label_only", "pins_power_symbol",
            "pins_unconnected", "off_grid", "wire_crossings", "four_way_junctions", "overlaps",
            "wires_through_symbols", "outside_frame", "dangling_wire_ends", "short_hop_label_nets",
            "supply_labels", "power_symbols_misoriented", "ics_not_upright", "unannotated", "max_symbols_per_sheet",
            "cross_sheet_signals_global", "cross_sheet_signals_sheet_pins", "decoupling_caps",
            "decoupling_near_ic", "annotation_position_correlation", "titles_too_long"]
    L += [", ".join(f"{k} = {_fmt(d['metrics'].get(k))}" for k in keys), ""]
    L += ["## Per sheet", "", "| sheet | symbols | wires | local / global / hier. labels | pins wired / label-only | "
          "overlaps | crossings | misoriented power |", "|---|---|---|---|---|---|---|---|"]
    for n, m in d["per_sheet"].items():
        L.append(f"| {n} | {m['symbols']} | {m['wires']} | {m['labels_local']} / {m['labels_global']} / "
                 f"{m['labels_hierarchical']} | {m['pins_wired_to_part']} / {m['pins_label_only']} | {m['overlaps']} | "
                 f"{m['wire_crossings']} | {m['power_symbols_misoriented']} |")
    by = defaultdict(list)
    for f in d["findings"]:
        by[f["kind"]].append(f)
    L += ["", "## Findings", "", "Positions are sheet coordinates in mm (origin top left), as shown in KiCad.", ""]
    for kind, fs in sorted(by.items(), key=lambda x: -len(x[1])):
        L.append(f"### {kind} ({len(fs)})")
        for f in fs[:max_per_kind]:
            at = f" at ({f['at_mm'][0]}, {f['at_mm'][1]})" if f["at_mm"] else ""
            L.append(f"- {f['sheet']}{at}: {f['message']}")
        if len(fs) > max_per_kind:
            L.append(f"- … {len(fs) - max_per_kind} more in report.json")
        L.append("")
    L += ["## Renders for the visual review", ""]
    L += [f"- `{r}`" for r in d["renders"]] or ["- (none: kicad-cli or pdftoppm missing)"]
    L += ["", f"Page order in the PDF follows KiCad's page numbers; analysis order: {', '.join(d['page_order'])}", ""]
    return "\n".join(L)
