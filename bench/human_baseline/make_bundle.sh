#!/usr/bin/env bash
# make_bundle.sh: build the tarball that carries the human baseline to Euler (laptop; no network).
# Contents: the agentic-pcb package (pyproject, src/, variants/default.yaml), this bench folder
# (scripts, sample.csv, selection_meta.json, frame.csv.gz) and the reference schematic
# (bass-interface: *.kicad_pro and *.kicad_sch only) as reference/bass-interface/.
#
# Usage:  bash make_bundle.sh [output.tar.gz]        default: <agentic-pcb>/build/hb_bundle.tar.gz
#         HB_REFERENCE_DIR=<folder with bass-interface.kicad_sch>  (default ~/bass-interface/hardware)
set -euo pipefail
HB_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO=$(cd "$HB_DIR/../.." && pwd)
REF_DIR="${HB_REFERENCE_DIR:-$HOME/bass-interface/hardware}"
OUT="${1:-$REPO/build/hb_bundle.tar.gz}"
[ -s "$REF_DIR/bass-interface.kicad_sch" ] || { echo "reference not found: $REF_DIR/bass-interface.kicad_sch" >&2; exit 2; }
[ -s "$HB_DIR/sample.csv" ] || echo "note: no sample.csv yet; run select_repos.py on the login node before submitting" >&2

mkdir -p "$REPO/build" "$(dirname "$OUT")"
STAGE=$(mktemp -d "$REPO/build/hb-bundle.XXXXXX")
trap 'rm -rf "$STAGE"' EXIT
D="$STAGE/agentic-pcb-hb/agentic-pcb"
mkdir -p "$D/variants" "$D/bench"
cp "$REPO/pyproject.toml" "$REPO/README.md" "$REPO/LICENSE-TBD.md" "$D/"
cp "$REPO/variants/default.yaml" "$D/variants/"
tar -C "$REPO" --exclude=__pycache__ --exclude='*.pyc' --exclude='*.egg-info' -cf - src | tar -C "$D" -xf -
tar -C "$REPO/bench" --exclude=__pycache__ --exclude='*.pyc' --exclude=hb.env --exclude=logs --exclude=results \
    --exclude=reference --exclude=BUNDLE_ID --exclude=.pytest_cache -cf - human_baseline | tar -C "$D/bench" -xf -
R="$D/bench/human_baseline/reference/bass-interface"
mkdir -p "$R"
find "$REF_DIR" -maxdepth 1 -type f \( -name '*.kicad_sch' -o -name '*.kicad_pro' \) -exec cp {} "$R/" \;
ref_commit=$(git -C "$REF_DIR" rev-parse --short HEAD 2>/dev/null || echo unknown)
apcb=$(git -C "$REPO" describe --always --dirty 2>/dev/null || echo unknown)
printf '%s (%s, bundled %s)\n' "$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$REPO/src/agentic_pcb/__init__.py")" \
    "$apcb" "$(date -u +%Y-%m-%d)" > "$D/bench/human_baseline/BUNDLE_ID"
printf 'HB_REFERENCE_COMMIT=%s\n' "$ref_commit" > "$D/bench/human_baseline/reference/commit.env"
tar -C "$STAGE" -czf "$OUT" agentic-pcb-hb
echo "bundle: $OUT ($(du -h "$OUT" | cut -f1)), agentic-pcb $apcb, reference bass-interface $ref_commit"
echo "copy:   scp $OUT <nethz>@euler.ethz.ch:"
