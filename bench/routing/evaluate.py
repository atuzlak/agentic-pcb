"""Evaluate `agentic-pcb route` on real boards (results in docs/routing.md).

For each board: copy its KiCad project (without 3D models) to ``<out>/<name>/``, remove every track, arc and via
(placement and zones stay), route the copy, and measure the result and the board's own routing (by the agent of
pilot-01, by the designers of the KiCad demos) the same way: connections, vias, track length, DRC with all
severities, refilled zones and schematic parity. Nothing outside ``<out>`` is written; the sources are read only.

    AGENTIC_PCB_FREEROUTING_JAR=... .venv/bin/python bench/routing/evaluate.py [names] [--out build/route_eval]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

from agentic_pcb.route import RouteError, RouteOptions, route_board
from agentic_pcb.route import drc as D
from agentic_pcb.route import splice as S
from agentic_pcb.route.engine import project_files, read_text, write_text

DEMOS = Path("/usr/share/kicad/demos")
BOARDS = {
    "pilot-01": (Path("~/agentic-runs/pilot-01/hardware").expanduser(), "board.kicad_pcb"),
    "ecc83-pp": (DEMOS / "ecc83", "ecc83-pp.kicad_pcb"),
    "pic_programmer": (DEMOS / "pic_programmer", "pic_programmer.kicad_pcb"),
    "stickhub": (DEMOS / "stickhub", "StickHub.kicad_pcb"),
}
SKIP = ("3d_shapes", "3dmodels", "packages3d", ".step", ".stp", ".wrl", "-backups", ".kicad_prl", ".lck")


def prepare(name: str, src: Path, board: str, out: Path) -> tuple[Path, Path]:
    dst = out / name
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=lambda d, names: [n for n in names if any(s in n for s in SKIP)])
    b = dst / board
    original = read_text(b)
    ref = out / "reference" / name / board          # the board's own routing, for comparison (own project copy)
    if ref.parent.exists():
        shutil.rmtree(ref.parent)
    shutil.copytree(dst, ref.parent)
    stripped, removed, _ = S.strip_copper(original, keep_locked=False)
    write_text(b, stripped)
    return b, ref


def measure(board: Path, work: Path, project_of: Path | None = None) -> dict:
    """Copper and DRC of a board, the same way for every board (in the KiCad project of ``project_of``)."""
    text = read_text(board)
    items = [i for i, *_ in S.copper_items(text)]
    proj = project_files(project_of or board)
    d = work / "measure"
    b = D.scratch_project(d, text, proj["stem"], proj["rules"], proj["schematics"])
    rep = D.run_drc(b, d / "drc.json", refill=True, parity=bool(proj["schematics"]), severity_all=True)
    shutil.rmtree(d, ignore_errors=True)
    return {"segments": sum(1 for i in items if i.kind != "via"), "vias": sum(1 for i in items if i.kind == "via"),
            "length_mm": round(sum(i.length_mm() for i in items), 1), "drc": rep.summary()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*", default=list(BOARDS))
    ap.add_argument("--out", default="build/route_eval")
    ap.add_argument("--timeout", type=float, default=1800)
    ap.add_argument("--max-passes", type=int, default=20)
    a = ap.parse_args(argv)
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    results_file = out / "results.json"
    results = json.loads(results_file.read_text()) if results_file.is_file() else {}
    for name in a.names:
        src, board = BOARDS[name]
        print(f"== {name}", flush=True)
        b, ref = prepare(name, src, board, out)
        row = {"board": name, "source": str(src / board), "reference": measure(ref, out / name)}
        t0 = time.monotonic()
        try:
            r = route_board(b, None, RouteOptions(timeout_s=a.timeout, max_passes=a.max_passes),
                            report_dir=out / "reports" / name)
            row["route"] = {k: r[k] for k in ("connections", "added", "left_out_nets", "gave_up", "new_findings",
                                              "repairs", "router", "drc", "written", "complete", "seconds_total")}
            if r.get("written"):
                row["routed_board"] = measure(Path(r["output"]), out / name, project_of=b)
        except RouteError as e:
            row["route"] = {"error": str(e), "seconds_total": round(time.monotonic() - t0, 1)}
        results[name] = row
        results_file.write_text(json.dumps(results, indent=2, default=str) + "\n")
        print(json.dumps(row, indent=1, default=str)[:3000], flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
