#!/bin/bash
#SBATCH --job-name=apcb-hb
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=2
#SBATCH --mem-per-cpu=3G
#SBATCH --tmp=4G
#SBATCH --time=02:00:00
#SBATCH --output=logs/%x-%A_%a.out
# No --partition and no --account, as in the Euler check kit: the job runs on the public share, and
# with --time <= 4 h Slurm places it in normal.4h.
#
# agentic-pcb human-design baseline: one array task measures one chunk of sample.csv (HB_CHUNK
# repositories, two at a time on the task's two cores). Results: $HB_RESULTS/tasks/task-NNNN.jsonl,
# one JSON line per project and per repository. Resumable: repositories already measured are skipped,
# so the same array can simply be submitted again. Task 0 also measures the reference (bass-interface).
#
# Submit with submit.sh (it sizes --array to the sample and sets the concurrency limit):
#     bash submit.sh
set -uo pipefail
HB_DIR="${SLURM_SUBMIT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
if [ ! -r "$HB_DIR/hb.env" ]; then
    echo "hb.env not found in $HB_DIR: run setup_euler.sh first and submit from this folder (bash submit.sh)" >&2
    exit 2
fi
# shellcheck source=/dev/null
. "$HB_DIR/hb.env"
TASK="${SLURM_ARRAY_TASK_ID:-0}"
JOB="${SLURM_ARRAY_JOB_ID:-local$$}"
echo "apcb-hb task $TASK of job $JOB on $(hostname -s), $(date -Is), cpus ${SLURM_CPUS_PER_TASK:-?}"

init_modules() {
    type module >/dev/null 2>&1 && return 0
    local f
    for f in /etc/profile.d/lmod.sh /etc/profile.d/z00_lmod.sh "${LMOD_PKG:-/nonexistent}/init/bash" \
             /cluster/software/lmod/lmod/init/bash /usr/share/lmod/lmod/init/bash; do
        if [ -r "$f" ]; then
            # shellcheck disable=SC1090
            . "$f" >/dev/null 2>&1
            type module >/dev/null 2>&1 && return 0
        fi
    done
    return 1
}
init_modules || { echo "no module command" >&2; exit 2; }
module load eth_proxy >/dev/null 2>&1 || echo "WARNING: module load eth_proxy failed (compute nodes need it for GitHub)"
# shellcheck disable=SC2086
module load $HB_PY_MODULES >/dev/null 2>&1 || echo "WARNING: module load $HB_PY_MODULES failed"
command -v git >/dev/null 2>&1 || module load git >/dev/null 2>&1
command -v git >/dev/null 2>&1 || { echo "git not found on the compute node" >&2; exit 2; }
echo "git: $(git --version)  python: $("$HB_VENV/bin/python" -V 2>&1)  apptainer: $(apptainer --version 2>&1)"

# KiCad image: pulled once; the other tasks wait for it (mkdir is the lock)
get_sif() {
    local lock="$HB_SIF.lock.d" waited=0 src tmp
    mkdir -p "$(dirname "$HB_SIF")"
    if mkdir "$lock" 2>/dev/null; then
        export APPTAINER_CACHEDIR="$HB_APPTAINER_CACHE" APPTAINER_TMPDIR="${TMPDIR:-/tmp}"
        mkdir -p "$APPTAINER_CACHEDIR"
        tmp="$HB_SIF.partial.$JOB.$TASK"
        for src in "docker://kicad/kicad:$HB_KICAD_TAG" \
                   "docker://registry.gitlab.com/kicad/packaging/kicad-docker/kicad:$HB_KICAD_TAG-amd64"; do
            echo "pulling $src"
            rm -f "$tmp"
            if timeout 1500 apptainer pull "$tmp" "$src" && [ -s "$tmp" ]; then
                mv -f "$tmp" "$HB_SIF"
                break
            fi
        done
        rm -f "$tmp"
        rmdir "$lock"
    else
        echo "another task is pulling the KiCad image, waiting"
        while [ ! -s "$HB_SIF" ] && [ -d "$lock" ] && [ "$waited" -lt 2400 ]; do
            sleep 20
            waited=$((waited + 20))
        done
    fi
    [ -s "$HB_SIF" ]
}
if [ ! -s "$HB_SIF" ] && ! get_sif; then
    echo "KiCad image $HB_SIF missing and the pull failed (stale lock? remove $HB_SIF.lock.d)" >&2
    exit 2
fi

WORK="${TMPDIR:-$HB_SCRATCH/tmp}/hb-$JOB-$TASK"
mkdir -p "$WORK" "$HB_RESULTS"
trap 'rm -rf "$WORK"' EXIT
PY=("$HB_VENV/bin/python" -I "$HB_DIR/measure.py")

if [ "$TASK" = 0 ]; then
    "${PY[@]}" reference --sch "$HB_DIR/reference/bass-interface/bass-interface.kicad_sch" \
        --results "$HB_RESULTS" --sif "$HB_SIF" --work "$WORK/ref" --commit "${HB_REFERENCE_COMMIT:-}" \
        || echo "WARNING: reference measurement failed"
fi

"${PY[@]}" run --sample "$HB_DIR/sample.csv" --results "$HB_RESULTS" --task-index "$TASK" \
    --chunk-size "$HB_CHUNK" --jobs "${SLURM_CPUS_PER_TASK:-1}" --sif "$HB_SIF" --work "$WORK/m" \
    --timeout "${HB_TIMEOUT:-300}" --min-free-mb 500
rc=$?
echo "apcb-hb task $TASK finished with exit code $rc after ${SECONDS} s, $(date -Is)"
exit $rc
