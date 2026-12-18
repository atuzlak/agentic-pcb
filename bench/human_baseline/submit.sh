#!/usr/bin/env bash
# submit.sh: submit human_baseline.sbatch as an array sized to sample.csv (Euler login node).
# Extra arguments go to sbatch, e.g.  bash submit.sh --time=03:00:00
# Submitting again is safe: finished repositories are skipped, failed clones are retried (at most 3 times).
set -euo pipefail
cd "$(dirname "$0")"
[ -r hb.env ] || { echo "hb.env missing: run setup_euler.sh first" >&2; exit 2; }
# shellcheck source=/dev/null
. ./hb.env
n=$(( $(wc -l < sample.csv) - 1 ))
tasks=$(( (n + HB_CHUNK - 1) / HB_CHUNK ))
mkdir -p logs "$HB_RESULTS"
echo "sample: $n repositories -> $tasks array tasks of $HB_CHUNK, at most $HB_PARALLEL at once ($((HB_PARALLEL * 2)) cores)"
sbatch --array="0-$((tasks - 1))%$HB_PARALLEL" "$@" human_baseline.sbatch
echo "watch:  bash progress.sh"
