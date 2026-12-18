#!/usr/bin/env python3
"""matrix.py: write matrix.csv, one row per benchmark run (arm x device x repetition). NOT RUN ON EULER.

Rows are ordered repetition by repetition and, inside a repetition, arm by arm for each device, so the
arms are interleaved in time (fairness rule 5 of docs/model_benchmark.md).
"""
import argparse
import csv
from pathlib import Path

ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
ap.add_argument("--variants", required=True, help="comma-separated variant names (the arms)")
ap.add_argument("--specs", required=True, help="comma-separated spec folders (bench/specs/<device>)")
ap.add_argument("--repetitions", type=int, default=3)
ap.add_argument("--profile", default="general")
ap.add_argument("--out", default="matrix.csv")
a = ap.parse_args()
variants = [v for v in a.variants.split(",") if v]
specs = [Path(s).resolve() for s in a.specs.split(",") if s]
for s in specs:
    if not (s / "SPEC.md").is_file():
        raise SystemExit(f"{s} has no SPEC.md")
rows = []
for rep in range(1, a.repetitions + 1):
    for spec in specs:
        for var in variants:
            rows.append({"task": len(rows), "name": f"{spec.name}__{var}__r{rep}", "variant": var,
                         "spec": str(spec), "profile": a.profile, "repetition": rep})
with open(a.out, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
print(f"{a.out}: {len(rows)} runs ({len(variants)} arms x {len(specs)} devices x {a.repetitions} repetitions)")
