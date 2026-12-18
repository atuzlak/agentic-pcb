"""Recompute readability score v0.2 for every measured project from the stored metrics.

Writes results/rescored_v02.jsonl (repo, project, group, symbols, sheets, v0.1, v0.2)
and prints the human-baseline distribution and where bass-interface falls.
"""
import glob, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from agentic_pcb.readability.score_v02 import score_v02  # noqa: E402

res = Path(sys.argv[1] if len(sys.argv) > 1 else "bench/human_baseline/results")
rows = []
for f in sorted(glob.glob(str(res / "tasks/*.jsonl"))):
    for line in open(f):
        d = json.loads(line)
        if d.get("kind") == "project" and d.get("score") is not None and d.get("metrics"):
            v = score_v02(d["metrics"])
            rows.append({"repo": d["repo"], "project": d["project"], "group": d["group"],
                         "symbols": d.get("symbols"), "sheets": d.get("sheets"),
                         "score_v01": d["score"], "score_v02": v["score"],
                         "lookups_per_sheet": v["lookups_per_sheet"], "components_v02": v["components"]})
(res / "rescored_v02.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
ref = [json.loads(l) for l in open(res / "reference.jsonl")]
ref = [d for d in ref if d.get("metrics")][0]
bv = score_v02(ref["metrics"])["score"]
best = {}
for r in rows:
    if r["group"] == "main" and (r["symbols"] or 0) >= 5:
        if r["repo"] not in best or r["symbols"] > best[r["repo"]]["symbols"]:
            best[r["repo"]] = r
s = sorted(r["score_v02"] for r in best.values()); n = len(s)
q = lambda p: s[min(n - 1, int(p * n))]
print(f"human baseline v0.2: n={n} P10 {q(.1)} P25 {q(.25)} median {q(.5)} P75 {q(.75)} P90 {q(.9)}")
print(f"bass-interface v0.2 {bv}: {sum(1 for x in s if x < bv)} of {n} lower (percentile {100*sum(1 for x in s if x < bv)/n:.1f})")
big = sorted(r["score_v02"] for r in best.values() if r["symbols"] >= 200)
print(f"200+ symbols: n={len(big)} median {big[len(big)//2]} min {big[0]}; lower than bass: {sum(1 for x in big if x < bv)}")
