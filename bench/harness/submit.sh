#!/usr/bin/env bash
# submit.sh: submit bench_run.sbatch as an array sized to matrix.csv (Euler login node). NOT RUN.
# Extra arguments go to sbatch, e.g.  bash submit.sh --time=03:00:00
# Submitting again is safe: complete and blocked runs are skipped, the others continue.
set -euo pipefail
cd "$(dirname "$0")"
[ -r bench.env ] || { echo "bench.env missing: run setup_euler.sh first" >&2; exit 2; }
[ -r matrix.csv ] || { echo "matrix.csv missing: run matrix.py first" >&2; exit 2; }
# shellcheck source=/dev/null
. ./bench.env
n=$(( $(wc -l < matrix.csv) - 1 ))
mkdir -p logs "$BENCH_RESULTS/runs"
echo "$n runs, at most $BENCH_PARALLEL at once"
sbatch --array="0-$((n - 1))%$BENCH_PARALLEL" "$@" bench_run.sbatch
echo "watch:  bash progress.sh"
