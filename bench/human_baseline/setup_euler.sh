#!/usr/bin/env bash
# setup_euler.sh: one-time setup on the Euler login node, after unpacking the bundle.
#   - Python venv with agentic-pcb (editable), matplotlib and pytest, from the module stack
#   - finds the KiCad 10 image (or leaves the pull to the first array task)
#   - writes hb.env (paths and settings read by the job scripts), runs the offline tests
# Usage:  bash agentic-pcb-hb/agentic-pcb/bench/human_baseline/setup_euler.sh
# Settings (environment, optional): HB_VENV, HB_SIF, HB_SCRATCH, HB_CHUNK (20), HB_PARALLEL (20),
#   HB_PY_MODULES ("stack/2024-06 python/3.12.8"), HB_KICAD_TAG (10.0.9)
set -uo pipefail
HB_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO=$(cd "$HB_DIR/../.." && pwd)
HB_ROOT=$(dirname "$REPO")
HB_PY_MODULES="${HB_PY_MODULES:-stack/2024-06 python/3.12.8}"
HB_KICAD_TAG="${HB_KICAD_TAG:-10.0.9}"
HB_VENV="${HB_VENV:-$HB_ROOT/venv}"
HB_SCRATCH="${HB_SCRATCH:-${SCRATCH:-/cluster/scratch/$USER}/agentic-pcb-human-baseline}"
HB_CHUNK="${HB_CHUNK:-20}"
HB_PARALLEL="${HB_PARALLEL:-20}"
CHECK_KIT_SCRATCH="${SCRATCH:-/cluster/scratch/$USER}/agentic-pcb-euler-check"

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

echo "== Python venv ($HB_VENV)"
# shellcheck disable=SC2086
if init_modules && module load $HB_PY_MODULES >/dev/null 2>&1; then
    echo "module load $HB_PY_MODULES -> $(python3 -V 2>&1)"
else
    echo "WARNING: module load $HB_PY_MODULES failed; using $(command -v python3) $(python3 -V 2>&1)"
fi
if [ ! -x "$HB_VENV/bin/python" ]; then
    python3 -m venv "$HB_VENV" || { echo "python3 -m venv failed" >&2; exit 1; }
fi
"$HB_VENV/bin/python" -m pip install --disable-pip-version-check -q --upgrade pip >/dev/null 2>&1
if ! "$HB_VENV/bin/python" -m pip install --disable-pip-version-check -q -e "$REPO" matplotlib pytest; then
    echo "pip install failed" >&2
    exit 1
fi
"$HB_VENV/bin/python" -I -c "import agentic_pcb.readability.report, matplotlib; print('agentic_pcb', agentic_pcb.__version__, 'matplotlib', matplotlib.__version__)" \
    || { echo "import check failed" >&2; exit 1; }

echo "== KiCad image"
HB_SIF="${HB_SIF:-$HOME/sif/kicad_$HB_KICAD_TAG.sif}"
if [ -s "$HB_SIF" ]; then
    echo "found $HB_SIF"
elif [ -s "$CHECK_KIT_SCRATCH/sif/kicad_$HB_KICAD_TAG.sif" ]; then
    # $SCRATCH deletes files after 15 days: keep a copy in $HOME (about 745 MB)
    mkdir -p "$(dirname "$HB_SIF")"
    cp "$CHECK_KIT_SCRATCH/sif/kicad_$HB_KICAD_TAG.sif" "$HB_SIF" && echo "copied the check kit's image to $HB_SIF"
else
    echo "not found: the first array task pulls docker://kicad/kicad:$HB_KICAD_TAG to $HB_SIF (about 2 min)"
fi

echo "== git and settings"
echo "git on the login node: $(git --version 2>&1)"
ref_commit=""
[ -r "$HB_DIR/reference/commit.env" ] && ref_commit=$(sed -n 's/^HB_REFERENCE_COMMIT=//p' "$HB_DIR/reference/commit.env")
cat > "$HB_DIR/hb.env" <<EOF
# written by setup_euler.sh on $(date -Is); read by human_baseline.sbatch, submit.sh, progress.sh
HB_DIR="$HB_DIR"
HB_VENV="$HB_VENV"
HB_SIF="$HB_SIF"
HB_KICAD_TAG="$HB_KICAD_TAG"
HB_APPTAINER_CACHE="$CHECK_KIT_SCRATCH/apptainer-cache"
HB_PY_MODULES="$HB_PY_MODULES"
HB_SCRATCH="$HB_SCRATCH"
HB_RESULTS="$HB_SCRATCH/results"
HB_CHUNK=$HB_CHUNK
HB_PARALLEL=$HB_PARALLEL
HB_TIMEOUT=300
HB_REFERENCE_COMMIT="$ref_commit"
EOF
mkdir -p "$HB_DIR/logs" "$HB_SCRATCH/results"
echo "wrote $HB_DIR/hb.env (results go to $HB_SCRATCH/results)"

echo "== offline tests"
(cd "$HB_DIR" && "$HB_VENV/bin/python" -m pytest -q -p no:cacheprovider tests) || echo "WARNING: tests failed"

if [ -s "$HB_DIR/sample.csv" ]; then
    echo "sample.csv: $(( $(wc -l < "$HB_DIR/sample.csv") - 1 )) repositories. Next: cd $HB_DIR && bash submit.sh"
else
    echo "no sample.csv yet. Next: cd $HB_DIR && $HB_VENV/bin/python -I select_repos.py, then bash submit.sh"
fi
