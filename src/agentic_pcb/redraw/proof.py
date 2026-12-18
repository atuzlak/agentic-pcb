"""The proof that goes with a redraw: same circuit, no new ERC errors, readability before and after."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from ..kicad import cli as kcli
from ..readability import report as rr

SMALL = ("small_parts", "small_parts_label_only", "small_label_only_share")
SHOWN = ("pins_wired_to_part", "pins_label_only", "overlaps", "wire_crossings", "four_way_junctions", "off_grid",
         "power_symbols_misoriented", "frames_titled", "sheet_pins", *SMALL)


def erc_counts(sch: Path, out_json: Path) -> dict:
    """ERC violations of every severity, counted as {"error": {type: n}, "warning": {...}}."""
    out_json.parent.mkdir(parents=True, exist_ok=True)
    code, text = kcli.run([kcli.kicad_cli(), "sch", "erc", "--format", "json", "--severity-all",
                           "-o", str(out_json), str(sch)])
    if not out_json.is_file():
        raise RuntimeError(f"ERC did not run on {sch}: {text.strip()[-300:]}")
    return read_erc(out_json)


def read_erc(report: Path) -> dict:
    data = json.loads(Path(report).read_text())
    out = {"error": Counter(), "warning": Counter()}
    for sheet in data.get("sheets", []):
        for v in sheet.get("violations", []):
            out.setdefault(v.get("severity", "error"), Counter())[v.get("type", "?")] += 1
    return {k: dict(v) for k, v in out.items()}


def new_errors(before: dict, after: dict) -> dict:
    """Error types that occur more often than in the reference."""
    b, a = before.get("error", {}), after.get("error", {})
    return {t: n - b.get(t, 0) for t, n in a.items() if n > b.get(t, 0)}


def prove(src_root: Path, result, render: bool = True, dpi: int = 100) -> dict:
    """Run after engine.redraw(): returns and writes <out>/.redraw/redraw_report.{json,md}."""
    out_root = result.out_root
    work = out_root.parent / ".redraw"
    erc_a = erc_counts(src_root, work / "source" / "erc.json")
    erc_b = erc_counts(out_root, work / "redrawn" / "erc.json")
    ra = rr.run(src_root, work / "source" / "readability", render=render, dpi=dpi, tiles=0)
    rb = rr.run(out_root, work / "redrawn" / "readability", render=render, dpi=dpi, tiles=0)
    cmp = result.comparison
    data = {
        "source": str(src_root), "redrawn": str(out_root),
        "equivalent": bool(cmp and cmp.equivalent), "netlist": cmp.summary() if cmp else "not compared",
        "renamed_nets": len(result.renamed),
        "erc": {"source": erc_a, "redrawn": erc_b, "new_errors": new_errors(erc_a, erc_b)},
        "score": {"v0.1": [ra["score"], rb["score"]], "v0.2": [ra["score_v02"]["score"], rb["score_v02"]["score"]]},
        "metrics": {k: [ra["metrics"].get(k), rb["metrics"].get(k)] for k in SHOWN},
        "per_sheet": per_sheet(ra, rb),
        "sheets": {k: {a: b for a, b in v.items() if a not in ("warnings", "shorts")} for k, v in result.sheets.items()},
        "warnings": result.warnings,
    }
    data["ok"] = data["equivalent"] and not data["erc"]["new_errors"]
    (work / "redraw_report.json").write_text(json.dumps(data, indent=1, default=str) + "\n")
    (work / "redraw_report.md").write_text(markdown(data))
    return data


def per_sheet(ra: dict, rb: dict) -> dict:
    out = {}
    for name, a in ra.get("per_sheet", {}).items():
        b = rb.get("per_sheet", {}).get(name, {})
        out[name] = {k: [a.get(k), b.get(k)] for k in ("symbols", "pins_wired_to_part", "pins_label_only", "overlaps",
                                                       "wire_crossings", *SMALL) if k in a or k in b}
    return out


def _f(v) -> str:
    return "-" if v is None else (f"{v:.3g}" if isinstance(v, float) else str(v))


def markdown(d: dict) -> str:
    L = ["# Redraw report", "", f"- source: `{d['source']}`", f"- redrawn: `{d['redrawn']}`",
         f"- netlist: **{d['netlist']}**",
         f"- ERC errors, source -> redrawn: {sum(d['erc']['source']['error'].values())} -> "
         f"{sum(d['erc']['redrawn']['error'].values())}; warnings: {sum(d['erc']['source']['warning'].values())} -> "
         f"{sum(d['erc']['redrawn']['warning'].values())}; new error types: {d['erc']['new_errors'] or 'none'}",
         f"- result: **{'PASS' if d['ok'] else 'FAIL'}** (same circuit and no new ERC errors)", "",
         "| | source | redrawn |", "|---|---|---|"]
    L += [f"| readability score {k} | {_f(a)} | {_f(b)} |" for k, (a, b) in d["score"].items()]
    L += [f"| {k} | {_f(a)} | {_f(b)} |" for k, (a, b) in d["metrics"].items()]
    L += ["", "The scores are an indication, not the judgement: v0.2 did not pass its validation against",
          "human ratings. Look at the drawing.", "", "## Per sheet (source -> redrawn)", ""]
    keys = sorted({k for v in d["per_sheet"].values() for k in v})
    L += ["| sheet | " + " | ".join(keys) + " |", "|---|" + "---|" * len(keys)]
    for name, v in d["per_sheet"].items():
        L.append(f"| {name} | " + " | ".join(f"{_f(v[k][0])} -> {_f(v[k][1])}" if k in v else "-" for k in keys) + " |")
    if d["warnings"]:
        L += ["", "## Notes of the engine", ""] + [f"- {w}" for w in d["warnings"]]
    return "\n".join(L) + "\n"
