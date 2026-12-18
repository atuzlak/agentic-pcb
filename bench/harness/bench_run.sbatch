#!/bin/bash
#SBATCH --job-name=apcb-bench
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --mem-per-cpu=4G
#SBATCH --tmp=8G
#SBATCH --time=04:00:00
#SBATCH --output=logs/%x-%A_%a.out
# No --partition and no --account: public share, normal.4h (as in bench/human_baseline).
#
# NOT RUN (written 2026-12-18). One array task = one row of matrix.csv = one benchmark run:
# fresh workspace -> agentic-pcb init --spec-dir -> agentic-pcb run --execute -> results.
# Submitting the same array again continues runs that were paused, stopped by the time limit or
# interrupted (the driver resumes from the saved state); complete and blocked runs are skipped.
#
# Submit with:  bash submit.sh
set -uo pipefail
DIR="${SLURM_SUBMIT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
[ -r "$DIR/bench.env" ] || { echo "bench.env not found in $DIR: run setup_euler.sh first" >&2; exit 2; }
# shellcheck source=/dev/null
. "$DIR/bench.env"
TASK="${SLURM_ARRAY_TASK_ID:-0}"
echo "apcb-bench task $TASK of job ${SLURM_ARRAY_JOB_ID:-local} on $(hostname -s), $(date -Is)"

type module >/dev/null 2>&1 || . /etc/profile.d/lmod.sh 2>/dev/null || . /cluster/software/lmod/lmod/init/bash 2>/dev/null
module load eth_proxy >/dev/null 2>&1 || echo "WARNING: module load eth_proxy failed (no network on compute nodes without it)"
# shellcheck disable=SC2086
module load $BENCH_PY_MODULES >/dev/null 2>&1 || echo "WARNING: module load $BENCH_PY_MODULES failed"
export PATH="$BENCH_HOME/bin:$BENCH_VENV/bin:$PATH" AGENTIC_PCB_LEDGER
# credentials: a private file outside the repository, never printed
if [ -r "$HOME/.config/agentic-pcb/env" ]; then
    # shellcheck source=/dev/null
    . "$HOME/.config/agentic-pcb/env"
fi

row="$(python3 - "$DIR/matrix.csv" "$TASK" <<'PY'
import csv, sys
rows = list(csv.DictReader(open(sys.argv[1])))
r = next((x for x in rows if x["task"] == sys.argv[2]), None)
print("\t".join([r["name"], r["variant"], r["spec"], r["profile"]]) if r else "")
PY
)"
[ -n "$row" ] || { echo "no row $TASK in matrix.csv" >&2; exit 2; }
IFS=$'\t' read -r NAME VARIANT SPEC PROFILE <<<"$row"
WORK="$BENCH_WORK/$NAME"
RES="$BENCH_RESULTS/runs/$NAME"
mkdir -p "$RES"
echo "run $NAME: variant $VARIANT, spec $SPEC, profile $PROFILE, workspace $WORK"

if [ -f "$RES/status" ] && grep -qE '^(complete|blocked)$' "$RES/status"; then
    echo "already finished ($(cat "$RES/status")), nothing to do"
    exit 0
fi
if [ ! -f "$WORK/agentic-pcb.yaml" ]; then
    agentic-pcb init "$WORK" --profile "$PROFILE" --variant-name "$VARIANT" --spec-dir "$SPEC" --git || exit 2
fi
cd "$WORK" || exit 2
python3 - "$RES/harness.json" <<PY
import json, sys
json.dump({"name": "$NAME", "variant": "$VARIANT", "spec": "$SPEC", "profile": "$PROFILE",
           "kicad_image_tag": "$BENCH_KICAD_TAG", "kicad_image_sha256": "$BENCH_SIF_SHA256",
           "slurm_job": "${SLURM_ARRAY_JOB_ID:-}", "slurm_task": "$TASK", "host": "$(hostname -s)",
           "started": "$(date -Is)"}, open(sys.argv[1], "w"), indent=1)
PY

agentic-pcb resume >/dev/null 2>&1          # continues a run that was paused, if there is budget again
agentic-pcb run --execute --max-hours "$BENCH_MAX_HOURS" --max-parallel 2
rc=$?
case $rc in 0) st=complete ;; 3) st=paused ;; 4) st=blocked ;; 5) st=error ;; 6) st=stopped ;; *) st="exit-$rc" ;; esac
echo "$st" > "$RES/status"
agentic-pcb summary --write --public > "$RES/summary.txt" 2>&1
cp -f build/runs/*/summary.json "$RES/" 2>/dev/null
cp -f build/runs/*/config.json "$RES/" 2>/dev/null
mkdir -p "$RES/events" && cp -f .agentic-pcb/runs/*.jsonl "$RES/events/" 2>/dev/null
git -C "$WORK" log --format='%H %s' > "$RES/commits.txt" 2>/dev/null
echo "run $NAME: $st (driver exit code $rc) after ${SECONDS} s, $(date -Is)"
exit 0
