#!/usr/bin/env python3
"""collect.py: one table over all benchmark runs. NOT RUN ON EULER (written 2026-12-18).

Reads $BENCH_RESULTS/runs/<name>/{status,harness.json,summary.json,events/*.jsonl} and writes
results.csv (one row per run) and runs.sqlite (tables runs and events, through agentic-pcb's own export)
into $BENCH_RESULTS. Cost per completed board per arm = total cost of the arm's runs / completed runs.
"""
import argparse
import collections
import csv
import json
import os
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--results", default=os.environ.get("BENCH_RESULTS"), help="default: $BENCH_RESULTS")
    a = ap.parse_args()
    if not a.results:
        env = Path(__file__).with_name("bench.env")
        if env.is_file():
            for line in env.read_text().splitlines():
                if line.startswith("BENCH_RESULTS="):
                    a.results = line.split("=", 1)[1].strip().strip('"')
    if not a.results:
        raise SystemExit("no results folder: pass --results or set BENCH_RESULTS")
    res = Path(a.results)
    rows, arms = [], collections.defaultdict(lambda: {"runs": 0, "completed": 0, "usd": 0.0})
    events = res / "all_events"
    events.mkdir(parents=True, exist_ok=True)
    for d in sorted((res / "runs").glob("*")):
        if not d.is_dir():
            continue
        h = json.loads((d / "harness.json").read_text()) if (d / "harness.json").is_file() else {}
        s = json.loads((d / "summary.json").read_text()) if (d / "summary.json").is_file() else {}
        status = (d / "status").read_text().strip() if (d / "status").is_file() else "missing"
        phases = s.get("phases") or {}
        row = {"name": d.name, "variant": h.get("variant"), "spec": Path(h.get("spec", "")).name, "status": status,
               "completed": bool(s.get("completed")), "cost_usd": s.get("cost_usd"),
               "phases_done": sum(1 for v in phases.values() if v == "done"), "phases": len(phases),
               "phases_blocked": sum(1 for v in phases.values() if v == "blocked"),
               "budget_pauses": s.get("budget_pauses"), "kicad_image": h.get("kicad_image_tag")}
        rows.append(row)
        arm = arms[row["variant"]]
        arm["runs"] += 1
        arm["completed"] += int(row["completed"])
        arm["usd"] += float(row["cost_usd"] or 0)
        for f in (d / "events").glob("*.jsonl"):          # one flat folder for the SQLite export
            (events / f"{d.name}__{f.name}").write_bytes(f.read_bytes())
    if not rows:
        raise SystemExit(f"no runs in {res / 'runs'}")
    with open(res / "results.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{res / 'results.csv'}: {len(rows)} runs")
    for name, arm in sorted(arms.items(), key=lambda kv: str(kv[0])):
        per = f"USD {arm['usd'] / arm['completed']:.2f}" if arm["completed"] else "n/a (no completed run)"
        print(f"  {name}: {arm['completed']}/{arm['runs']} completed, USD {arm['usd']:.2f} in total, "
              f"cost per completed board {per}")
    try:
        from agentic_pcb.tracking import export_sqlite
        n = export_sqlite(events, res / "runs.sqlite", public=True)
        print(f"{res / 'runs.sqlite'}: {n} runs (masked)")
    except Exception as ex:  # noqa: BLE001  the CSV is the result; the SQLite file is a convenience
        print(f"SQLite export skipped: {type(ex).__name__}: {ex}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
