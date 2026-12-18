#!/usr/bin/env bash
# replay_end_to_end.sh: the whole loop of agentic-pcb on the recorded files of bass-interface prototype v1,
# without a model and without the network: init, dry run, start, run to a (synthetic) budget pause, a
# refused resume, resume after the cap is raised, run to the end, summary. About 22 minutes, 220 MB.
#
#   AGENTIC_PCB_REFERENCE=~/bass-interface bash bench/replay/replay_end_to_end.sh [work_dir]
#
# The firmware gate builds in the replay project and uses the dependency cache of the checkout
# (firmware/.deps, git-ignored there). To be sure that nothing else is written to the checkout, run the
# script under a bubblewrap overlay, as it was done for docs/replay.md:
#   bwrap --dev-bind / / --overlay-src "$REF" --tmp-overlay "$REF" bash bench/replay/replay_end_to_end.sh
set -u
REF="${AGENTIC_PCB_REFERENCE:?set AGENTIC_PCB_REFERENCE to a bass-interface checkout}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
W="${1:-${TMPDIR:-/tmp}/apcb-replay}"
APCB="$REPO/.venv/bin/agentic-pcb"
PY="$REPO/.venv/bin/python"
export AGENTIC_PCB_REFERENCE="$REF"
step() { printf '\n##### %s  [%s]\n' "$*" "$(date +%H:%M:%S)"; }
[ -e "$W" ] && { echo "$W exists: remove it or pass another work folder" >&2; exit 2; }
mkdir -p "$W"
# the replay variant plus a synthetic price of USD 1 per session and a cap of USD 12, to show the pause
cat > "$W/variant.yaml" <<'YAML'
extends: replay-bass-interface
name: replay-bass-interface-evidence
budget_usd_per_run: 12
replay:
  synthetic_usd_per_session: 1.0
YAML
step "1 init: replay project"
"$PY" -m agentic_pcb.adapters.replay "$REPO/bench/replay/bass-interface.yaml" "$W/proj" --variant "$W/variant.yaml"; echo "exit=$?"
cd "$W/proj" || exit 1
ls -A; cat agentic-pcb.yaml
step "2 dry run (plan, first lines)"
"$APCB" run | head -12; echo "exit=${PIPESTATUS[0]}"
step "3 start (toolchain gate, offline)"
"$APCB" start --offline | tail -4; echo "exit=${PIPESTATUS[0]}"
step "4 run --execute (expected: pause at the synthetic budget cap of USD 12, exit 3)"
"$APCB" run --execute; echo "exit=$?"
step "5 status, budget, resume without new budget (expected: refused, exit 1)"
"$APCB" status; "$APCB" budget | tr -d '\n'; echo
"$APCB" resume; echo "exit=$?"
step "6 raise the cap to USD 100 (a person's decision), resume, run --execute (expected: complete, exit 0)"
sed -i 's/budget_usd_per_run: 12/budget_usd_per_run: 100/' "$W/variant.yaml"
"$APCB" resume; echo "exit=$?"
"$APCB" run --execute; echo "exit=$?"
step "7 summary, status, commits"
"$APCB" summary --write | head -60
"$APCB" status
git log --format='%h %s' | head -60
echo "commits: $(git rev-list --count HEAD)"; git status --porcelain | head -5
du -sh "$W/proj" 2>/dev/null
step "8 event counts"
"$PY" - "$W/proj" <<'PY'
import collections, glob, json, sys
f = sorted(glob.glob(sys.argv[1] + "/.agentic-pcb/runs/*.jsonl"))[-1]
ev = [json.loads(line) for line in open(f)]
c = collections.Counter(e["type"] for e in ev)
print(f, len(ev), "events")
for k in sorted(c):
    print(f"  {k:24} {c[k]}")
keys = ("phase", "attempt", "verdict", "failed", "status", "reason", "sessions")
for e in ev:
    if e["type"] in ("attempt_checks_failed", "review_verdict", "budget_pause", "resume", "driver_stop",
                     "phase_blocked", "driver_error"):
        print("  ", e["t"][11:19], e["type"], {k: v for k, v in e.items() if k in keys})
PY
step "done"
