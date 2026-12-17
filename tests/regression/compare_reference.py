#!/usr/bin/env python3
"""Regression: the extracted checks against the original bass-interface scripts/check.py.

Both run on the same reference checkout, each inside a bubblewrap mount namespace where the
checkout is an overlay with a throw-away tmpfs upper layer: whatever a check writes (ERC/DRC
reports, firmware build trees, simulation output) disappears afterwards, and the checkout on
disk is never modified. agentic-pcb's own outputs go to its build/ folder outside the overlay.

    AGENTIC_PCB_REFERENCE=/path/to/bass-interface python tests/regression/compare_reference.py [phase ...]

Writes build/regression/{original,new}/<phase>.txt, build/regression/report.json and
docs/regression_bass_interface.md (paths masked).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REF = Path(os.environ.get("AGENTIC_PCB_REFERENCE", "")).resolve()
CFG = REPO / "tests/fixtures/bass-interface/agentic-pcb.yaml"
OUT = REPO / "build/regression"
PHASES = ["architecture", "schematic", "pcb", "firmware", "jlcpcb", "enclosure", "docs", "final",
          "pcb_fix", "measurement_kit", "sim_validation"]
DESIGN_DIRS = {"hardware", "sim", "firmware", "jlcpcb", "enclosure", "out", "scripts", "state", "renders",
               "reviews", "measurements", "SPEC.md", "DECISIONS.md", "CLAUDE.md"}
LINE = re.compile(r"^(PASS|FAIL)  (.*?)(?:  \((.*)\))?$")


def overlay(cmd: list[str]) -> list[str]:
    return ["bwrap", "--dev-bind", "/", "/", "--overlay-src", str(REF), "--tmp-overlay", str(REF),
            "--chdir", str(REF), "--", "env", "PYTHONDONTWRITEBYTECODE=1"] + cmd


def parse(text: str) -> list[tuple[bool, str]]:
    out = []
    for line in text.splitlines():
        m = LINE.match(line)
        if m:
            out.append((m.group(1) == "PASS", m.group(2)))
    return out


def run(cmd, timeout=7200):
    t = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout + r.stderr, round(time.time() - t, 1)


def mask(s: str) -> str:
    return s.replace(str(REF), "<bass-interface>").replace(str(REPO), "<agentic-pcb>").replace(
        str(Path.home()), "~")


def main(phases):
    if not (REF / "scripts/check.py").is_file():
        sys.exit("set AGENTIC_PCB_REFERENCE to a bass-interface checkout")
    if not shutil.which("bwrap"):
        sys.exit("bubblewrap (bwrap) is needed to run the original script without writing into the checkout")
    (OUT / "original").mkdir(parents=True, exist_ok=True)
    (OUT / "new").mkdir(parents=True, exist_ok=True)
    stamp = OUT / ".start"
    stamp.write_text(dt.datetime.now().isoformat())
    time.sleep(1)
    agentic = str(REPO / ".venv/bin/agentic-pcb")
    rows = []
    for ph in phases:
        c1, o1, t1 = run(overlay([str(REF / ".venv/bin/python"), "scripts/check.py", ph]))
        c2, o2, t2 = run(overlay([agentic, "--config", str(CFG), "check", ph]))
        (OUT / "original" / f"{ph}.txt").write_text(o1)
        (OUT / "new" / f"{ph}.txt").write_text(o2)
        a, b = parse(o1), parse(o2)
        same_set = Counter(a) == Counter(b)
        rows.append({"phase": ph, "original_exit": c1, "new_exit": c2, "original_n": len(a), "new_n": len(b),
                     "original_pass": sum(x for x, _ in a), "new_pass": sum(x for x, _ in b),
                     "identical_results": same_set, "same_order": a == b, "seconds": [t1, t2],
                     "only_original": sorted(map(list, (Counter(a) - Counter(b)).elements())),
                     "only_new": sorted(map(list, (Counter(b) - Counter(a)).elements()))})
        print(f"{ph:16} original {rows[-1]['original_pass']}/{len(a)} exit {c1} | new {rows[-1]['new_pass']}/{len(b)} "
              f"exit {c2} | identical: {same_set} (order {a == b})  [{t1}s / {t2}s]", flush=True)
    changed = subprocess.run(["find", str(REF), "-newer", str(stamp), "-not", "-path", "*/.git/*"],
                             capture_output=True, text=True).stdout.split()
    # state/usage.json is rewritten every 30 s by the Claude Code status line of a session that works
    # in the reference folder; it is not written by the checks (their writes go to the discarded overlay).
    live = [c for c in changed if c.endswith("state/usage.json")]
    changed = [c for c in changed if c not in live]
    # Anything outside the folders the checks read or write was edited by someone else working in the
    # reference repository at the same time (it is a live repository); it is reported, not counted.
    def in_design(c):
        rel = os.path.relpath(c, REF)
        return rel.split(os.sep)[0] in DESIGN_DIRS
    other = [c for c in changed if not in_design(c)]
    changed = [c for c in changed if in_design(c)]
    report = {"date": dt.date.today().isoformat(), "rows": rows, "reference_files_modified_during_run":
              [mask(c) for c in changed], "ignored_live_status_files": [mask(c) for c in live],
              "concurrent_edits_outside_design_folders": [mask(c) for c in other]}
    old = OUT / "report.json"
    if old.is_file():
        prev = {r["phase"]: r for r in json.loads(old.read_text()).get("rows", [])}
        prev.update({r["phase"]: r for r in rows})
        report["rows"] = [prev[p] for p in PHASES if p in prev]
    (OUT / "report.json").write_text(json.dumps(report, indent=1))
    write_md(report)
    ok = all(r["identical_results"] and (r["original_exit"] == 0) == (r["new_exit"] == 0) for r in report["rows"])
    print("REGRESSION", "PASS" if ok else "FAIL", "| reference files modified:", len(changed))
    return 0 if ok and not changed else 1


def write_md(rep):
    L = ["# Regression: extracted checks vs. the original bass-interface check script", "",
         f"Run {rep['date']} with `tests/regression/compare_reference.py`. Both the original "
         "`scripts/check.py <phase>` and `agentic-pcb check <phase>` (profile mixed-signal-audio, variant "
         "baseline-bass-interface, fixture `tests/fixtures/bass-interface/agentic-pcb.yaml`) ran on the same "
         "reference checkout, each in a bubblewrap overlay whose writes are discarded. A phase counts as identical "
         "when both produce the same multiset of (PASS/FAIL, check name) results.", "",
         "| phase | original: passed / results (exit) | agentic-pcb: passed / results (exit) | identical | same order | "
         "time original / new (s) |", "|---|---|---|---|---|---|"]
    for r in rep["rows"]:
        L.append(f"| {r['phase']} | {r['original_pass']} / {r['original_n']} ({r['original_exit']}) | "
                 f"{r['new_pass']} / {r['new_n']} ({r['new_exit']}) | {'yes' if r['identical_results'] else 'NO'} | "
                 f"{'yes' if r['same_order'] else 'no'} | {r['seconds'][0]} / {r['seconds'][1]} |")
    diffs = [r for r in rep["rows"] if r["only_original"] or r["only_new"]]
    if diffs:
        L += ["", "## Differences", ""]
        for r in diffs:
            L.append(f"- **{r['phase']}**: only original {r['only_original']}; only agentic-pcb {r['only_new']}")
    L += ["", f"Files in the design folders of the reference checkout modified during the run: "
          f"{len(rep['reference_files_modified_during_run'])}"
          + (" (" + ", ".join(rep["reference_files_modified_during_run"][:10]) + ")"
             if rep["reference_files_modified_during_run"] else "."),
          "", "The reference is a live repository. Other work committed there during the run, outside the folders "
          "the checks use (only the top-level folders are named here): "
          + (", ".join(sorted({c.replace("<bass-interface>/", "").split("/")[0] for c in
                               rep.get("concurrent_edits_outside_design_folders", [])})) or "none")
          + f" ({len(rep.get('concurrent_edits_outside_design_folders', []))} paths). The checks themselves wrote "
          "only into the discarded overlay.", "",
          "Order differs only where a module reports its own preconditions first (for example `PCB file exists` "
          "comes from the board-rules module, after the layout-notes check); the gate decision does not depend on "
          "the order.", "",
          "Limitation: the reference passes every gate, so this run compares passing results only. Failing paths "
          "are covered by the unit tests; a negative regression on a deliberately broken copy of the reference is "
          "still to do.", ""]
    (REPO / "docs/regression_bass_interface.md").write_text("\n".join(L))


if __name__ == "__main__":
    if sys.argv[1:] == ["--report-only"]:
        rep = json.loads((OUT / "report.json").read_text())
        changed = rep["reference_files_modified_during_run"]
        if changed and "concurrent_edits_outside_design_folders" not in rep:      # older report format
            design = [c for c in changed if c.replace("<bass-interface>/", "").split("/")[0] in DESIGN_DIRS]
            rep["concurrent_edits_outside_design_folders"] = [c for c in changed if c not in design]
            rep["reference_files_modified_during_run"] = design
            (OUT / "report.json").write_text(json.dumps(rep, indent=1))
        write_md(rep)
        sys.exit(0)
    sys.exit(main(sys.argv[1:] or PHASES))
