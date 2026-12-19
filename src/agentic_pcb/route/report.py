"""The route report: JSON for tools, Markdown for people and agents, a few lines for the terminal."""
from __future__ import annotations

import json
from pathlib import Path


def _drc_line(d: dict) -> str:
    if not d:
        return "-"
    if "error" in d:
        return f"DRC failed: {d['error'][:200]}"
    types = ", ".join(f"{t} {n}" for t, n in d.get("errors_by_type", {}).items())
    return (f"{d['errors']} error(s){f' ({types})' if types else ''}, {d['warnings']} warning(s), "
            f"{d['unconnected']} unconnected, {d['parity']} parity")


def lines(r: dict) -> list[str]:
    c, a, rt = r["connections"], r["added"], r["router"]
    out = [f"{'routed' if r['complete'] else 'partial'}: {c['routed']} of {c['to_route']} connection(s) routed "
           f"({c['routed_percent']} %), {c['unrouted']} left; +{a['segments'] + a['arcs']} track segment(s), "
           f"+{a['vias']} via(s), {a['track_length_mm']} mm of track",
           f"Freerouting {rt['version']}: {rt['seconds_all_runs']} s in {rt['runs']} run(s); total {r.get('seconds_total', '?')} s",
           "the route adds no DRC finding" if not r["new_findings"] else f"NEW DRC FINDINGS: {', '.join(r['new_findings'])}"]
    if r["left_out_nets"]:
        out.append(f"left out (their copper added DRC findings): {', '.join(r['left_out_nets'])}")
    if r.get("gave_up"):
        out.append(f"nothing kept of the rest: {r['gave_up']}")
    drc = r.get("drc") or {}
    if drc:
        out.append(f"DRC{' with schematic parity' if drc.get('schematic_parity') else ''}, before: {_drc_line(drc.get('before'))}")
        out.append(f"DRC{' with schematic parity' if drc.get('schematic_parity') else ''}, after:  {_drc_line(drc.get('after'))}")
    out.append(f"wrote {r['output']}" if r.get("written") else f"board not written: {r.get('not_written', '')}")
    if r.get("report_files"):
        out.append(f"report: {r['report_files']['md']}")
    return out


def markdown(r: dict) -> str:
    c, a, rt = r["connections"], r["added"], r["router"]
    md = ["# Route report", "",
          f"- Input: `{r['input']}`",
          f"- Output: `{r['output']}`" + (" (written)" if r.get("written") else f" (not written: {r.get('not_written', '')})"),
          f"- Router: Freerouting {rt['version']} (`{rt['jar']}`), Java {rt['java']}, {rt['max_passes']} passes at most, "
          f"{rt['threads']} thread(s); {rt['runs']} run(s), {rt['seconds_all_runs']} s",
          f"- KiCad: kicad-cli {r['kicad']['kicad_cli']}, pcbnew {r['kicad']['pcbnew']}",
          f"- Total time: {r.get('seconds_total', '?')} s, {r.get('checks', '?')} refill and DRC checks",
          f"- Options: {', '.join(f'{k}={v}' for k, v in r['options'].items())}",
          "", "## Result", "",
          "| | |", "|---|---|",
          f"| Connections to route | {c['to_route']} |",
          f"| Routed | {c['routed']} ({c['routed_percent']} %) |",
          f"| Left unrouted | {c['unrouted']} |",
          f"| Track segments added | {a['segments'] + a['arcs']} ({a['track_length_mm']} mm) |",
          f"| Vias added | {a['vias']} |",
          f"| New DRC findings | {', '.join(r['new_findings']) or 'none'} |",
          f"| Nets left out | {len(r['left_out_nets'])} |"]
    drc = r.get("drc") or {}
    if drc:
        md += ["", f"## DRC{' with schematic parity' if drc.get('schematic_parity') else ''} (all severities, zones refilled)", "",
               f"- Before (the input board): {_drc_line(drc.get('before'))}",
               f"- After (the output board): {_drc_line(drc.get('after'))}"]
    if c["unrouted_list"]:
        md += ["", "## Connections left unrouted", ""] + [f"- {x}" for x in c["unrouted_list"]]
    if r["left_out_nets"]:
        md += ["", "## Nets left out", "", "The router's copper on these nets added DRC findings, so none of it was kept:", ""]
        for n, why in r["left_out_nets"].items():
            md.append(f"- `{n}`: {'; '.join(why)}")
    if r.get("gave_up"):
        md += ["", f"Findings that no net could be blamed for: {r['gave_up']}. Nothing of the route was kept."]
    if r["routed_nets"]:
        md += ["", "## Routed nets", "", "| Net | Segments | Vias | Length (mm) |", "|---|---:|---:|---:|"]
        md += [f"| `{n}` | {v['segments']} | {v['vias']} | {v['length_mm']} |" for n, v in r["routed_nets"].items()]
    if r["repairs"]:
        md += ["", "## Repairs after the route", ""] + [f"- {json.dumps(x)}" for x in r["repairs"]]
    pw = r["power_widths"]
    if pw["widened"]:
        md += ["", f"Power nets routed wider than their class: {', '.join(f'{n} {w} mm' for n, w in pw['widened'].items())}"
               + ("" if pw["used"] else " (in the first run; the kept run routed them at the class width)")]
    if r["nets"]["skipped_count"]:
        md += ["", f"Nets not routed (skipped): {r['nets']['skipped_count']}: "
               + ", ".join(f"`{n}`" for n in r["nets"]["skipped"][:40]) + (" ..." if r["nets"]["skipped_count"] > 40 else "")]
    md += ["", "The board gates (`agentic-pcb check`) and the review still decide whether the board is done; this "
               "tool only adds copper that adds no DRC finding."]
    return "\n".join(md) + "\n"


def write(r: dict, folder: Path, stem: str) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    j, m = folder / f"{stem}.route.json", folder / f"{stem}.route.md"
    files = {"json": str(j), "md": str(m)}
    r["report_files"] = files
    j.write_text(json.dumps(r, indent=2, default=str) + "\n")
    m.write_text(markdown(r))
    return files
