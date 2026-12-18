"""Build rating set 3 (see preregistration_set3.md): bass-interface original and redrawn pages
plus 15 single-sheet human designs, shuffled. Human pages are rendered afterwards with
render_rating_set.sh on build/rating3_h; bass pages are rendered here with kicad-cli."""
import json, random, subprocess, sys, tempfile, shutil, glob
from pathlib import Path

sys.path.insert(0, "src")
from agentic_pcb.readability.score_v02 import score_v02  # noqa: E402

OUT = Path("build/rating3"); HUM = Path("build/rating3_h")
for d in (OUT / "img", HUM):
    d.mkdir(parents=True, exist_ok=True)
seed = 20261220; rng = random.Random(seed)
BASS = Path.home() / "bass-interface/hardware/bass-interface.kicad_sch"
REDRAWN = Path("build/engine_m1/redrawn/bass-interface.kicad_sch")

seen = set()
for man in ("build/rating/manifest_private.json", "build/rating2/manifest_private.json"):
    seen |= {i["repo"] for i in json.load(open(man))["items"]}
seen |= {"AmitBarman99/Mini-rocket-flight-controller", "ifilot/p2000t-ram-expansion-board",
         "Squantor/squantorDevelBoards", "ali5ter/Penfold_VCO", "AUDIY/AUDIY_OSPCB", "phastmike/cacophonator"}
best = {}
for f in sorted(glob.glob("bench/human_baseline/results_v03/tasks/*.jsonl")):
    for l in open(f):
        d = json.loads(l)
        if (d.get("kind") != "project" or d.get("group") != "main" or not d.get("metrics") or d["repo"] in seen
                or not (15 <= d.get("symbols", 0) <= 200) or d.get("sheets", 1) != 1):
            continue
        if d["repo"] not in best or d["symbols"] > best[d["repo"]]["symbols"]:
            best[d["repo"]] = d
pool = sorted(best.values(), key=lambda d: score_v02(d["metrics"])["score"])
humans = []
for b in range(5):
    humans += rng.sample(pool[b * len(pool) // 5:(b + 1) * len(pool) // 5], 3)

items = [("human", h) for h in humans] + [("bass_original", p) for p in range(1, 11)] + [("bass_redrawn", p) for p in range(1, 11)]
rng.shuffle(items)
pub, priv, hum = [], [], []
for n, (kind, x) in enumerate(items, 1):
    sid = f"S{n:02d}"
    pub.append({"id": sid, "sheets": 1})
    if kind == "human":
        e = {"id": sid, "kind": kind, "repo": x["repo"], "project": x["project"], "commit": x["commit"],
             "licence": x.get("licence", ""), "symbols": x["symbols"], "score": x["score"],
             "score_v02": score_v02(x["metrics"])["score"]}
        hum.append(e)
    else:
        e = {"id": sid, "kind": kind, "page": x}
    priv.append(e)
(OUT / "manifest.json").write_text(json.dumps({"seed": seed, "items": pub}, indent=1))
(OUT / "manifest_private.json").write_text(json.dumps({"seed": seed, "pool": len(pool), "items": priv}, indent=1))
(HUM / "manifest_private.json").write_text(json.dumps({"seed": seed, "items": hum}, indent=1))

for kind, src in (("bass_original", BASS), ("bass_redrawn", REDRAWN)):
    tmp = Path(tempfile.mkdtemp())
    subprocess.run(["kicad-cli", "sch", "export", "pdf", "-o", str(tmp / "s.pdf"), str(src)], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for e in priv:
        if e["kind"] == kind:
            p = e["page"]
            subprocess.run(["pdftoppm", "-f", str(p), "-l", str(p), "-r", "110", "-png", "-singlefile",
                            str(tmp / "s.pdf"), str(OUT / "img" / f"{e['id']}_p-1")], check=True)
    shutil.rmtree(tmp)
print(f"pool {len(pool)}; {len(hum)} human, 10 original, 10 redrawn")
