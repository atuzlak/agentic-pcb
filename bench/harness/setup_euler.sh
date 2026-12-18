#!/usr/bin/env bash
# setup_euler.sh: one-time setup for benchmark runs on Euler (login node). NOT RUN (written 2026-12-18).
# Creates: a Python venv with agentic-pcb (and the Claude Agent SDK), the KiCad image, wrapper commands
# for kicad-cli and ngspice, and bench.env next to this script.
set -euo pipefail
cd "$(dirname "$0")"
REPO="$(cd ../.. && pwd)"
BENCH_HOME="${BENCH_HOME:-$HOME/apcb-bench}"                 # venv, wrappers, image (scratch is purged after 15 days)
BENCH_SCRATCH="${BENCH_SCRATCH:-${SCRATCH:?no \$SCRATCH}/apcb-bench}"
KICAD_TAG="${KICAD_TAG:-10.0.9}"
PY_MODULES="${PY_MODULES:-stack/2024-06 python/3.12.8}"
mkdir -p "$BENCH_HOME/bin" "$BENCH_SCRATCH/work" "$BENCH_SCRATCH/results" logs

# shellcheck disable=SC2086
module load $PY_MODULES
[ -x "$BENCH_HOME/venv/bin/python" ] || python3 -m venv "$BENCH_HOME/venv"
"$BENCH_HOME/venv/bin/pip" install --quiet --upgrade pip
"$BENCH_HOME/venv/bin/pip" install --quiet -e "$REPO[claude]"   # claude-agent-sdk (MIT) brings its own CLI

SIF="$BENCH_HOME/kicad-$KICAD_TAG.sif"
if [ ! -s "$SIF" ]; then
    export APPTAINER_CACHEDIR="$BENCH_SCRATCH/apptainer-cache"
    mkdir -p "$APPTAINER_CACHEDIR"
    apptainer pull "$SIF" "docker://kicad/kicad:$KICAD_TAG"
fi
DIGEST="$(sha256sum "$SIF" | cut -d' ' -f1)"

for tool in kicad-cli ngspice; do
    cat > "$BENCH_HOME/bin/$tool" <<EOF
#!/bin/sh
# runs $tool inside the pinned KiCad image; written by bench/harness/setup_euler.sh
exec apptainer exec --bind "$BENCH_SCRATCH" --bind "\${TMPDIR:-/tmp}" --pwd "\$PWD" "$SIF" $tool "\$@"
EOF
    chmod +x "$BENCH_HOME/bin/$tool"
done

cat > bench.env <<EOF
# written by setup_euler.sh on $(date -Is)
BENCH_HOME="$BENCH_HOME"
BENCH_SCRATCH="$BENCH_SCRATCH"
BENCH_WORK="$BENCH_SCRATCH/work"
BENCH_RESULTS="$BENCH_SCRATCH/results"
BENCH_VENV="$BENCH_HOME/venv"
BENCH_SIF="$SIF"
BENCH_SIF_SHA256="$DIGEST"
BENCH_KICAD_TAG="$KICAD_TAG"
BENCH_PY_MODULES="$PY_MODULES"
BENCH_REPO="$REPO"
BENCH_PARALLEL=4                                   # array tasks at once
BENCH_MAX_HOURS=3.5                                # the driver starts no new session after this (job limit 4 h)
AGENTIC_PCB_LEDGER="$BENCH_SCRATCH/results/ledger" # one month ledger for all tasks
EOF
echo "setup done: $(cat bench.env | wc -l) settings in bench.env"
"$BENCH_HOME/bin/kicad-cli" version && "$BENCH_HOME/venv/bin/agentic-pcb" --version
