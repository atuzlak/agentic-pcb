#!/usr/bin/env bash
# progress.sh: progress of the human-baseline measurement (repositories finished/total, ok/skipped/errors,
# array tasks in the queue).
# Usage:  bash progress.sh          refreshes every 30 s while tasks are queued or running (Ctrl-C stops watching)
#         bash progress.sh --once   prints the state once
#         HB_RESULTS=<folder> bash progress.sh --once     (anywhere, e.g. for a local test)
set -u
cd "$(dirname "$0")" || exit 1
# shellcheck source=/dev/null
[ -r hb.env ] && . ./hb.env
RESULTS="${HB_RESULTS:-results}"
PY="${HB_VENV:+$HB_VENV/bin/python}"
[ -x "${PY:-}" ] || PY=python3

show() {
    printf '\n%s  agentic-pcb human baseline\n' "$(date +%H:%M:%S)"
    if command -v squeue >/dev/null 2>&1; then
        q=$(squeue -u "$USER" -n apcb-hb -h -r -o '%T' 2>/dev/null | sort | uniq -c | awk '{printf "%s %s  ", $2, $1}')
        printf 'array tasks: %s\n' "${q:-none in the queue}"
    fi
    "$PY" -I - "$RESULTS" sample.csv <<'PY'
import json, sys, glob, os, statistics
res, sample = sys.argv[1], sys.argv[2]
total = max(0, sum(1 for _ in open(sample)) - 1) if os.path.exists(sample) else 0
last, ok_scores = {}, {}
for f in sorted(glob.glob(os.path.join(res, "tasks", "*.jsonl"))):
    proj = {}
    for line in open(f, encoding="utf-8", errors="replace"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("kind") == "project" and r.get("status") == "ok":
            proj.setdefault(r["repo"], []).append(r)
        elif r.get("kind") == "repo":
            last[r["repo"]] = r["status"]
            ps = proj.pop(r["repo"], [])
            if ps:
                ok_scores[r["repo"]] = max(ps, key=lambda p: p.get("symbols") or 0)["score"]
done = len(last)
c = {}
for s in last.values():
    c[s] = c.get(s, 0) + 1
width = 30
fill = int(width * done / total) if total else 0
print("repositories  [%s%s] %d/%d  (%.0f %%)" % ("#" * fill, "." * (width - fill), done, total,
                                                100.0 * done / total if total else 0))
print("ok %d   skipped %d   errors %d (clone %d, parse %d, timeout %d)" % (
    c.get("ok", 0), c.get("skipped", 0), sum(v for k, v in c.items() if k not in ("ok", "skipped")),
    c.get("clone_error", 0), c.get("parse_error", 0), c.get("timeout", 0)))
if ok_scores:
    v = sorted(ok_scores.values())
    print("usable so far %d, median score %.1f" % (len(v), statistics.median(v)))
ref = os.path.join(res, "reference.jsonl")
if os.path.exists(ref):
    r = json.loads(open(ref).read().splitlines()[-1])
    print("reference %s: %s, score %s" % (r.get("repo"), r.get("status"), r.get("score")))
PY
}

if [ "${1:-}" = "--once" ]; then show; exit 0; fi
while true; do
    [ -t 1 ] && clear
    show
    command -v squeue >/dev/null 2>&1 || break
    if [ -z "$(squeue -u "$USER" -n apcb-hb -h 2>/dev/null)" ]; then
        echo "no apcb-hb tasks left in the queue. Next: aggregate (see README.md)"
        break
    fi
    sleep 30
done
