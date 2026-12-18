"""Pick rating set 2 (validation of score v0.2); see preregistration_set2.md."""
import json, random
from pathlib import Path

RES = Path("bench/human_baseline/results"); OUT = Path("build/rating2"); OUT.mkdir(parents=True, exist_ok=True)
seed = 20261219; rng = random.Random(seed)
set1 = json.load(open("build/rating/manifest_private.json"))["items"]
excl = {i["repo"] for i in set1} | {
    "AmitBarman99/Mini-rocket-flight-controller", "ifilot/p2000t-ram-expansion-board",
    "Squantor/squantorDevelBoards", "ali5ter/Penfold_VCO", "AUDIY/AUDIY_OSPCB", "phastmike/cacophonator"}
rows = [json.loads(l) for l in open(RES / "rescored_v02.jsonl")]
commit = {}
for f in sorted(RES.glob("tasks/*.jsonl")):
    for l in open(f):
        d = json.loads(l)
        if d.get("kind") == "project":
            commit[(d["repo"], d["project"])] = (d["commit"], d.get("licence", ""))
best = {}
for r in rows:
    if r["group"] != "main" or r["repo"] in excl or not (15 <= (r["symbols"] or 0) <= 200) or (r["sheets"] or 1) > 3:
        continue
    if r["repo"] not in best or r["symbols"] > best[r["repo"]]["symbols"]:
        best[r["repo"]] = r
pool = list(best.values())
def prank(key):
    s = sorted(pool, key=lambda r: r[key]); return {id(r): i / (len(s) - 1) for i, r in enumerate(s)}
p1, p2 = prank("score_v01"), prank("score_v02")
pool.sort(key=lambda r: (p1[id(r)] + p2[id(r)]) / 2)
chosen = []
for b in range(6):
    chosen += rng.sample(pool[b * len(pool) // 6:(b + 1) * len(pool) // 6], 5)
lat = {json.loads(l)["id"]: json.loads(l) for l in open("bench/human_baseline/ratings/rater_A.jsonl")}
by_level = {}
for i in set1:
    by_level.setdefault(lat[i["id"]]["rating"], []).append(i)
repeats = [rng.choice(by_level[k]) for k in sorted(by_level)][:5]
items = [("new", r["repo"], r["project"], *commit[(r["repo"], r["project"])], r["symbols"], r["sheets"], r["score_v01"], r["score_v02"], None) for r in chosen]
v2 = {(r["repo"], r["project"]): r["score_v02"] for r in rows}
items += [("repeat", i["repo"], i["project"], i["commit"], i["licence"], i["symbols"], i["sheets"], i["score"], v2[(i["repo"], i["project"])], i["id"]) for i in repeats]
rng.shuffle(items)
pub, priv = [], []
for n, (kind, repo, proj, sha, lic, sym, sh, s1, s2, set1_id) in enumerate(items, 1):
    sid = f"S{n:02d}"
    pub.append({"id": sid, "sheets": sh})
    priv.append({"id": sid, "kind": kind, "set1_id": set1_id, "repo": repo, "project": proj, "commit": sha,
                 "licence": lic, "symbols": sym, "sheets": sh, "score": s1, "score_v02": s2})
(OUT / "manifest.json").write_text(json.dumps({"seed": seed, "items": pub}, indent=1))
(OUT / "manifest_private.json").write_text(json.dumps({"seed": seed, "pool": len(pool), "items": priv}, indent=1))
print(f"pool {len(pool)}; {sum(1 for i in priv if i['kind']=='new')} new + {sum(1 for i in priv if i['kind']=='repeat')} repeats")
