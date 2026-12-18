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


def prove(src_root: Path, result, render: bool = True, dpi: int = 100, erc_reference: Path | None = None) -> dict:
    """Run after engine.redraw(): returns and writes <out>/.redraw/redraw_report.{json,md}.

    The ERC reference is the source drawing; a netlist or a circuit description has none, so the
    drawing must then be free of ERC errors, unless ``erc_reference`` (a JSON report of
    ``kicad-cli sch erc``) says which errors the circuit is known to have.
    """
    out_root = result.out_root
    work = out_root.parent / ".redraw"
    drawing = Path(src_root).suffix == ".kicad_sch"
    ref_erc = work / "source" / "erc.json"
    ref_erc.parent.mkdir(parents=True, exist_ok=True)
    if erc_reference:
        ref_erc.write_text(Path(erc_reference).read_text())
        erc_a = read_erc(ref_erc)
    elif drawing:
        erc_a = erc_counts(src_root, ref_erc)
    else:
        ref_erc.write_text(json.dumps({"sheets": [], "note": "no source drawing: no ERC error is accepted"}) + "\n")
        erc_a = {"error": {}, "warning": {}}
    erc_b = erc_counts(out_root, work / "redrawn" / "erc.json")
    ra = rr.run(src_root, work / "source" / "readability", render=render, dpi=dpi, tiles=0) if drawing else None
    rb = rr.run(out_root, work / "redrawn" / "readability", render=render, dpi=dpi, tiles=0)
    cmp = result.comparison
    get = lambda r, *ks: None if r is None else (r[ks[0]] if len(ks) == 1 else r[ks[0]].get(ks[1]))      # noqa: E731
    data = {
        "source": str(src_root), "redrawn": str(out_root), "source_kind": "drawing" if drawing else "netlist",
        "equivalent": bool(cmp and cmp.equivalent), "netlist": cmp.summary() if cmp else "not compared",
        "renamed_nets": len(result.renamed),
        "erc": {"source": erc_a, "redrawn": erc_b, "new_errors": new_errors(erc_a, erc_b)},
        "score": {"v0.1": [get(ra, "score"), rb["score"]],
                  "v0.2": [None if ra is None else ra["score_v02"]["score"], rb["score_v02"]["score"]]},
        "metrics": {k: [get(ra, "metrics", k), rb["metrics"].get(k)] for k in SHOWN},
        "per_sheet": per_sheet(ra, rb, result.sheets),
        "sheets": {k: {a: b for a, b in v.items() if a not in ("warnings", "shorts")} for k, v in result.sheets.items()},
        "warnings": result.warnings,
    }
    data["ok"] = data["equivalent"] and not data["erc"]["new_errors"]
    (work / "redraw_report.json").write_text(json.dumps(data, indent=1, default=str) + "\n")
    (work / "redraw_report.md").write_text(markdown(data))
    return data


PER_SHEET = ("symbols", "pins_wired_to_part", "pins_label_only", "overlaps", "wire_crossings", *SMALL)


def per_sheet(ra: dict | None, rb: dict, stats: dict | None = None) -> dict:
    out = {}
    a_sheets = (ra or {}).get("per_sheet", {})
    b_sheets = rb.get("per_sheet", {})
    for name in list(a_sheets) + [n for n in b_sheets if n not in a_sheets]:
        a, b = a_sheets.get(name, {}), b_sheets.get(name, {})
        out[name] = {k: [a.get(k), b.get(k)] for k in PER_SHEET if k in a or k in b}
        st = (stats or {}).get(name.strip("/") or "/")
        if st and st.get("paper"):
            out[name]["paper"] = [None, st["paper"]]
    return out


def _f(v) -> str:
    return "-" if v is None else (f"{v:.3g}" if isinstance(v, float) else str(v))


def markdown(d: dict) -> str:
    L = ["# Redraw report", "", f"- source: `{d['source']}`"
         + ("" if d.get("source_kind", "drawing") == "drawing" else " (no drawing: symbols from the libraries, "
            "ERC reference is \"no errors\" unless one was given)"),
         f"- redrawn: `{d['redrawn']}`", f"- netlist: **{d['netlist']}**",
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
        L.append(f"| {name} | " + " | ".join(
            (_f(v[k][1]) if k == "paper" else f"{_f(v[k][0])} -> {_f(v[k][1])}") if k in v else "-" for k in keys) + " |")
    if d["warnings"]:
        L += ["", "## Notes of the engine", ""] + [f"- {w}" for w in d["warnings"]]
    return "\n".join(L) + "\n"
