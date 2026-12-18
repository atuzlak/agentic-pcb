"""Pick a blind rating set from the human-baseline results.

Stratified by score so the whole range is covered, shuffled, scores kept out of
the page. Writes build/rating/manifest.json (the page reads only id, sheets and
page count; the score stays in manifest_private.json for the analysis).
"""
import argparse, glob, json, random
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--results", default="bench/human_baseline/results")
ap.add_argument("--out", default="build/rating")
ap.add_argument("--n", type=int, default=30)
ap.add_argument("--seed", type=int, default=20261218)
ap.add_argument("--exclude", nargs="*", default=[
    # shown with their scores on 2026-12-18, so not blind any more
    "AmitBarman99/Mini-rocket-flight-controller", "ifilot/p2000t-ram-expansion-board",
    "Squantor/squantorDevelBoards", "ali5ter/Penfold_VCO", "AUDIY/AUDIY_OSPCB", "phastmike/cacophonator"])
a = ap.parse_args()

best = {}
for f in sorted(glob.glob(a.results + "/tasks/*.jsonl")):
    for line in open(f):
        d = json.loads(line)
        if d.get("kind") != "project" or d.get("group") != "main" or d.get("score") is None:
            continue
        if d["repo"] in a.exclude or not (15 <= d.get("symbols", 0) <= 200) or d.get("sheets", 1) > 3:
            continue
        if d["repo"] not in best or d["symbols"] > best[d["repo"]]["symbols"]:
            best[d["repo"]] = d
pool = sorted(best.values(), key=lambda d: d["score"])
rng = random.Random(a.seed)
bins = 6
per = a.n // bins
chosen = []
for b in range(bins):
    part = pool[b * len(pool) // bins:(b + 1) * len(pool) // bins]
    chosen += rng.sample(part, per)
rng.shuffle(chosen)
out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
public, private = [], []
for i, d in enumerate(chosen, 1):
    sid = f"S{i:02d}"
    public.append({"id": sid, "sheets": d.get("sheets", 1)})
    private.append({"id": sid, "repo": d["repo"], "project": d["project"], "commit": d["commit"],
                    "licence": d.get("licence", ""), "symbols": d["symbols"], "sheets": d.get("sheets", 1),
                    "score": d["score"], "categories": d.get("categories", {})})
(out / "manifest.json").write_text(json.dumps({"seed": a.seed, "items": public}, indent=1))
(out / "manifest_private.json").write_text(json.dumps({"seed": a.seed, "pool": len(pool), "items": private}, indent=1))
print(f"pool {len(pool)}, chosen {len(chosen)}; scores", sorted(round(d['score']) for d in chosen))
